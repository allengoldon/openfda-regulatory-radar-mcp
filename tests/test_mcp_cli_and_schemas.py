import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from src.engine import RadarEngine
from src.main import main as cli_main, run_cli
from src.mcp_server import OpenFdaRadarMcpServer

PACKAGE_ROOT = Path(__file__).resolve().parent.parent


class _McpStubFetcher:
    def get_json(self, url: str):
        if "device/510k.json" in url:
            return {
                "meta": {"results": {"total": 1}},
                "results": [
                    {
                        "k_number": "K243861",
                        "applicant": "Compact Medical Inc.",
                        "contact": "Should Be Dropped",
                        "device_name": "ButterflyBVM Resuscitator",
                        "decision_date": "2025-05-01",
                        "decision_description": "Substantially Equivalent",
                        "clearance_type": "Traditional",
                        "product_code": "BTM",
                        "openfda": {"device_class": "2"},
                    }
                ],
            }
        if "device/recall.json" in url:
            return {
                "meta": {"results": {"total": 1}},
                "results": [
                    {
                        "cfres_id": "223559",
                        "product_res_number": "Z-0528-2027",
                        "event_date_posted": "2026-12-02",
                        "recall_status": "Open, Classified",
                        "product_code": "BTM",
                        "k_numbers": ["K243861"],
                        "product_description": "ButterflyBVM Resuscitator",
                        "recalling_firm": "Compact Medical Inc.",
                        "additional_info_contact": "Drop Me",
                        "reason_for_recall": "Removal - Stop use due to hypoxia risk",
                        "action": "Removal - Stop use and remove from service",
                        "openfda": {"device_class": "2"},
                    }
                ],
            }
        return {"meta": {"results": {"total": 0}}, "results": []}


class McpCliAndSchemaTests(unittest.TestCase):
    def _server(self) -> OpenFdaRadarMcpServer:
        engine = RadarEngine(
            fetcher=_McpStubFetcher(),
            now_fn=lambda: datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc),
        )
        return OpenFdaRadarMcpServer(engine=engine)

    def test_mcp_protocol_and_tools(self) -> None:
        srv = self._server()
        init_resp = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "openfda-regulatory-radar-mcp")

        self.assertIsNone(srv.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}))

        tools_resp = srv.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
        self.assertEqual(
            tool_names,
            {
                "search_fda_regulatory_signals",
                "lookup_510k_clearance",
                "get_fda_regulatory_brief",
                "list_openfda_sources",
            },
        )

        call_search = srv.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "search_fda_regulatory_signals", "arguments": {"query": "ButterflyBVM"}},
            }
        )
        self.assertFalse(call_search["result"]["isError"])
        self.assertGreaterEqual(call_search["result"]["structuredContent"]["total_returned"], 1)

        call_510k = srv.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "lookup_510k_clearance", "arguments": {"k_number": "K243861"}},
            }
        )
        self.assertFalse(call_510k["result"]["isError"])
        self.assertTrue(call_510k["result"]["structuredContent"]["found"])
        self.assertEqual(len(call_510k["result"]["structuredContent"]["linked_device_recalls"]), 1)

        call_brief = srv.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "get_fda_regulatory_brief", "arguments": {"query": "ButterflyBVM"}},
            }
        )
        self.assertIn("FDA_REGULATORY_BRIEF.md", call_brief["result"]["content"][0]["text"])

        res_list = srv.handle_request({"jsonrpc": "2.0", "id": 6, "method": "resources/list"})
        uris = {r["uri"] for r in res_list["result"]["resources"]}
        self.assertEqual(uris, {"openfda-radar://sources", "openfda-radar://pricing"})

        res_read = srv.handle_request(
            {"jsonrpc": "2.0", "id": 7, "method": "resources/read", "params": {"uri": "openfda-radar://pricing"}}
        )
        pricing = json.loads(res_read["result"]["contents"][0]["text"])
        self.assertEqual(pricing["pricingModel"], "PAY_PER_EVENT")

    def test_stdio_loop_handles_invalid_json(self) -> None:
        srv = self._server()
        stdin = io.StringIO("not-json\n" + json.dumps({"jsonrpc": "2.0", "id": 9, "method": "ping"}) + "\n")
        stdout = io.StringIO()
        srv.serve_stdio(stdin=stdin, stdout=stdout)
        lines = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
        self.assertEqual(lines[0]["error"]["code"], -32700)
        self.assertEqual(lines[1]["id"], 9)
        self.assertEqual(lines[1]["result"], {})

    def test_schemas_glama_and_pyproject_compliance(self) -> None:
        glama = json.loads((PACKAGE_ROOT / "glama.json").read_text(encoding="utf-8"))
        self.assertEqual(glama["maintainers"], ["allengoldon"])

        pyproject = (PACKAGE_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('name = "openfda-regulatory-radar-mcp"', pyproject)
        self.assertIn('openfda-regulatory-radar-mcp = "src.main:main"', pyproject)

        input_schema = json.loads((PACKAGE_ROOT / ".actor" / "input_schema.json").read_text(encoding="utf-8"))
        for prop_name, prop_def in input_schema["properties"].items():
            if prop_def.get("isSecret"):
                self.assertNotIn("default", prop_def, f"Secret field {prop_name} must not define default")
                self.assertNotIn("prefill", prop_def, f"Secret field {prop_name} must not define prefill")

        ppe_plan = json.loads((PACKAGE_ROOT / ".actor" / "pay_per_event_plan.json").read_text(encoding="utf-8"))
        event_names = {e["eventName"] for e in ppe_plan["events"]}
        self.assertEqual(
            event_names,
            {
                "apify-actor-start",
                "openfda-api-query",
                "regulatory-510k-crosslink",
                "regulatory-signal-emitted",
            },
        )

    def test_cli_help_exits_cleanly(self) -> None:
        with self.assertRaises(SystemExit) as ctx:
            cli_main(["--help"])
        self.assertEqual(ctx.exception.code, 0)

    def test_cli_output_files_write(self) -> None:
        engine = RadarEngine(
            fetcher=_McpStubFetcher(),
            now_fn=lambda: datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc),
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            out_json = Path(tmpdir) / "report.json"
            out_md = Path(tmpdir) / "brief.md"
            rc = run_cli(
                [
                    "--query",
                    "ButterflyBVM",
                    "--sources",
                    "device_recall,device_510k",
                    "--lookback-days",
                    "90",
                    "--format",
                    "markdown",
                    "--output-json",
                    str(out_json),
                    "--output-md",
                    str(out_md),
                ],
                engine=engine,
            )
            self.assertEqual(rc, 0)
            self.assertTrue(out_json.is_file())
            self.assertTrue(out_md.is_file())
            parsed = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertGreaterEqual(parsed["total_returned"], 1)
            self.assertIn("FDA_REGULATORY_BRIEF.md", out_md.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
