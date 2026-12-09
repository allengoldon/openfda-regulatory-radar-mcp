"""Core orchestration, deduplication, 0-100 urgency scoring, and FDA_REGULATORY_BRIEF.md generator."""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from src.billing import (
    BillingLedger,
    EVENT_510K_CROSSLINK,
    EVENT_ACTOR_START,
    EVENT_API_QUERY,
    EVENT_SIGNAL_EMITTED,
)
from src.fetcher import FetchError, SafeHttpFetcher
from src.models import (
    RadarConfig,
    RadarRunResult,
    RegulatoryRecord,
    SOURCE_LABELS,
    SourceExecutionStat,
)
from src.sources import (
    fetch_device_510k_pages,
    fetch_device_recall_pages,
    fetch_drug_enforcement_pages,
    format_utc_iso,
    lookup_510k_by_k_number,
    match_and_filter_record,
    parse_date_utc,
)

_NORM_RE = re.compile(r"[^a-z0-9]+")


def _normalize_fingerprint(text: str) -> str:
    return _NORM_RE.sub(" ", text.lower()).strip()


def compute_dedup_key(record: RegulatoryRecord) -> str:
    """Compute a deterministic fingerprint to collapse duplicate regulatory reports."""
    firm_norm = _normalize_fingerprint(record.firm_name)[:50]
    if record.source == "device_510k":
        return f"device_510k|{record.record_id}"
    title_norm = _normalize_fingerprint(record.title)[:90]
    day = record.notice_date[:10] if record.notice_date else ""
    return f"{record.source}|{record.record_id}|{firm_norm}|{title_norm}|{day}"


def score_regulatory_record(
    record: RegulatoryRecord,
    config: RadarConfig,
    now: datetime,
    recalled_product_codes: Set[str],
    recalled_k_numbers: Set[str],
) -> RegulatoryRecord:
    """Compute 0-100 regulatory_urgency_score, relevance_match_score, and priority_score."""
    days_since: Optional[int] = None
    if record.notice_date:
        dt = parse_date_utc(record.notice_date)
        if dt is not None:
            delta_days = int((now.astimezone(timezone.utc) - dt).total_seconds() // 86400)
            days_since = max(0, delta_days)
    record.days_since_notice = days_since

    # 1. Regulatory Urgency Score (0-100)
    if record.record_type == "device_510k_clearance":
        # 510(k) Clearance Surveillance Score (0-100)
        if days_since is None:
            recency_pts = 8.0
        elif days_since <= 7:
            recency_pts = 35.0
        elif days_since <= 30:
            recency_pts = 28.0
        elif days_since <= 90:
            recency_pts = 20.0
        elif days_since <= 180:
            recency_pts = 12.0
        else:
            recency_pts = 5.0

        device_pts = 0.0
        if record.expedited_review:
            device_pts += 15.0
        if record.device_class == "3":
            device_pts += 15.0
        elif record.device_class == "2":
            device_pts += 10.0
        else:
            device_pts += 5.0
        if (record.clearance_type or "").lower() in ("special", "abbreviated"):
            device_pts += 8.0

        cross_pts = 0.0
        k_overlap = any(k.upper() in recalled_k_numbers for k in record.k_numbers)
        code_overlap = bool(
            record.product_code and record.product_code.upper() in recalled_product_codes
        )
        if k_overlap or code_overlap:
            record.recall_cross_risk_flag = True
            cross_pts = 22.0 if k_overlap else 14.0

        meta_pts = 5.0
        if record.advisory_committee:
            meta_pts += 3.0
        if record.regulation_number:
            meta_pts += 2.0

        urgency_score = recency_pts + device_pts + cross_pts + meta_pts
    else:
        # Medical Device Recall & Drug Enforcement Urgency Score (0-100)
        rc = (record.recall_class or "").lower()
        if rc == "class i":
            severity_pts = 45.0
        elif rc == "class ii":
            severity_pts = 28.0
        elif rc == "class iii":
            severity_pts = 12.0
        else:
            severity_pts = 20.0

        status_low = record.regulatory_status.lower()
        if any(tok in status_low for tok in ("ongoing", "open")):
            status_pts = 25.0
        elif "not yet" in status_low or "pending" in status_low:
            status_pts = 18.0
        elif any(tok in status_low for tok in ("terminated", "completed")):
            status_pts = 5.0
        else:
            status_pts = 15.0

        if days_since is None:
            recency_pts = 6.0
        elif days_since <= 7:
            recency_pts = 20.0
        elif days_since <= 30:
            recency_pts = 16.0
        elif days_since <= 90:
            recency_pts = 11.0
        elif days_since <= 180:
            recency_pts = 6.0
        else:
            recency_pts = 2.0

        scope_pts = 0.0
        dist_low = record.distribution_pattern.lower()
        if any(tok in dist_low for tok in ("nationwide", "worldwide", "ous", "international")):
            scope_pts += 5.0
        elif dist_low:
            scope_pts += 2.0
        if record.k_numbers or record.application_numbers or record.device_class == "3":
            scope_pts += 3.0
        if record.linked_510k_clearances:
            scope_pts += 2.0

        urgency_score = severity_pts + status_pts + recency_pts + scope_pts

    urgency_score = max(0.0, min(100.0, round(urgency_score, 1)))
    record.regulatory_urgency_score = urgency_score

    if urgency_score >= 80.0:
        record.urgency_tier = "critical"
    elif urgency_score >= 60.0:
        record.urgency_tier = "high"
    elif urgency_score >= 40.0:
        record.urgency_tier = "medium"
    else:
        record.urgency_tier = "low"

    # 2. Relevance Match Score (0-100)
    terms = config.search_terms
    title_low = record.title.lower()
    if terms:
        matched_cnt = len(record.matched_keywords)
        coverage = min(1.0, matched_cnt / max(1, min(len(terms), 3)))
        title_hits = sum(1 for kw in record.matched_keywords if kw.lower() in title_low)
        kw_pts = min(55.0, 32.0 * coverage + min(23.0, 14.0 * title_hits))
    else:
        kw_pts = 35.0

    firm_pts = 15.0 if config.firms else 8.0
    class_pts = 15.0 if config.recall_classes and record.recall_class else 10.0

    completeness_pts = 0.0
    if record.firm_name:
        completeness_pts += 3.0
    if record.notice_date:
        completeness_pts += 3.0
    if record.product_code or record.ndc_codes or record.application_numbers:
        completeness_pts += 3.0
    if record.k_numbers:
        completeness_pts += 3.0
    if record.official_url:
        completeness_pts += 3.0

    relevance = max(0.0, min(100.0, round(kw_pts + firm_pts + class_pts + completeness_pts, 1)))
    record.relevance_match_score = relevance
    record.priority_score = round(0.65 * urgency_score + 0.35 * relevance, 1)
    return record


def render_fda_regulatory_brief(
    run_timestamp: str,
    config: RadarConfig,
    total_scanned: int,
    total_matched: int,
    total_deduplicated: int,
    signals: Sequence[RegulatoryRecord],
    source_stats: Sequence[SourceExecutionStat],
    billing: Dict[str, Any],
    crosslinks_fetched: int,
    cross_risk_alerts: int,
) -> str:
    """Render FDA_REGULATORY_BRIEF.md executive Markdown brief."""
    lines: List[str] = [
        "# FDA Regulatory Intelligence Brief (`FDA_REGULATORY_BRIEF.md`)",
        "",
        f"- **Generated At (UTC):** `{run_timestamp}`",
        f"- **Query / Keywords:** `{config.query or '(all)'}` | Keywords: `{', '.join(config.keywords) or 'none'}`",
        f"- **Firm Filter:** `{', '.join(config.firms) or 'all'}` | **Recall Classes:** `{', '.join(config.recall_classes) or 'all'}` | **Window:** `{config.lookback_days} days`",
        f"- **Pipeline Funnel:** `{total_scanned}` scanned -> `{total_matched}` matched -> `{total_deduplicated}` deduplicated -> `{len(signals)}` emitted",
        f"- **510(k) Cross-Links:** `{crosslinks_fetched}` fetched | **Cross-Risk Overlap Alerts:** `{cross_risk_alerts}`",
        f"- **PPE Billing Total:** `${billing.get('total_usd', 0):.6f}` (`{billing.get('total_micro_usd', 0)}` micro-USD)",
        "",
        "## Endpoint Telemetry",
        "",
        "| Endpoint | API Calls | Total Available | Fetched | Matched | Elapsed (ms) | Status |",
        "| --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for st in source_stats:
        avail = str(st.total_available) if st.total_available is not None else "n/a"
        status_str = f"Error: {st.error}" if st.error else "OK"
        lines.append(
            f"| `{st.source}` | {st.api_calls} | {avail} | {st.records_fetched} | "
            f"{st.records_matched} | {st.elapsed_ms} | {status_str} |"
        )

    tier_counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    class_counts = {"Class I": 0, "Class II": 0, "Class III": 0, "510(k) Clearance": 0, "Other": 0}
    for sig in signals:
        tier_counts[sig.urgency_tier] = tier_counts.get(sig.urgency_tier, 0) + 1
        if sig.record_type == "device_510k_clearance":
            class_counts["510(k) Clearance"] += 1
        elif sig.recall_class in ("Class I", "Class II", "Class III"):
            class_counts[sig.recall_class] += 1
        else:
            class_counts["Other"] += 1

    lines.extend(
        [
            "",
            "## Urgency & Classification Breakdown",
            "",
            f"- **Urgency Tiers:** Critical (`{tier_counts['critical']}`), High (`{tier_counts['high']}`), Medium (`{tier_counts['medium']}`), Low (`{tier_counts['low']}`)",
            f"- **Signal Mix:** Class I (`{class_counts['Class I']}`), Class II (`{class_counts['Class II']}`), Class III (`{class_counts['Class III']}`), 510(k) Clearances (`{class_counts['510(k) Clearance']}`)",
        ]
    )

    recalls = [s for s in signals if s.record_type != "device_510k_clearance"]
    clearances = [s for s in signals if s.record_type == "device_510k_clearance"]

    lines.extend(["", "## Top Recall & Enforcement Signals", ""])
    if not recalls:
        lines.append("_No matching recall or enforcement signals in this query window._")
    else:
        for idx, rec in enumerate(recalls[:10], start=1):
            cls_tag = rec.recall_class or "Unclassified"
            if rec.classification_source == "inferred_device_recall_signal":
                cls_tag = f"{cls_tag} (Inferred)"
            lines.extend(
                [
                    f"### {idx}. [{rec.record_id}] {rec.title}",
                    f"- **Urgency:** `{rec.regulatory_urgency_score}/100` (`{rec.urgency_tier}`) | **Class:** `{cls_tag}` | **Status:** `{rec.regulatory_status}`",
                    f"- **Firm:** {rec.firm_name} | **Notice Date:** `{rec.notice_date or 'n/a'}` | **Source:** `{rec.source}`",
                    f"- **Identifiers:** Product Code `{rec.product_code or 'n/a'}` | K-Numbers: `{', '.join(rec.k_numbers) or 'none'}` | Apps: `{', '.join(rec.application_numbers) or 'none'}`",
                    f"- **Summary:** {rec.reason_or_summary[:320]}",
                    f"- **Reference:** {rec.official_url}",
                    "",
                ]
            )

    lines.extend(["## Top 510(k) Premarket Clearances & Predicate Signals", ""])
    if not clearances:
        lines.append("_No matching 510(k) clearances in this query window._")
    else:
        for idx, rec in enumerate(clearances[:10], start=1):
            cross_badge = " **[RECALL PRODUCT-CODE / K-NUMBER OVERLAP]**" if rec.recall_cross_risk_flag else ""
            lines.extend(
                [
                    f"### {idx}. [{rec.record_id}] {rec.title}{cross_badge}",
                    f"- **Surveillance Score:** `{rec.regulatory_urgency_score}/100` (`{rec.urgency_tier}`) | **Clearance Type:** `{rec.clearance_type or 'Traditional'}` | **Decision:** `{rec.regulatory_status}`",
                    f"- **Applicant:** {rec.firm_name} | **Decision Date:** `{rec.notice_date or 'n/a'}` | **Device Class:** `{rec.device_class or 'n/a'}`",
                    f"- **Panel / Code:** `{rec.advisory_committee or 'n/a'}` | Product Code `{rec.product_code or 'n/a'}` | Regulation `{rec.regulation_number or 'n/a'}`",
                    f"- **Reference:** {rec.official_url}",
                    "",
                ]
            )

    lines.extend(
        [
            "---",
            "_Compliance Note: Generated exclusively from official public US FDA openFDA APIs (`api.fda.gov`). "
            "All individual contact fields and street addresses are scrubbed (Zero-PII). Not legal or medical advice._",
            "",
            "### DevPulse Labs Ecosystem",
            "- Explore more Zero-PII regulatory & research intelligence Actors: [https://apify.com/devpulse_labs](https://apify.com/devpulse_labs)",
            "- Build hardened MCP servers faster: [MCP Production Starter Kit ($29/$49)](https://havsoul.gumroad.com/l/mcp-production-starter-kit)",
            "",
        ]
    )
    return "\n".join(lines)


class RadarEngine:
    """Orchestrates OpenFDA queries, 510(k) cross-linking, Zero-PII scoring, and billing."""

    def __init__(
        self,
        fetcher: Optional[SafeHttpFetcher] = None,
        now_fn: Optional[Callable[[], datetime]] = None,
    ) -> None:
        self._fetcher = fetcher or SafeHttpFetcher()
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))

    def run(
        self,
        config: RadarConfig,
        charge_callback: Optional[Callable[[str, int], None]] = None,
    ) -> RadarRunResult:
        now = self._now_fn()
        run_timestamp = format_utc_iso(now) or ""
        ledger = BillingLedger(
            max_budget_usd=config.max_budget_usd,
            charge_callback=charge_callback,
        )
        ledger.charge(EVENT_ACTOR_START, 1)

        source_handlers = {
            "device_recall": fetch_device_recall_pages,
            "device_510k": fetch_device_510k_pages,
            "drug_enforcement": fetch_drug_enforcement_pages,
        }

        all_matched: List[RegulatoryRecord] = []
        source_stats: List[SourceExecutionStat] = []
        total_scanned = 0

        for src in config.sources:
            fn = source_handlers.get(src)
            if fn is None:
                continue
            stat = SourceExecutionStat(
                source=src,
                source_label=SOURCE_LABELS.get(src, src),
                enabled=True,
            )
            t0 = time.monotonic()
            try:
                raw_records, calls, total_avail = fn(
                    fetcher=self._fetcher,
                    config=config,
                    now=now,
                    can_query_fn=lambda: ledger.can_afford(EVENT_API_QUERY, 1),
                    on_query_fn=lambda: ledger.charge(EVENT_API_QUERY, 1),
                )
                stat.api_calls = calls
                stat.total_available = total_avail
                stat.records_fetched = len(raw_records)
                total_scanned += len(raw_records)

                for rec in raw_records:
                    if match_and_filter_record(rec, config, now):
                        all_matched.append(rec)
                        stat.records_matched += 1
            except FetchError as exc:
                stat.error = str(exc)
            stat.elapsed_ms = int((time.monotonic() - t0) * 1000)
            source_stats.append(stat)

        # Deduplicate matched records
        dedup_map: Dict[str, RegulatoryRecord] = {}
        for rec in all_matched:
            key = compute_dedup_key(rec)
            if key not in dedup_map:
                dedup_map[key] = rec
        deduped = list(dedup_map.values())

        # Index already fetched 510(k) clearances and recalled identifiers
        known_510k: Dict[str, RegulatoryRecord] = {
            r.record_id.upper(): r
            for r in deduped
            if r.source == "device_510k"
        }
        recalled_product_codes: Set[str] = {
            r.product_code.upper()
            for r in deduped
            if r.record_type != "device_510k_clearance" and r.product_code
        }
        recalled_k_numbers: Set[str] = set()
        for r in deduped:
            if r.record_type != "device_510k_clearance":
                for k in r.k_numbers:
                    recalled_k_numbers.add(k.upper())

        # Cross-link K-numbers on recalled devices against device/510k.json
        crosslinks_fetched = 0
        if config.crosslink_510k and config.max_510k_crosslinks > 0:
            for rec in deduped:
                if rec.source != "device_recall" or not rec.k_numbers:
                    continue
                for k_num in rec.k_numbers:
                    k_upper = k_num.upper()
                    cached = known_510k.get(k_upper)
                    if cached is None and crosslinks_fetched < config.max_510k_crosslinks:
                        if ledger.can_afford(EVENT_510K_CROSSLINK, 1):
                            ledger.charge(EVENT_510K_CROSSLINK, 1)
                            crosslinks_fetched += 1
                            try:
                                fetched_510k = lookup_510k_by_k_number(
                                    k_upper,
                                    self._fetcher,
                                    api_key=config.openfda_api_key,
                                )
                                if fetched_510k is not None:
                                    known_510k[k_upper] = fetched_510k
                                    cached = fetched_510k
                            except FetchError:
                                cached = None
                    if cached is not None:
                        rec.linked_510k_clearances.append(
                            {
                                "k_number": cached.record_id,
                                "applicant": cached.firm_name,
                                "device_name": cached.title,
                                "decision_date": cached.notice_date,
                                "clearance_type": cached.clearance_type,
                                "product_code": cached.product_code,
                                "official_url": cached.official_url,
                            }
                        )

        # Score and rank
        for rec in deduped:
            score_regulatory_record(
                rec,
                config=config,
                now=now,
                recalled_product_codes=recalled_product_codes,
                recalled_k_numbers=recalled_k_numbers,
            )

        deduped.sort(
            key=lambda r: (
                r.priority_score,
                r.regulatory_urgency_score,
                r.notice_date or "",
            ),
            reverse=True,
        )

        # Apply output cap & finite PPE budget cap
        max_emit = config.max_output_items
        affordable = ledger.max_affordable_units(EVENT_SIGNAL_EMITTED)
        if affordable is not None:
            max_emit = min(max_emit, affordable)

        emitted = deduped[: max(0, max_emit)]
        if emitted:
            ledger.charge(EVENT_SIGNAL_EMITTED, len(emitted))

        cross_risk_alerts = sum(1 for r in emitted if r.recall_cross_risk_flag)
        billing_dict = ledger.to_dict()

        brief = render_fda_regulatory_brief(
            run_timestamp=run_timestamp,
            config=config,
            total_scanned=total_scanned,
            total_matched=len(all_matched),
            total_deduplicated=len(deduped),
            signals=emitted,
            source_stats=source_stats,
            billing=billing_dict,
            crosslinks_fetched=crosslinks_fetched,
            cross_risk_alerts=cross_risk_alerts,
        )

        return RadarRunResult(
            run_timestamp=run_timestamp,
            config=config.to_safe_dict(),
            total_scanned=total_scanned,
            total_matched=len(all_matched),
            total_deduplicated=len(deduped),
            total_returned=len(emitted),
            crosslinks_fetched=crosslinks_fetched,
            cross_risk_alerts=cross_risk_alerts,
            source_stats=source_stats,
            billing=billing_dict,
            signals=emitted,
            markdown_brief=brief,
        )

    def inspect_510k(
        self,
        k_number: str,
        keywords: Sequence[str] = (),
        max_budget_usd: Optional[float] = None,
        api_key: str = "",
    ) -> Dict[str, Any]:
        """Retrieve and score a single 510(k) clearance plus any linked device recalls."""
        now = self._now_fn()
        ledger = BillingLedger(max_budget_usd=max_budget_usd)
        ledger.charge(EVENT_ACTOR_START, 1)

        clean_k = str(k_number or "").strip().upper()
        if not clean_k:
            raise ValueError("k_number cannot be empty")

        if not ledger.charge(EVENT_API_QUERY, 1):
            raise RuntimeError("Budget cap exceeded before querying OpenFDA 510(k).")

        record = lookup_510k_by_k_number(clean_k, self._fetcher, api_key=api_key)
        if record is None:
            return {
                "found": False,
                "k_number": clean_k,
                "billing": ledger.to_dict(),
            }

        # Check whether any device recalls reference this K-number
        cfg = RadarConfig(
            k_numbers=(clean_k,),
            keywords=tuple(keywords),
            sources=("device_recall",),
            lookback_days=0,
            max_pages_per_source=1,
            page_size=10,
            openfda_api_key=api_key,
        )
        linked_recalls: List[Dict[str, Any]] = []
        if ledger.can_afford(EVENT_API_QUERY, 1):
            recalls, _, _ = fetch_device_recall_pages(
                fetcher=self._fetcher,
                config=cfg,
                now=now,
                can_query_fn=lambda: ledger.can_afford(EVENT_API_QUERY, 1),
                on_query_fn=lambda: ledger.charge(EVENT_API_QUERY, 1),
            )
            for rec in recalls:
                score_regulatory_record(rec, cfg, now, set(), {clean_k})
                linked_recalls.append(rec.to_dict())

        recalled_k_set = {clean_k} if linked_recalls else set()
        score_regulatory_record(record, cfg, now, set(), recalled_k_set)
        ledger.charge(EVENT_SIGNAL_EMITTED, 1)

        return {
            "found": True,
            "k_number": clean_k,
            "clearance": record.to_dict(),
            "linked_device_recalls": linked_recalls,
            "billing": ledger.to_dict(),
        }
