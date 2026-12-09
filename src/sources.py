"""Official OpenFDA API adapters, Lucene query builders, Zero-PII scrubbers, and filters."""

from __future__ import annotations

import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from src.fetcher import HttpNotFoundError, SafeHttpFetcher
from src.models import (
    DEVICE_CLASS_LABELS,
    RadarConfig,
    RegulatoryRecord,
    normalize_recall_class,
)

OPENFDA_DEVICE_RECALL_URL: str = "https://api.fda.gov/device/recall.json"
OPENFDA_DEVICE_510K_URL: str = "https://api.fda.gov/device/510k.json"
OPENFDA_DRUG_ENFORCEMENT_URL: str = "https://api.fda.gov/drug/enforcement.json"

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?\d{1,3}[\s.\-]?)?(?:\(?\d{3}\)?[\s.\-]?)\d{3}[\s.\-]?\d{4}(?!\d)"
)
_HONORIFIC_NAME_RE = re.compile(
    r"\b(?:Mr\.|Mrs\.|Ms\.|Dr\.)\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\b"
)
_LUCENE_UNSAFE_RE = re.compile(r'["\\{}\[\]()~*^?!]')

_CLASS_I_SIGNAL_RE = re.compile(
    r"(?:\bclass\s*i\b|\bstop\s+use\b|\bremove\s+from\s+service\b|\bremoval\b|"
    r"\bdeath\b|\bserious\s+injury\b|\blife[\s\-]threatening\b|\bhypoxia\b|"
    r"\bfire\s+hazard\b|\bexplosion\b|\banaphylaxis\b|\bcardiac\s+arrest\b)",
    re.IGNORECASE,
)
_CLASS_II_SIGNAL_RE = re.compile(
    r"(?:\bclass\s*ii\b|\bcorrection\b|\bsafety\s+notice\b|\bmalfunction\b|"
    r"\bfield\s+safety\b|\bmislabeled\b|\bpotency\b|\bsterility\b)",
    re.IGNORECASE,
)


def scrub_pii_text(text: Any, max_len: int = 1200) -> str:
    """Remove accidental emails, phone numbers, and personal honorific names."""
    if text is None:
        return ""
    cleaned = _EMAIL_RE.sub("[REDACTED_EMAIL]", str(text))
    cleaned = _PHONE_RE.sub("[REDACTED_PHONE]", cleaned)
    cleaned = _HONORIFIC_NAME_RE.sub("[REDACTED_CONTACT]", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_len:
        return cleaned[: max_len - 3].rstrip() + "..."
    return cleaned


def parse_date_utc(raw: Optional[str]) -> Optional[datetime]:
    """Parse YYYY-MM-DD, YYYYMMDD, YYYY-MM, or ISO-8601 into UTC datetime."""
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        pass

    for fmt, length in (
        ("%Y-%m-%d", 10),
        ("%Y%m%d", 8),
        ("%Y-%m", 7),
        ("%Y", 4),
    ):
        if len(text) >= length:
            try:
                dt = datetime.strptime(text[:length], fmt)
                return dt.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
    return None


def format_iso_date(raw: Optional[str]) -> Optional[str]:
    dt = parse_date_utc(raw)
    if dt is None:
        return None
    return dt.strftime("%Y-%m-%d")


def format_utc_iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _dedup_list(items: Iterable[Any], limit: int = 15) -> List[str]:
    out: List[str] = []
    seen = set()
    for item in items:
        text = str(item).strip()
        if not text:
            continue
        key = text.lower()
        if key not in seen:
            seen.add(key)
            out.append(text)
            if len(out) >= limit:
                break
    return out


def _quote_lucene_term(term: str) -> str:
    cleaned = _LUCENE_UNSAFE_RE.sub(" ", str(term or "")).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return ""
    return f'"{cleaned}"'


def _or_field_group(fields: Sequence[str], term: str) -> str:
    quoted = _quote_lucene_term(term)
    if not quoted:
        return ""
    clauses = [f"{field}:{quoted}" for field in fields]
    return f"({' OR '.join(clauses)})" if len(clauses) > 1 else clauses[0]


def _or_terms_across_fields(fields: Sequence[str], terms: Sequence[str]) -> str:
    groups = [_or_field_group(fields, t) for t in terms]
    groups = [g for g in groups if g]
    if not groups:
        return ""
    if len(groups) == 1:
        return groups[0]
    return f"({' OR '.join(groups)})"


def _build_openfda_url(
    base_url: str,
    search_clauses: Sequence[str],
    sort_spec: Optional[str],
    limit: int,
    skip: int,
    api_key: str = "",
) -> str:
    params: List[Tuple[str, str]] = []
    valid_clauses = [c for c in search_clauses if c]
    if valid_clauses:
        params.append(("search", " AND ".join(valid_clauses)))
    if sort_spec:
        params.append(("sort", sort_spec))
    params.append(("limit", str(limit)))
    if skip > 0:
        params.append(("skip", str(skip)))
    if api_key:
        params.append(("api_key", api_key))
    return f"{base_url}?{urllib.parse.urlencode(params)}"


def _date_window_bounds(lookback_days: int, now: datetime) -> Tuple[str, str, str, str]:
    end_dt = now.astimezone(timezone.utc)
    start_dt = end_dt - timedelta(days=lookback_days)
    return (
        start_dt.strftime("%Y-%m-%d"),
        end_dt.strftime("%Y-%m-%d"),
        start_dt.strftime("%Y%m%d"),
        end_dt.strftime("%Y%m%d"),
    )


def _infer_device_recall_class(
    raw: Mapping[str, Any],
    device_class: Optional[str],
    action_text: str,
    reason_text: str,
    product_text: str,
) -> Tuple[str, str]:
    """Return (recall_class, classification_source) for a device/recall.json record."""
    explicit = raw.get("classification") or raw.get("recall_class")
    if explicit:
        norm = normalize_recall_class(str(explicit))
        if norm:
            return norm, "official_fda"

    combined = f"{action_text} {reason_text} {product_text}"
    if _CLASS_I_SIGNAL_RE.search(combined):
        return "Class I", "inferred_device_recall_signal"
    if _CLASS_II_SIGNAL_RE.search(combined):
        return "Class II", "inferred_device_recall_signal"
    if device_class == "3":
        return "Class II", "inferred_device_recall_signal"
    status_lower = str(raw.get("recall_status") or "").lower()
    if "open" in status_lower:
        return "Class II", "inferred_device_recall_signal"
    return "Class III", "inferred_device_recall_signal"


def normalize_device_recall_record(raw: Mapping[str, Any]) -> Optional[RegulatoryRecord]:
    """Normalize an OpenFDA device/recall.json payload into a Zero-PII RegulatoryRecord."""
    cfres_id = str(raw.get("cfres_id") or "").strip()
    product_res = str(raw.get("product_res_number") or "").strip()
    res_event = str(raw.get("res_event_number") or "").strip()
    record_id = product_res or (f"CFRES-{cfres_id}" if cfres_id else res_event)
    if not record_id:
        return None

    firm_name = scrub_pii_text(raw.get("recalling_firm") or "Unknown Device Firm", max_len=240)
    product_desc = scrub_pii_text(raw.get("product_description") or "", max_len=1000)
    reason = scrub_pii_text(raw.get("reason_for_recall") or "", max_len=1000)
    action = scrub_pii_text(raw.get("action") or "", max_len=800)
    root_cause = scrub_pii_text(raw.get("root_cause_description") or "", max_len=240)

    openfda = raw.get("openfda") if isinstance(raw.get("openfda"), Mapping) else {}
    device_name = scrub_pii_text(
        (openfda.get("device_name") or [""])[0]
        if isinstance(openfda.get("device_name"), list)
        else openfda.get("device_name") or "",
        max_len=240,
    )
    raw_dc = openfda.get("device_class")
    if isinstance(raw_dc, list):
        device_class = str(raw_dc[0]).strip() if raw_dc else None
    elif raw_dc is not None:
        device_class = str(raw_dc).strip() or None
    else:
        device_class = None

    raw_reg = openfda.get("regulation_number")
    if isinstance(raw_reg, list):
        regulation_number = str(raw_reg[0]).strip() if raw_reg else None
    elif raw_reg is not None:
        regulation_number = str(raw_reg).strip() or None
    else:
        regulation_number = None

    raw_spec = openfda.get("medical_specialty_description")
    if isinstance(raw_spec, list):
        specialty = str(raw_spec[0]).strip() if raw_spec else None
    elif raw_spec is not None:
        specialty = str(raw_spec).strip() or None
    else:
        specialty = None

    recall_class, class_source = _infer_device_recall_class(
        raw, device_class, action, reason, product_desc
    )

    k_numbers = _dedup_list(
        [str(k).upper() for k in (raw.get("k_numbers") or []) if str(k).strip()],
        limit=10,
    )
    pma_numbers = _dedup_list(
        [str(p).upper() for p in (raw.get("pma_numbers") or []) if str(p).strip()],
        limit=10,
    )
    product_code = str(raw.get("product_code") or "").strip().upper().rstrip("-") or None

    notice_date = format_iso_date(
        raw.get("event_date_posted") or raw.get("event_date_initiated")
    )
    initiated_date = format_iso_date(raw.get("event_date_initiated"))
    status = scrub_pii_text(raw.get("recall_status") or "Open", max_len=120)

    headline = device_name or (product_desc.split(".")[0][:160] if product_desc else record_id)
    official_url = (
        f"https://www.accessdata.fda.gov/scripts/cdrh/cfdocs/cfres/res.cfm?id={cfres_id}"
        if cfres_id
        else "https://open.fda.gov/apis/device/recall/"
    )

    return RegulatoryRecord(
        record_id=record_id,
        source="device_recall",
        record_type="device_recall",
        firm_name=firm_name,
        title=headline,
        product_description=product_desc or headline,
        reason_or_summary=reason or action or "FDA medical device recall notice.",
        recall_class=recall_class,
        classification_source=class_source,
        device_class=device_class,
        regulatory_status=status,
        notice_date=notice_date,
        initiated_date=initiated_date,
        product_code=product_code,
        k_numbers=k_numbers,
        pma_numbers=pma_numbers,
        advisory_committee=specialty,
        regulation_number=regulation_number,
        distribution_pattern=scrub_pii_text(raw.get("distribution_pattern") or "", max_len=400),
        product_quantity=scrub_pii_text(raw.get("product_quantity") or "", max_len=120),
        root_cause=root_cause,
        action_summary=action,
        city=scrub_pii_text(raw.get("city") or "", max_len=80),
        state=scrub_pii_text(raw.get("state") or "", max_len=40),
        country=scrub_pii_text(raw.get("country") or "United States", max_len=80),
        official_url=official_url,
    )


def normalize_device_510k_record(raw: Mapping[str, Any]) -> Optional[RegulatoryRecord]:
    """Normalize an OpenFDA device/510k.json clearance into a Zero-PII RegulatoryRecord."""
    k_number = str(raw.get("k_number") or "").strip().upper()
    if not k_number:
        return None

    # Strictly omit raw 'contact' and street address fields for Zero-PII compliance.
    applicant = scrub_pii_text(raw.get("applicant") or "Unknown 510(k) Applicant", max_len=240)
    device_name = scrub_pii_text(raw.get("device_name") or k_number, max_len=300)
    decision_desc = scrub_pii_text(
        raw.get("decision_description") or raw.get("decision_code") or "Substantially Equivalent",
        max_len=120,
    )
    clearance_type = scrub_pii_text(raw.get("clearance_type") or "Traditional", max_len=80)
    advisory_desc = scrub_pii_text(
        raw.get("advisory_committee_description") or raw.get("advisory_committee") or "",
        max_len=120,
    )
    product_code = str(raw.get("product_code") or "").strip().upper() or None

    openfda = raw.get("openfda") if isinstance(raw.get("openfda"), Mapping) else {}
    raw_dc = openfda.get("device_class")
    if isinstance(raw_dc, list):
        device_class = str(raw_dc[0]).strip() if raw_dc else None
    elif raw_dc is not None:
        device_class = str(raw_dc).strip() or None
    else:
        device_class = None

    raw_reg = openfda.get("regulation_number")
    if isinstance(raw_reg, list):
        regulation_number = str(raw_reg[0]).strip() if raw_reg else None
    elif raw_reg is not None:
        regulation_number = str(raw_reg).strip() or None
    else:
        regulation_number = None

    expedited = str(raw.get("expedited_review_flag") or "").strip().upper() == "Y"
    third_party = str(raw.get("third_party_flag") or "").strip().upper() == "Y"

    dc_label = DEVICE_CLASS_LABELS.get(device_class or "", "")
    summary_parts = [f"510(k) {clearance_type} clearance ({decision_desc})"]
    if advisory_desc:
        summary_parts.append(f"Panel: {advisory_desc}")
    if product_code:
        summary_parts.append(f"Product Code: {product_code}")
    if dc_label:
        summary_parts.append(f"Device Class: {dc_label}")
    if expedited:
        summary_parts.append("Expedited Review: Yes")

    notice_date = format_iso_date(raw.get("decision_date"))
    received_date = format_iso_date(raw.get("date_received"))

    return RegulatoryRecord(
        record_id=k_number,
        source="device_510k",
        record_type="device_510k_clearance",
        firm_name=applicant,
        title=device_name,
        product_description=device_name,
        reason_or_summary=". ".join(summary_parts) + ".",
        recall_class=None,
        classification_source="not_applicable_clearance",
        device_class=device_class,
        regulatory_status=decision_desc,
        notice_date=notice_date,
        initiated_date=received_date,
        product_code=product_code,
        k_numbers=[k_number],
        clearance_type=clearance_type,
        advisory_committee=advisory_desc or None,
        regulation_number=regulation_number,
        expedited_review=expedited,
        third_party_review=third_party,
        city=scrub_pii_text(raw.get("city") or "", max_len=80),
        state=scrub_pii_text(raw.get("state") or "", max_len=40),
        country=scrub_pii_text(raw.get("country_code") or "US", max_len=40),
        official_url=(
            f"https://www.accessdata.fda.gov/scripts/cdrh/cfdocs/cfpmn/pmn.cfm?ID={k_number}"
        ),
    )


def normalize_drug_enforcement_record(raw: Mapping[str, Any]) -> Optional[RegulatoryRecord]:
    """Normalize an OpenFDA drug/enforcement.json report into a Zero-PII RegulatoryRecord."""
    recall_number = str(raw.get("recall_number") or "").strip()
    event_id = str(raw.get("event_id") or "").strip()
    record_id = recall_number or (f"DRUG-EVENT-{event_id}" if event_id else "")
    if not record_id:
        return None

    firm_name = scrub_pii_text(raw.get("recalling_firm") or "Unknown Pharma Firm", max_len=240)
    product_desc = scrub_pii_text(raw.get("product_description") or "", max_len=1000)
    reason = scrub_pii_text(raw.get("reason_for_recall") or "", max_len=1000)
    recall_class = normalize_recall_class(str(raw.get("classification") or "")) or "Not Yet Classified"
    status = scrub_pii_text(raw.get("status") or "Ongoing", max_len=80)

    openfda = raw.get("openfda") if isinstance(raw.get("openfda"), Mapping) else {}
    brand_names = _dedup_list(openfda.get("brand_name") or [], limit=5)
    generic_names = _dedup_list(openfda.get("generic_name") or [], limit=5)
    app_numbers = _dedup_list(openfda.get("application_number") or [], limit=8)
    ndc_codes = _dedup_list(openfda.get("product_ndc") or [], limit=10)

    headline = (
        ", ".join(brand_names or generic_names)
        or (product_desc.split(",")[0][:160] if product_desc else record_id)
    )

    notice_date = format_iso_date(
        raw.get("report_date") or raw.get("center_classification_date") or raw.get("recall_initiation_date")
    )
    initiated_date = format_iso_date(raw.get("recall_initiation_date"))

    official_url = (
        f"https://dps.fda.gov/drug/enforcement?event_id={event_id}"
        if event_id
        else "https://open.fda.gov/apis/drug/enforcement/"
    )

    return RegulatoryRecord(
        record_id=record_id,
        source="drug_enforcement",
        record_type="drug_recall_enforcement",
        firm_name=firm_name,
        title=headline,
        product_description=product_desc or headline,
        reason_or_summary=reason or "FDA drug recall enforcement action.",
        recall_class=recall_class,
        classification_source="official_fda",
        regulatory_status=status,
        notice_date=notice_date,
        initiated_date=initiated_date,
        application_numbers=app_numbers,
        ndc_codes=ndc_codes,
        distribution_pattern=scrub_pii_text(raw.get("distribution_pattern") or "", max_len=400),
        product_quantity=scrub_pii_text(raw.get("product_quantity") or "", max_len=120),
        voluntary_mandated=scrub_pii_text(raw.get("voluntary_mandated") or "", max_len=120),
        action_summary=scrub_pii_text(raw.get("initial_firm_notification") or "", max_len=240),
        city=scrub_pii_text(raw.get("city") or "", max_len=80),
        state=scrub_pii_text(raw.get("state") or "", max_len=40),
        country=scrub_pii_text(raw.get("country") or "United States", max_len=80),
        official_url=official_url,
    )


def _match_text_terms(record: RegulatoryRecord, terms: Sequence[str]) -> List[str]:
    if not terms:
        return []
    haystack = " ".join(
        [
            record.record_id,
            record.firm_name,
            record.title,
            record.product_description,
            record.reason_or_summary,
            record.product_code or "",
            " ".join(record.k_numbers),
            " ".join(record.application_numbers),
        ]
    ).lower()
    matched: List[str] = []
    for term in terms:
        t = term.strip()
        if not t:
            continue
        low = t.lower()
        if low in haystack:
            matched.append(t)
        else:
            words = [w for w in re.split(r"\s+", low) if len(w) >= 3]
            if words and all(w in haystack for w in words):
                matched.append(t)
    return matched


def match_and_filter_record(
    record: RegulatoryRecord,
    config: RadarConfig,
    now: datetime,
) -> bool:
    """Apply firm, product description, recall class, status, K-number, product code, and date-window filters."""
    if config.firms:
        firm_low = record.firm_name.lower()
        if not any(f.lower() in firm_low for f in config.firms):
            return False

    if config.product_description:
        prod_low = f"{record.title} {record.product_description}".lower()
        p_words = [w for w in re.split(r"\s+", config.product_description.lower()) if w]
        if not all(w in prod_low for w in p_words):
            return False

    if config.product_codes:
        if (record.product_code or "").upper() not in config.product_codes:
            return False

    if config.k_numbers:
        rec_k = {k.upper() for k in record.k_numbers}
        if not any(k in rec_k for k in config.k_numbers):
            return False

    if config.recall_classes and record.record_type != "device_510k_clearance":
        wanted = {c.lower() for c in config.recall_classes}
        if (record.recall_class or "").lower() not in wanted:
            return False

    if config.recall_statuses and record.record_type != "device_510k_clearance":
        st_low = record.regulatory_status.lower()
        if not any(s.lower() in st_low for s in config.recall_statuses):
            return False

    if config.lookback_days > 0 and record.notice_date:
        dt = parse_date_utc(record.notice_date)
        if dt is not None:
            cutoff = now.astimezone(timezone.utc) - timedelta(days=config.lookback_days)
            if dt < cutoff - timedelta(days=1):
                return False

    terms = config.search_terms
    matched_kw = _match_text_terms(record, terms)
    record.matched_keywords = matched_kw
    if terms and not matched_kw:
        # Allow exact firm/product_code/k_number matches even if free-text terms weren't repeated.
        if not (config.firms or config.product_codes or config.k_numbers):
            return False

    return True


def _build_source_search_clauses(
    source: str,
    config: RadarConfig,
    now: datetime,
) -> List[str]:
    clauses: List[str] = []
    start_iso, end_iso, start_ymd, end_ymd = _date_window_bounds(config.lookback_days, now)

    if config.lookback_days > 0:
        if source == "device_recall":
            clauses.append(f"event_date_posted:[{start_iso} TO {end_iso}]")
        elif source == "device_510k":
            clauses.append(f"decision_date:[{start_iso} TO {end_iso}]")
        elif source == "drug_enforcement":
            clauses.append(f"report_date:[{start_ymd} TO {end_ymd}]")

    if config.firms:
        firm_fields = ("applicant",) if source == "device_510k" else ("recalling_firm",)
        clauses.append(_or_terms_across_fields(firm_fields, config.firms))

    if config.product_description:
        prod_fields = (
            ("device_name",)
            if source == "device_510k"
            else ("product_description",)
        )
        clauses.append(_or_terms_across_fields(prod_fields, [config.product_description]))

    if config.product_codes and source in ("device_recall", "device_510k"):
        clauses.append(_or_terms_across_fields(("product_code",), config.product_codes))

    if config.k_numbers:
        k_field = "k_number" if source == "device_510k" else "k_numbers"
        if source in ("device_recall", "device_510k"):
            clauses.append(_or_terms_across_fields((k_field,), config.k_numbers))

    text_terms = [t for t in (config.query, *config.keywords) if t]
    if text_terms:
        if source == "device_recall":
            fields: Sequence[str] = (
                "product_description",
                "reason_for_recall",
                "recalling_firm",
                "openfda.device_name",
            )
        elif source == "device_510k":
            fields = (
                "device_name",
                "applicant",
                "advisory_committee_description",
            )
        else:
            fields = (
                "product_description",
                "reason_for_recall",
                "recalling_firm",
                "openfda.brand_name",
                "openfda.generic_name",
            )
        clauses.append(_or_terms_across_fields(fields, text_terms))

    if source == "drug_enforcement" and config.recall_classes:
        clauses.append(_or_terms_across_fields(("classification",), config.recall_classes))

    if source == "drug_enforcement" and config.recall_statuses:
        clauses.append(_or_terms_across_fields(("status",), config.recall_statuses))
    elif source == "device_recall" and config.recall_statuses:
        clauses.append(_or_terms_across_fields(("recall_status",), config.recall_statuses))

    return [c for c in clauses if c]


def _fetch_openfda_paginated(
    source: str,
    base_url: str,
    sort_spec: str,
    normalizer: Callable[[Mapping[str, Any]], Optional[RegulatoryRecord]],
    fetcher: SafeHttpFetcher,
    config: RadarConfig,
    now: datetime,
    can_query_fn: Callable[[], bool],
    on_query_fn: Callable[[], None],
) -> Tuple[List[RegulatoryRecord], int, Optional[int]]:
    clauses = _build_source_search_clauses(source, config, now)
    records: List[RegulatoryRecord] = []
    api_calls = 0
    total_available: Optional[int] = None

    for page_idx in range(config.max_pages_per_source):
        if not can_query_fn():
            break
        skip = page_idx * config.page_size
        url = _build_openfda_url(
            base_url=base_url,
            search_clauses=clauses,
            sort_spec=sort_spec,
            limit=config.page_size,
            skip=skip,
            api_key=config.openfda_api_key,
        )
        on_query_fn()
        api_calls += 1
        try:
            payload = fetcher.get_json(url)
        except HttpNotFoundError:
            # OpenFDA returns HTTP 404 {"error": {"code": "NOT_FOUND", "message": "No matches found!"}}
            if page_idx == 0:
                total_available = 0
            break

        if not isinstance(payload, Mapping):
            break

        meta_total = (
            payload.get("meta", {}).get("results", {}).get("total")
            if isinstance(payload.get("meta"), Mapping)
            else None
        )
        if isinstance(meta_total, int) and total_available is None:
            total_available = meta_total

        results = payload.get("results")
        if not isinstance(results, list) or not results:
            break

        for raw_item in results:
            if isinstance(raw_item, Mapping):
                rec = normalizer(raw_item)
                if rec is not None:
                    records.append(rec)

        if len(results) < config.page_size:
            break
        if total_available is not None and (skip + len(results)) >= total_available:
            break

    return records, api_calls, total_available


def fetch_device_recall_pages(
    fetcher: SafeHttpFetcher,
    config: RadarConfig,
    now: datetime,
    can_query_fn: Callable[[], bool],
    on_query_fn: Callable[[], None],
) -> Tuple[List[RegulatoryRecord], int, Optional[int]]:
    """Query OpenFDA api.fda.gov/device/recall.json."""
    return _fetch_openfda_paginated(
        source="device_recall",
        base_url=OPENFDA_DEVICE_RECALL_URL,
        sort_spec="event_date_posted:desc",
        normalizer=normalize_device_recall_record,
        fetcher=fetcher,
        config=config,
        now=now,
        can_query_fn=can_query_fn,
        on_query_fn=on_query_fn,
    )


def fetch_device_510k_pages(
    fetcher: SafeHttpFetcher,
    config: RadarConfig,
    now: datetime,
    can_query_fn: Callable[[], bool],
    on_query_fn: Callable[[], None],
) -> Tuple[List[RegulatoryRecord], int, Optional[int]]:
    """Query OpenFDA api.fda.gov/device/510k.json."""
    return _fetch_openfda_paginated(
        source="device_510k",
        base_url=OPENFDA_DEVICE_510K_URL,
        sort_spec="decision_date:desc",
        normalizer=normalize_device_510k_record,
        fetcher=fetcher,
        config=config,
        now=now,
        can_query_fn=can_query_fn,
        on_query_fn=on_query_fn,
    )


def fetch_drug_enforcement_pages(
    fetcher: SafeHttpFetcher,
    config: RadarConfig,
    now: datetime,
    can_query_fn: Callable[[], bool],
    on_query_fn: Callable[[], None],
) -> Tuple[List[RegulatoryRecord], int, Optional[int]]:
    """Query OpenFDA api.fda.gov/drug/enforcement.json."""
    return _fetch_openfda_paginated(
        source="drug_enforcement",
        base_url=OPENFDA_DRUG_ENFORCEMENT_URL,
        sort_spec="report_date:desc",
        normalizer=normalize_drug_enforcement_record,
        fetcher=fetcher,
        config=config,
        now=now,
        can_query_fn=can_query_fn,
        on_query_fn=on_query_fn,
    )


def lookup_510k_by_k_number(
    k_number: str,
    fetcher: SafeHttpFetcher,
    api_key: str = "",
) -> Optional[RegulatoryRecord]:
    """Fetch a single 510(k) clearance summary by K-number from OpenFDA."""
    clean_k = str(k_number or "").strip().upper()
    if not clean_k:
        return None
    url = _build_openfda_url(
        base_url=OPENFDA_DEVICE_510K_URL,
        search_clauses=[f"k_number:{_quote_lucene_term(clean_k)}"],
        sort_spec=None,
        limit=1,
        skip=0,
        api_key=api_key,
    )
    try:
        payload = fetcher.get_json(url)
    except HttpNotFoundError:
        return None
    if not isinstance(payload, Mapping):
        return None
    results = payload.get("results")
    if not isinstance(results, list) or not results:
        return None
    first = results[0]
    if isinstance(first, Mapping):
        return normalize_device_510k_record(first)
    return None


def get_supported_sources_catalog() -> Dict[str, Any]:
    """Return official OpenFDA endpoint metadata, Zero-PII controls, and DevPulse links."""
    return {
        "server": "openfda-regulatory-radar-mcp",
        "version": "0.1.0",
        "official_endpoints": [
            {
                "source_id": "device_recall",
                "name": "OpenFDA Medical Device Recalls",
                "endpoint": OPENFDA_DEVICE_RECALL_URL,
                "method": "GET",
                "auth_required": False,
                "date_field": "event_date_posted",
            },
            {
                "source_id": "device_510k",
                "name": "OpenFDA 510(k) Premarket Notifications",
                "endpoint": OPENFDA_DEVICE_510K_URL,
                "method": "GET",
                "auth_required": False,
                "date_field": "decision_date",
            },
            {
                "source_id": "drug_enforcement",
                "name": "OpenFDA Drug Recall Enforcement Reports",
                "endpoint": OPENFDA_DRUG_ENFORCEMENT_URL,
                "method": "GET",
                "auth_required": False,
                "date_field": "report_date",
            },
        ],
        "supported_recall_classes": ["Class I", "Class II", "Class III"],
        "compliance": {
            "zero_pii": (
                "Explicitly drops additional_info_contact, contact, street addresses, and postal codes; "
                "redacts emails, phone numbers, and honorific contact names from free-text descriptions."
            ),
            "ssrf_protection": (
                "HTTPS port 443 strict allowlist on api.fda.gov; blocks private/loopback/CGNAT/link-local/IMDS "
                "IPs and obfuscated IP literals; validates redirect hops; 10 MiB bounded decompression; "
                "redacts api_key query parameters from error logs."
            ),
        },
        "ecosystem": {
            "apify_store": "https://apify.com/devpulse_labs",
            "starter_kit_gumroad": "https://havsoul.gumroad.com/l/mcp-production-starter-kit",
        },
    }
