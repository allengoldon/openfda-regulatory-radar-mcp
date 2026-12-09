"""Apify Actor and local CLI entrypoint for OpenFDA Regulatory Radar MCP."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from src.engine import RadarEngine
from src.mcp_server import run_mcp_stdio
from src.models import RadarConfig, SUPPORTED_SOURCES


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="openfda-regulatory-radar-mcp",
        description=(
            "Query live US FDA openFDA device recalls, 510(k) clearances, and drug "
            "enforcement reports with Zero-PII scrubbing and 0-100 urgency scoring."
        ),
    )
    parser.add_argument("--query", type=str, default="", help="Primary search query.")
    parser.add_argument(
        "--keywords",
        type=str,
        default="",
        help="Comma-separated keywords (OR-matched alongside --query).",
    )
    parser.add_argument(
        "--firm",
        type=str,
        default="",
        help="Filter by manufacturer, applicant, or recalling firm.",
    )
    parser.add_argument(
        "--firms",
        type=str,
        default="",
        help="Comma-separated firm names.",
    )
    parser.add_argument(
        "--product-description",
        type=str,
        default="",
        help="Filter by product description or 510(k) device name.",
    )
    parser.add_argument(
        "--product-codes",
        type=str,
        default="",
        help="Comma-separated 3-letter FDA product codes (e.g., BTM,FRN).",
    )
    parser.add_argument(
        "--k-numbers",
        type=str,
        default="",
        help="Comma-separated 510(k) K-numbers (e.g., K243861).",
    )
    parser.add_argument(
        "--sources",
        type=str,
        default=",".join(SUPPORTED_SOURCES),
        help="Comma-separated OpenFDA sources: device_recall,device_510k,drug_enforcement.",
    )
    parser.add_argument(
        "--recall-classes",
        type=str,
        default="",
        help="Comma-separated recall classes: Class I,Class II,Class III.",
    )
    parser.add_argument(
        "--recall-statuses",
        type=str,
        default="",
        help="Comma-separated recall statuses (e.g., Ongoing,Open,Terminated).",
    )
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=90,
        help="Recent notification window in days (0 disables date filter).",
    )
    parser.add_argument(
        "--no-crosslink-510k",
        action="store_true",
        help="Disable automatic K-number cross-linking against device/510k.json.",
    )
    parser.add_argument(
        "--max-510k-crosslinks",
        type=int,
        default=5,
        help="Maximum 510(k) K-number cross-link lookups (0-20).",
    )
    parser.add_argument(
        "--max-pages-per-source",
        type=int,
        default=2,
        help="Maximum paginated API calls per OpenFDA endpoint (1-5).",
    )
    parser.add_argument(
        "--page-size",
        type=int,
        default=25,
        help="Records per OpenFDA API page (5-100).",
    )
    parser.add_argument(
        "--max-output-items",
        type=int,
        default=30,
        help="Maximum ranked regulatory signals to return (1-200).",
    )
    parser.add_argument(
        "--max-budget-usd",
        type=float,
        default=None,
        help="Optional finite PPE budget cap in USD.",
    )
    parser.add_argument(
        "--format",
        choices=("json", "markdown"),
        default="json",
        help="Stdout format for local CLI execution.",
    )
    parser.add_argument(
        "--output-json",
        type=str,
        default=None,
        help="Optional file path to write the full JSON report.",
    )
    parser.add_argument(
        "--output-md",
        type=str,
        default=None,
        help="Optional file path to write FDA_REGULATORY_BRIEF.md.",
    )
    parser.add_argument(
        "--mcp",
        action="store_true",
        help="Run as a JSON-RPC 2.0 stdio Model Context Protocol (MCP) server.",
    )
    return parser


def _config_from_cli_args(args: argparse.Namespace) -> RadarConfig:
    raw: Dict[str, Any] = {
        "query": args.query,
        "keywords": args.keywords,
        "firm": args.firm,
        "firms": args.firms,
        "product_description": args.product_description,
        "product_codes": args.product_codes,
        "k_numbers": args.k_numbers,
        "sources": args.sources,
        "recall_classes": args.recall_classes,
        "recall_statuses": args.recall_statuses,
        "lookback_days": args.lookback_days,
        "crosslink_510k": not args.no_crosslink_510k,
        "max_510k_crosslinks": args.max_510k_crosslinks,
        "max_pages_per_source": args.max_pages_per_source,
        "page_size": args.page_size,
        "max_output_items": args.max_output_items,
    }
    if args.max_budget_usd is not None:
        raw["max_budget_usd"] = args.max_budget_usd

    return RadarConfig.from_input(
        raw,
        env_max_charge_usd=os.environ.get("ACTOR_MAX_TOTAL_CHARGE_USD"),
        env_openfda_api_key=os.environ.get("OPENFDA_API_KEY"),
    )


def run_cli(
    argv: Optional[Sequence[str]] = None,
    engine: Optional[RadarEngine] = None,
) -> int:
    """Execute the standalone CLI or MCP stdio server."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.mcp:
        return run_mcp_stdio(engine=engine)

    config = _config_from_cli_args(args)
    active_engine = engine or RadarEngine()
    result = active_engine.run(config)
    summary = result.to_summary_dict()

    if args.output_json:
        out_json = Path(args.output_json)
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(
            json.dumps(summary, indent=2, ensure_ascii=True) + "\n",
            encoding="utf-8",
        )

    if args.output_md:
        out_md = Path(args.output_md)
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(result.markdown_brief, encoding="utf-8")

    if args.format == "markdown":
        sys.stdout.write(result.markdown_brief)
    else:
        sys.stdout.write(json.dumps(summary, indent=2, ensure_ascii=True) + "\n")
    sys.stdout.flush()
    return 0


async def run_apify_actor() -> None:
    """Run inside the Apify platform runtime with PPE charging and Dataset/KV outputs."""
    from apify import Actor  # type: ignore[import-not-found]

    async with Actor:
        raw_input = await Actor.get_input() or {}
        config = RadarConfig.from_input(
            raw_input,
            env_max_charge_usd=os.environ.get("ACTOR_MAX_TOTAL_CHARGE_USD"),
            env_openfda_api_key=os.environ.get("OPENFDA_API_KEY"),
        )
        engine = RadarEngine()
        result = await asyncio.to_thread(engine.run, config)

        charge_fn = getattr(Actor, "charge", None)
        if callable(charge_fn):
            for event_name, count in result.billing.get("events", {}).items():
                if count > 0:
                    try:
                        await charge_fn(event_name=event_name, count=int(count))
                    except Exception as exc:  # pragma: no cover - platform SDK fallback
                        Actor.log.warning(
                            f"PPE charge warning for {event_name} x{count}: {exc}"
                        )

        if result.signals:
            await Actor.push_data([item.to_dict() for item in result.signals])

        await Actor.set_value("OUTPUT", result.to_summary_dict())
        await Actor.set_value(
            "FDA_REGULATORY_BRIEF.md",
            result.markdown_brief,
            content_type="text/markdown",
        )
        Actor.log.info(
            f"Completed OpenFDA Regulatory Radar run: scanned={result.total_scanned}, "
            f"returned={result.total_returned}, total_usd={result.billing.get('total_usd')}"
        )


def _should_use_apify_runtime(argv: Sequence[str]) -> bool:
    if argv:
        return False
    if os.environ.get("APIFY_IS_AT_HOME", "").strip().lower() in ("1", "true", "yes"):
        return True
    try:
        import apify  # noqa: F401  # type: ignore[import-not-found]
    except ImportError:
        return False
    return bool(os.environ.get("APIFY_DEFAULT_KEY_VALUE_STORE_ID"))


def main(argv: Optional[Sequence[str]] = None) -> int:
    effective_argv = list(sys.argv[1:] if argv is None else argv)
    if _should_use_apify_runtime(effective_argv):
        asyncio.run(run_apify_actor())
        return 0
    return run_cli(effective_argv)


if __name__ == "__main__":
    raise SystemExit(main())
