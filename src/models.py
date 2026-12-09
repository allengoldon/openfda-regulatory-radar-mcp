"""Data models, input normalization, and FDA regulatory classification helpers."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

DEFAULT_USER_AGENT: str = (
    "openfda-regulatory-radar-mcp/0.1.0 (+https://apify.com/devpulse_labs)"
)

SUPPORTED_SOURCES: Tuple[str, ...] = (
    "device_recall",
    "device_510k",
    "drug_enforcement",
)

SOURCE_LABELS: Dict[str, str] = {
    "device_recall": "OpenFDA Medical Device Recalls API (device/recall.json)",
    "device_510k": "OpenFDA 510(k) Premarket Notification Clearances API (device/510k.json)",
    "drug_enforcement": "OpenFDA Drug Recall Enforcement Reports API (drug/enforcement.json)",
}

RECALL_CLASS_ALIASES: Dict[str, str] = {
    "class i": "Class I",
    "class 1": "Class I",
    "i": "Class I",
    "1": "Class I",
    "class_i": "Class I",
    "class-i": "Class I",
    "class ii": "Class II",
    "class 2": "Class II",
    "ii": "Class II",
    "2": "Class II",
    "class_ii": "Class II",
    "class-ii": "Class II",
    "class iii": "Class III",
    "class 3": "Class III",
    "iii": "Class III",
    "3": "Class III",
    "class_iii": "Class III",
    "class-iii": "Class III",
}

DEVICE_CLASS_LABELS: Dict[str, str] = {
    "1": "Class I (General Controls)",
    "2": "Class II (Special Controls)",
    "3": "Class III (Premarket Approval / High Risk)",
    "U": "Unclassified",
    "N": "Not Classified",
}


def _clean_string_list(value: Any) -> Tuple[str, ...]:
    """Normalize a list or comma-separated string into unique stripped strings."""
    if value is None:
        return ()
    items: Iterable[Any]
    if isinstance(value, str):
        items = value.split(",")
    elif isinstance(value, (list, tuple, set)):
        items = value
    else:
        return ()
    seen = set()
    cleaned: List[str] = []
    for raw in items:
        text = str(raw).strip()
        if not text:
            continue
        key = text.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(text)
    return tuple(cleaned)


def normalize_recall_class(value: Optional[str]) -> Optional[str]:
    """Normalize recall class values such as '1', 'Class I', 'class_ii' -> 'Class I'/'Class II'/'Class III'."""
    if not value:
        return None
    cleaned = " ".join(str(value).strip().split())
    if not cleaned:
        return None
    mapped = RECALL_CLASS_ALIASES.get(cleaned.lower())
    if mapped:
        return mapped
    return cleaned


def _clamp_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


def _parse_bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "y", "on"):
        return True
    if text in ("0", "false", "no", "n", "off"):
        return False
    return default


def parse_optional_budget_usd(value: Any) -> Optional[float]:
    """Parse an optional budget limit in USD safely.

    Returns ``None`` when unlimited, empty, non-finite (e.g. ``float('inf')``),
    or non-positive.
    """
    if value is None or value == "":
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(numeric) or numeric <= 0.0:
        return None
    return numeric


@dataclass
class RadarConfig:
    """Normalized execution configuration across Apify Actor, CLI, and MCP Server."""

    query: str = ""
    keywords: Tuple[str, ...] = ()
    firms: Tuple[str, ...] = ()
    product_description: str = ""
    product_codes: Tuple[str, ...] = ()
    k_numbers: Tuple[str, ...] = ()
    sources: Tuple[str, ...] = SUPPORTED_SOURCES
    recall_classes: Tuple[str, ...] = ()
    recall_statuses: Tuple[str, ...] = ()
    lookback_days: int = 90
    crosslink_510k: bool = True
    max_510k_crosslinks: int = 5
    max_pages_per_source: int = 2
    page_size: int = 25
    max_output_items: int = 30
    openfda_api_key: str = ""
    max_budget_usd: Optional[float] = None

    @property
    def search_terms(self) -> Tuple[str, ...]:
        """Deduplicated query + keywords + product_description terms for relevance scoring."""
        seen = set()
        terms: List[str] = []
        for raw in (self.query, self.product_description, *self.keywords):
            t = raw.strip()
            if not t:
                continue
            low = t.lower()
            if low not in seen:
                seen.add(low)
                terms.append(t)
        return tuple(terms)

    @classmethod
    def from_input(
        cls,
        raw: Optional[Mapping[str, Any]] = None,
        env_max_charge_usd: Optional[str] = None,
        env_openfda_api_key: Optional[str] = None,
    ) -> "RadarConfig":
        data = dict(raw or {})

        query = str(data.get("query") or "").strip()
        keywords = _clean_string_list(data.get("keywords"))

        firm_single = str(data.get("firm") or data.get("recalling_firm") or "").strip()
        firms_extra = _clean_string_list(data.get("firms"))
        combined_firms = _clean_string_list(
            ([firm_single] if firm_single else []) + list(firms_extra)
        )

        product_description = str(
            data.get("productDescription")
            or data.get("product_description")
            or ""
        ).strip()

        raw_codes = _clean_string_list(
            data.get("productCodes") or data.get("product_codes")
        )
        product_codes = tuple(c.upper() for c in raw_codes)

        raw_k = _clean_string_list(data.get("kNumbers") or data.get("k_numbers"))
        k_numbers = tuple(k.upper() for k in raw_k)

        raw_sources = _clean_string_list(data.get("sources"))
        sources_list = [s.lower() for s in raw_sources if s.lower() in SUPPORTED_SOURCES]
        sources = tuple(sources_list) if sources_list else SUPPORTED_SOURCES

        raw_classes = _clean_string_list(
            data.get("recallClasses") or data.get("recall_classes")
        )
        normalized_classes: List[str] = []
        seen_cls = set()
        for c in raw_classes:
            norm = normalize_recall_class(c)
            if norm and norm.lower() not in seen_cls:
                seen_cls.add(norm.lower())
                normalized_classes.append(norm)

        recall_statuses = _clean_string_list(
            data.get("recallStatuses") or data.get("recall_statuses")
        )

        lookback_days = _clamp_int(
            data.get("lookbackDays", data.get("lookback_days")),
            default=90,
            minimum=0,
            maximum=3650,
        )
        crosslink_510k = _parse_bool(
            data.get("crosslink510k", data.get("crosslink_510k")),
            default=True,
        )
        max_510k_crosslinks = _clamp_int(
            data.get("max510kCrosslinks", data.get("max_510k_crosslinks")),
            default=5,
            minimum=0,
            maximum=20,
        )
        max_pages_per_source = _clamp_int(
            data.get("maxPagesPerSource", data.get("max_pages_per_source")),
            default=2,
            minimum=1,
            maximum=5,
        )
        page_size = _clamp_int(
            data.get("pageSize", data.get("page_size")),
            default=25,
            minimum=5,
            maximum=100,
        )
        max_output_items = _clamp_int(
            data.get("maxOutputItems", data.get("max_output_items")),
            default=30,
            minimum=1,
            maximum=200,
        )

        openfda_api_key = str(
            data.get("openfdaApiKey")
            or data.get("openfda_api_key")
            or env_openfda_api_key
            or ""
        ).strip()

        budget_usd = parse_optional_budget_usd(
            data.get("maxBudgetUsd", data.get("max_budget_usd"))
        )
        if budget_usd is None:
            raw_cents = data.get("maxBudgetCents", data.get("max_budget_cents"))
            if raw_cents is not None and raw_cents != "":
                try:
                    cents_val = float(raw_cents)
                except (TypeError, ValueError):
                    cents_val = 0.0
                if math.isfinite(cents_val) and cents_val > 0.0:
                    budget_usd = round(cents_val / 100.0, 6)
        if budget_usd is None and env_max_charge_usd is not None:
            budget_usd = parse_optional_budget_usd(env_max_charge_usd)

        return cls(
            query=query,
            keywords=keywords,
            firms=combined_firms,
            product_description=product_description,
            product_codes=product_codes,
            k_numbers=k_numbers,
            sources=sources,
            recall_classes=tuple(normalized_classes),
            recall_statuses=recall_statuses,
            lookback_days=lookback_days,
            crosslink_510k=crosslink_510k,
            max_510k_crosslinks=max_510k_crosslinks,
            max_pages_per_source=max_pages_per_source,
            page_size=page_size,
            max_output_items=max_output_items,
            openfda_api_key=openfda_api_key,
            max_budget_usd=budget_usd,
        )

    def to_safe_dict(self) -> Dict[str, Any]:
        """Serialize configuration with secrets redacted."""
        return {
            "query": self.query,
            "keywords": list(self.keywords),
            "firms": list(self.firms),
            "product_description": self.product_description,
            "product_codes": list(self.product_codes),
            "k_numbers": list(self.k_numbers),
            "sources": list(self.sources),
            "recall_classes": list(self.recall_classes),
            "recall_statuses": list(self.recall_statuses),
            "lookback_days": self.lookback_days,
            "crosslink_510k": self.crosslink_510k,
            "max_510k_crosslinks": self.max_510k_crosslinks,
            "max_pages_per_source": self.max_pages_per_source,
            "page_size": self.page_size,
            "max_output_items": self.max_output_items,
            "openfda_api_key_configured": bool(self.openfda_api_key),
            "max_budget_usd": self.max_budget_usd,
        }


@dataclass
class RegulatoryRecord:
    """Normalized, Zero-PII OpenFDA regulatory record (recall, enforcement, or 510(k))."""

    record_id: str
    source: str
    record_type: str
    firm_name: str
    title: str
    product_description: str
    reason_or_summary: str
    recall_class: Optional[str] = None
    classification_source: str = "official_fda"
    device_class: Optional[str] = None
    regulatory_status: str = ""
    notice_date: Optional[str] = None
    initiated_date: Optional[str] = None
    days_since_notice: Optional[int] = None
    product_code: Optional[str] = None
    k_numbers: List[str] = field(default_factory=list)
    pma_numbers: List[str] = field(default_factory=list)
    application_numbers: List[str] = field(default_factory=list)
    ndc_codes: List[str] = field(default_factory=list)
    clearance_type: Optional[str] = None
    advisory_committee: Optional[str] = None
    regulation_number: Optional[str] = None
    expedited_review: bool = False
    third_party_review: bool = False
    distribution_pattern: str = ""
    product_quantity: str = ""
    root_cause: str = ""
    action_summary: str = ""
    voluntary_mandated: str = ""
    city: str = ""
    state: str = ""
    country: str = ""
    linked_510k_clearances: List[Dict[str, Any]] = field(default_factory=list)
    recall_cross_risk_flag: bool = False
    matched_keywords: List[str] = field(default_factory=list)
    regulatory_urgency_score: float = 0.0
    relevance_match_score: float = 0.0
    priority_score: float = 0.0
    urgency_tier: str = "low"
    official_url: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SourceExecutionStat:
    """Per-endpoint telemetry emitted in the summary report."""

    source: str
    source_label: str
    enabled: bool = True
    api_calls: int = 0
    total_available: Optional[int] = None
    records_fetched: int = 0
    records_matched: int = 0
    error: Optional[str] = None
    elapsed_ms: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RadarRunResult:
    """Complete execution bundle for Apify Dataset, KV OUTPUT, CLI, and MCP."""

    run_timestamp: str
    config: Dict[str, Any]
    total_scanned: int
    total_matched: int
    total_deduplicated: int
    total_returned: int
    crosslinks_fetched: int
    cross_risk_alerts: int
    source_stats: List[SourceExecutionStat]
    billing: Dict[str, Any]
    signals: List[RegulatoryRecord]
    markdown_brief: str

    def to_summary_dict(self) -> Dict[str, Any]:
        return {
            "run_timestamp": self.run_timestamp,
            "config": self.config,
            "total_scanned": self.total_scanned,
            "total_matched": self.total_matched,
            "total_deduplicated": self.total_deduplicated,
            "total_returned": self.total_returned,
            "crosslinks_fetched": self.crosslinks_fetched,
            "cross_risk_alerts": self.cross_risk_alerts,
            "source_stats": [s.to_dict() for s in self.source_stats],
            "billing": self.billing,
            "signals": [item.to_dict() for item in self.signals],
        }
