"""JSON-RPC 2.0 stdio Model Context Protocol (MCP) Server for OpenFDA Regulatory Radar."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, IO, List, Mapping, Optional

from src import __version__
from src.engine import RadarEngine
from src.models import RadarConfig, parse_optional_budget_usd
from src.sources import get_supported_sources_catalog

MCP_PROTOCOL_VERSION: str = "2024-11-05"
PACKAGE_ROOT: Path = Path(__file__).resolve().parent.parent


def _load_pricing_plan() -> Dict[str, Any]:
    plan_path = PACKAGE_ROOT / ".actor" / "pay_per_event_plan.json"
    if plan_path.is_file():
        return json.loads(plan_path.read_text(encoding="utf-8"))
    return {"pricingModel": "PAY_PER_EVENT", "events": []}


TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "search_fda_regulatory_signals",
        "description": (
            "Query live US FDA openFDA JSON APIs (device/recall.json, device/510k.json, drug/enforcement.json) "
            "by recall class (Class I/II/III), manufacturer/applicant firm, product description, K-number, "
            "product code, and lookback window with 0-100 regulatory urgency scoring, 510(k) cross-linking, "
            "and Zero-PII scrubbing."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Free-text search query across device names, product descriptions, recall reasons, and firms.",
                    "default": "",
                },
                "keywords": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional additional OR-matched keywords.",
                },
                "firm": {
                    "type": "string",
                    "description": "Recalling firm or 510(k) applicant filter (e.g., Medtronic, Baxter, Pfizer).",
                },
                "firms": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of multiple firm/applicant names.",
                },
                "product_description": {
                    "type": "string",
                    "description": "Optional filter targeting product description or 510(k) device name.",
                },
                "product_codes": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional 3-letter FDA product codes (e.g., BTM, FRN, OLO).",
                },
                "k_numbers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional exact 510(k) K-numbers (e.g., K243861).",
                },
                "sources": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Subset of ['device_recall', 'device_510k', 'drug_enforcement'].",
                },
                "recall_classes": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Subset of ['Class I', 'Class II', 'Class III'].",
                },
                "recall_statuses": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional recall statuses (e.g., Ongoing, Open, Terminated).",
                },
                "lookback_days": {
                    "type": "integer",
                    "description": "Recent notification window in days (0 = all historical dates).",
                    "default": 90,
                },
                "crosslink_510k": {
                    "type": "boolean",
                    "description": "Cross-check recalled device K-numbers against device/510k.json.",
                    "default": True,
                },
                "max_510k_crosslinks": {
                    "type": "integer",
                    "description": "Max 510(k) K-number cross-link lookups (0-20).",
                    "default": 5,
                },
                "max_pages_per_source": {
                    "type": "integer",
                    "description": "Maximum API pages per OpenFDA endpoint (1-5).",
                    "default": 2,
                },
                "page_size": {
                    "type": "integer",
                    "description": "Records per API page (5-100).",
                    "default": 25,
                },
                "max_output_items": {
                    "type": "integer",
                    "description": "Maximum scored signals to return (1-200).",
                    "default": 30,
                },
                "max_budget_usd": {
                    "type": "number",
                    "description": "Optional finite PPE budget cap in USD.",
                },
            },
        },
    },
    {
        "name": "lookup_510k_clearance",
        "description": (
            "Inspect Zero-PII 510(k) premarket clearance metadata (applicant, device name, product code, "
            "decision date, clearance type, advisory committee) and check for any linked device recalls by K-number."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "k_number": {
                    "type": "string",
                    "description": "FDA 510(k) K-number identifier (for example: K243861).",
                },
                "keywords": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional relevance scoring keywords.",
                },
                "max_budget_usd": {
                    "type": "number",
                    "description": "Optional finite PPE budget cap in USD.",
                },
            },
            "required": ["k_number"],
        },
    },
    {
        "name": "get_fda_regulatory_brief",
        "description": (
            "Generate FDA_REGULATORY_BRIEF.md executive Markdown brief summarizing prioritized medical device "
            "recalls, drug enforcement actions, 510(k) clearances, and K-number cross-risk alerts."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": ""},
                "keywords": {"type": "array", "items": {"type": "string"}},
                "firm": {"type": "string"},
                "product_description": {"type": "string"},
                "sources": {"type": "array", "items": {"type": "string"}},
                "recall_classes": {"type": "array", "items": {"type": "string"}},
                "lookback_days": {"type": "integer", "default": 90},
                "max_output_items": {"type": "integer", "default": 15},
            },
        },
    },
    {
        "name": "list_openfda_sources",
        "description": (
            "List official OpenFDA API endpoints, supported recall classes, Zero-PII & SSRF compliance policies, "
            "and DevPulse Labs ecosystem links."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
]


RESOURCE_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "uri": "openfda-radar://sources",
        "name": "Supported OpenFDA Regulatory Endpoints",
        "description": "Official api.fda.gov endpoints, Zero-PII/SSRF controls, and DevPulse ecosystem links.",
        "mimeType": "application/json",
    },
    {
        "uri": "openfda-radar://pricing",
        "name": "Pay-Per-Event Pricing Plan",
        "description": "Apify Pay-Per-Event (PPE) event definitions and USD rates.",
        "mimeType": "application/json",
    },
]


class OpenFdaRadarMcpServer:
    """Stateless JSON-RPC 2.0 MCP server wrapping RadarEngine."""

    def __init__(self, engine: Optional[RadarEngine] = None) -> None:
        self._engine = engine or RadarEngine()

    def handle_request(self, request: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        """Process a single JSON-RPC 2.0 request object and return a response dict (or None for notifications)."""
        if not isinstance(request, Mapping):
            return self._error(None, -32600, "Invalid Request: expected JSON object.")

        req_id = request.get("id")
        method = request.get("method")
        params = request.get("params") if isinstance(request.get("params"), Mapping) else {}

        if not isinstance(method, str) or not method:
            return self._error(req_id, -32600, "Invalid Request: missing method.")

        if method.startswith("notifications/"):
            return None

        if method == "initialize":
            return self._result(
                req_id,
                {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False},
                    },
                    "serverInfo": {
                        "name": "openfda-regulatory-radar-mcp",
                        "version": __version__,
                    },
                },
            )

        if method == "ping":
            return self._result(req_id, {})

        if method == "tools/list":
            return self._result(req_id, {"tools": TOOL_DEFINITIONS})

        if method == "tools/call":
            return self._handle_tool_call(req_id, params)

        if method == "resources/list":
            return self._result(req_id, {"resources": RESOURCE_DEFINITIONS})

        if method == "resources/read":
            return self._handle_resource_read(req_id, params)

        return self._error(req_id, -32601, f"Method not found: {method}")

    def _handle_tool_call(
        self, req_id: Any, params: Mapping[str, Any]
    ) -> Dict[str, Any]:
        tool_name = str(params.get("name") or "").strip()
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, Mapping):
            return self._error(req_id, -32602, "Tool arguments must be a JSON object.")

        if tool_name == "list_openfda_sources":
            payload = get_supported_sources_catalog()
            return self._result(
                req_id,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(payload, indent=2, ensure_ascii=True),
                        }
                    ],
                    "structuredContent": payload,
                    "isError": False,
                },
            )

        if tool_name == "search_fda_regulatory_signals":
            config = RadarConfig.from_input(
                arguments,
                env_openfda_api_key=os.environ.get("OPENFDA_API_KEY"),
            )
            result = self._engine.run(config)
            summary = result.to_summary_dict()
            return self._result(
                req_id,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(summary, indent=2, ensure_ascii=True),
                        }
                    ],
                    "structuredContent": summary,
                    "isError": False,
                },
            )

        if tool_name == "lookup_510k_clearance":
            k_num = str(
                arguments.get("k_number") or arguments.get("kNumber") or ""
            ).strip()
            if not k_num:
                return self._error(req_id, -32602, "Missing required argument: k_number.")
            raw_kw = arguments.get("keywords")
            kw_list = [str(k).strip() for k in raw_kw] if isinstance(raw_kw, list) else []
            budget_usd = parse_optional_budget_usd(
                arguments.get("max_budget_usd", arguments.get("maxBudgetUsd"))
            )
            api_key = str(
                arguments.get("openfda_api_key")
                or arguments.get("openfdaApiKey")
                or os.environ.get("OPENFDA_API_KEY")
                or ""
            ).strip()
            try:
                detail = self._engine.inspect_510k(
                    k_number=k_num,
                    keywords=kw_list,
                    max_budget_usd=budget_usd,
                    api_key=api_key,
                )
            except Exception as exc:
                return self._result(
                    req_id,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": f"Error looking up 510(k) {k_num}: {exc}",
                            }
                        ],
                        "isError": True,
                    },
                )
            return self._result(
                req_id,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(detail, indent=2, ensure_ascii=True),
                        }
                    ],
                    "structuredContent": detail,
                    "isError": False,
                },
            )

        if tool_name == "get_fda_regulatory_brief":
            config = RadarConfig.from_input(
                arguments,
                env_openfda_api_key=os.environ.get("OPENFDA_API_KEY"),
            )
            result = self._engine.run(config)
            return self._result(
                req_id,
                {
                    "content": [{"type": "text", "text": result.markdown_brief}],
                    "structuredContent": {
                        "run_timestamp": result.run_timestamp,
                        "total_returned": result.total_returned,
                        "billing": result.billing,
                        "markdown_brief": result.markdown_brief,
                    },
                    "isError": False,
                },
            )

        return self._error(req_id, -32602, f"Unknown tool: {tool_name}")

    def _handle_resource_read(
        self, req_id: Any, params: Mapping[str, Any]
    ) -> Dict[str, Any]:
        uri = str(params.get("uri") or "").strip()
        if uri == "openfda-radar://sources":
            text = json.dumps(get_supported_sources_catalog(), indent=2, ensure_ascii=True)
            return self._result(
                req_id,
                {
                    "contents": [
                        {"uri": uri, "mimeType": "application/json", "text": text}
                    ]
                },
            )
        if uri == "openfda-radar://pricing":
            text = json.dumps(_load_pricing_plan(), indent=2, ensure_ascii=True)
            return self._result(
                req_id,
                {
                    "contents": [
                        {"uri": uri, "mimeType": "application/json", "text": text}
                    ]
                },
            )
        return self._error(req_id, -32602, f"Unknown resource URI: {uri}")

    def serve_stdio(
        self,
        stdin: Optional[IO[str]] = None,
        stdout: Optional[IO[str]] = None,
    ) -> None:
        """Serve newline-delimited JSON-RPC 2.0 MCP traffic over stdio."""
        in_stream = stdin or sys.stdin
        out_stream = stdout or sys.stdout

        for raw_line in in_stream:
            line = raw_line.strip()
            if not line:
                continue
            try:
                request = json.loads(line)
            except json.JSONDecodeError as exc:
                resp = self._error(None, -32700, f"Parse error: {exc}")
                out_stream.write(json.dumps(resp, ensure_ascii=True) + "\n")
                out_stream.flush()
                continue

            response = self.handle_request(request)
            if response is not None:
                out_stream.write(json.dumps(response, ensure_ascii=True) + "\n")
                out_stream.flush()

    @staticmethod
    def _result(req_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> Dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": code, "message": message},
        }


def run_mcp_stdio(engine: Optional[RadarEngine] = None) -> int:
    server = OpenFdaRadarMcpServer(engine=engine)
    server.serve_stdio()
    return 0
