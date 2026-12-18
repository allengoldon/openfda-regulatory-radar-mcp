# OpenFDA Medical Device Recall, 510(k) & Drug Enforcement Radar MCP

Monitor live US FDA medical device recalls, 510(k) premarket clearance decisions, and pharmaceutical recall enforcement reports via the official **openFDA JSON APIs** (`api.fda.gov/device/recall.json`, `api.fda.gov/device/510k.json`, and `api.fda.gov/drug/enforcement.json`) from a single Apify Actor, `uvx`-installable CLI, or **Model Context Protocol (MCP)** stdio server.

> **Run 24×7 Hosted or Upgrade Your Workflow:**
> - **Run Hosted on Apify Store / Cloud MCP:** [Apify Store (`devpulse_labs/openfda-regulatory-radar-mcp`)](https://apify.com/devpulse_labs/openfda-regulatory-radar-mcp) · [One-Click Hosted MCP (`mcp.apify.com`)](https://mcp.apify.com/?actors=devpulse_labs/openfda-regulatory-radar-mcp) · [GitHub Source](https://github.com/allengoldon/openfda-regulatory-radar-mcp)
> - **Ship Production QA/RA & Regulatory Compliance MCP Servers Faster?** → [**MCP Production Starter Kit ($29 Solo / $49 Team)**](https://havsoul.gumroad.com/l/mcp-production-starter-kit) · [**Live White-Label RegTech Brief Preview (`Cmd/Ctrl+P` → PDF)**](https://allengoldon.github.io/previews/us-regulatory-sec-federal-register-dossier.html)
> - **Get All 10+ Engineering, GEO, DevSecOps & MCP Kits (Save 60%+):** → [**DevPulse All-Access Bundle ($99 Solo / $149 Team)**](https://havsoul.gumroad.com/l/devpulse-all-access-bundle)
> - **Enforce Automated GitHub CI/CD PR Blocking Gates:** → [**DevPulse AI-Ready PR Gate (GitHub Marketplace)**](https://github.com/marketplace/actions/devpulse-ai-ready-pr-gate)

Built for medical device Quality Assurance / Regulatory Affairs (QA/RA) teams, pharmaceutical compliance leads, MedTech competitive intelligence analysts, and AI regulatory agents that require structured Class I/II/III recall triage, 510(k) K-number cross-linking, `0–100` regulatory urgency scoring, and Zero-PII `FDA_REGULATORY_BRIEF.md` executive reports without web scraping or mandatory API keys.

---

## Live Sample Output (Real Engine JSON + `FDA_REGULATORY_BRIEF.md`)

Running `openfda-regulatory-radar-mcp` triages Class I/II/III device & drug recalls, links predicate 510(k) K-numbers, and computes `0–100` regulatory urgency scores:

```json
{
  "record_id": "Z-0412-2026",
  "source": "device_recall",
  "record_type": "device_recall",
  "firm_name": "Baxter Healthcare Corporation",
  "title": "Large Volume Infusion Pump Firmware Safety Recall",
  "recall_class": "Class I",
  "regulatory_status": "Ongoing",
  "notice_date": "2026-12-03",
  "product_code": "FRN",
  "k_numbers": ["K231405"],
  "recall_cross_risk_flag": true,
  "regulatory_urgency_score": 96.0,
  "urgency_tier": "critical",
  "official_url": "https://api.fda.gov/device/recall.json?search=res_event_number:94112"
}
```

Sample `FDA_REGULATORY_BRIEF.md` Triage Summary:

| Record ID | Type | Urgency Tier | Score | Recall Class | Firm | Product Code | K-Numbers | Notice Date |
| --- | --- | --- | ---: | --- | --- | --- | --- | --- |
| `Z-0412-2026` | `device_recall` | `critical` | 96.0 | Class I | Baxter Healthcare Corporation | `FRN` | `K231405` | 2026-12-03 |

---

## Key Capabilities

- **100% Official US FDA OpenFDA JSON APIs (Zero Scraping, Optional API Key):**
  - **Device Recalls:** `https://api.fda.gov/device/recall.json` (recalling firm, product description, root cause, action summary, `k_numbers`, `product_code`, `openfda.device_class`).
  - **510(k) Premarket Clearances:** `https://api.fda.gov/device/510k.json` (`k_number`, applicant, device name, `decision_date`, clearance type, advisory committee, product code, expedited review flag).
  - **Drug Enforcement Reports:** `https://api.fda.gov/drug/enforcement.json` (`Class I`, `Class II`, `Class III` classifications, recalling firm, NDCs, application numbers, reason for recall, distribution pattern).
- **Automatic 510(k) K-Number Cross-Linking & Overlap Alerts:** Cross-checks K-numbers referenced by medical device recalls against `device/510k.json` and flags 510(k) clearances whose `k_number` or `product_code` overlaps with active recalls.
- **0–100 Regulatory Urgency & Relevance Scoring:** Computes `regulatory_urgency_score` (`0–100`, tiered `critical >= 80`, `high >= 60`, `medium >= 40`, `low < 40`), `relevance_match_score` (`0–100`), and combined `priority_score`.
- **Executive Markdown Brief (`FDA_REGULATORY_BRIEF.md`):** Generates a structured brief alongside the Apify Dataset and `OUTPUT` JSON report.
- **Zero-PII Compliance by Design:** Explicitly drops `additional_info_contact`, `contact`, street addresses (`address_1`, `address_2`), and postal/ZIP codes; scrubs emails, phone numbers, and honorific personal names from free-text fields; and redacts any `api_key` query parameters from error logs.
- **SSRF-Hardened Networking:** Enforces allowlisted HTTPS port `443` (`api.fda.gov` only), blocks private/loopback/CGNAT/link-local/IMDS IPs and obfuscated IP literals, validates redirect hops, and enforces bounded response decompression (`10 MiB`).
- **Exact Micro-USD PPE Ledger:** Supports Apify Pay-Per-Event (PPE) billing with `math.isfinite()` protection for Unlimited platform budgets and graceful soft-stopping under finite caps.

---

## Quick Start (`uvx` Zero-Install MCP & CLI)

Run directly as a stdio MCP server with **`uvx`** (no manual cloning required):

```bash
uvx --from git+https://github.com/allengoldon/openfda-regulatory-radar-mcp openfda-regulatory-radar-mcp --mcp
```

Or run locally from source (Python 3.9+ standard library only, zero external runtime dependencies):

```bash
python3 -B -m src.main --mcp
```

### Claude Desktop / Cursor / Windsurf MCP Config (`uvx`)

```json
{
  "mcpServers": {
    "openfda-regulatory-radar": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/allengoldon/openfda-regulatory-radar-mcp",
        "openfda-regulatory-radar-mcp",
        "--mcp"
      ]
    }
  }
}
```

### Exposed MCP Tools & Resources

- **`search_fda_regulatory_signals`**: Queries `device/recall.json`, `device/510k.json`, and `drug/enforcement.json` by recall class (`Class I`/`II`/`III`), firm, product description, K-number, product code, and lookback window.
- **`lookup_510k_clearance`**: Inspects Zero-PII 510(k) clearance details for a specific `k_number` and checks for linked device recalls.
- **`get_fda_regulatory_brief`**: Generates `FDA_REGULATORY_BRIEF.md` executive Markdown brief.
- **`list_openfda_sources`**: Returns official OpenFDA endpoints, compliance policies, and DevPulse Labs ecosystem links.
- **Resources:** `openfda-radar://sources` and `openfda-radar://pricing`.

---

## Standalone CLI Usage

```bash
# Search recent Class I & II recalls + 510(k) clearances for infusion pumps (JSON)
python3 -B -m src.main --query "infusion pump" --recall-classes "Class I,Class II" --lookback-days 90 --max-output-items 15

# Filter by manufacturer and generate FDA_REGULATORY_BRIEF.md
python3 -B -m src.main \
  --firm "Medtronic" \
  --sources "device_recall,device_510k" \
  --lookback-days 180 \
  --format markdown \
  --output-json ./out/fda_signals.json \
  --output-md ./out/FDA_REGULATORY_BRIEF.md
```

---

## Pay-Per-Event (PPE) Pricing

| Event Name | Description | Unit Price (USD) |
| --- | --- | ---: |
| `apify-actor-start` | Charged once when an OpenFDA Regulatory Radar run initializes | `$0.005` |
| `openfda-api-query` | Charged per official `api.fda.gov` endpoint page queried | `$0.010` |
| `regulatory-510k-crosslink` | Charged per recalled device K-number cross-linked against `device/510k.json` | `$0.005` |
| `regulatory-signal-emitted` | Charged per deduplicated, scored, Zero-PII signal emitted | `$0.003` |

Example run (3 endpoint queries + 2 510(k) cross-links + 20 signals emitted): `$0.005 + 3 × $0.010 + 2 × $0.005 + 20 × $0.003 = $0.105`.

---

## Input Parameters

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `query` | string | `""` | Free-text query across product descriptions, device names, recall reasons, and firms. |
| `keywords` | stringList | `[]` | Additional OR-matched product/regulatory keywords. |
| `firm` / `firms` | string / stringList | `""` / `[]` | Filter by recalling firm or 510(k) applicant name. |
| `productDescription` | string | `""` | Targeted product description or 510(k) device name filter. |
| `productCodes` | stringList | `[]` | Optional 3-letter FDA product codes (e.g., `BTM`, `FRN`). |
| `kNumbers` | stringList | `[]` | Optional 510(k) K-numbers (e.g., `K243861`). |
| `sources` | stringList | `["device_recall", "device_510k", "drug_enforcement"]` | OpenFDA endpoints to query. |
| `recallClasses` | stringList | `[]` | Filter recalls by `Class I`, `Class II`, `Class III`. |
| `recallStatuses` | stringList | `[]` | Filter recalls by status (`Ongoing`, `Open`, `Terminated`, `Completed`). |
| `lookbackDays` | integer | `90` | Recent notification window in days (`0` disables date filter). |
| `crosslink510k` | boolean | `true` | Cross-check recalled device K-numbers against `device/510k.json`. |
| `max510kCrosslinks` | integer | `5` | Max K-number cross-link lookups (`0–20`). |
| `maxPagesPerSource` | integer | `2` | Max paginated API pages per endpoint (`1–5`). |
| `pageSize` | integer | `25` | Records per API page (`5–100`). |
| `maxOutputItems` | integer | `30` | Maximum ranked signals emitted (`1–200`). |
| `openfdaApiKey` | secret string | _(unset)_ | Optional OpenFDA API key (`isSecret: true`, no default). |
| `maxBudgetCents` | integer | `0` | Optional soft budget cap in USD cents (`0` inherits platform limits). |

---

## Testing

```bash
python3 -B -m unittest discover -s tests -p "test_*.py" -v
```

---

## Upgrade to Production Automation, White-Label Packs & 24×7 Hosted MCP

- **Vertical Toolkit:** [**MCP Production Starter Kit ($29 Solo / $49 Team)**](https://havsoul.gumroad.com/l/mcp-production-starter-kit) — 5 Python stdlib & TypeScript MCP server templates (`stdio` + Streamable HTTP) with SSRF allowlisting, Zero-PII scrubbing, and PPE budget circuit breakers.
- **Full 10-in-1 Engineering, FinOps, GEO & DevSecOps Suite (Save 60%+):** Unlock the [**DevPulse All-Access Bundle ($99 Solo / $149 Team)**](https://havsoul.gumroad.com/l/devpulse-all-access-bundle).
- **Automated GitHub CI/CD PR Blocking Gate:** Enforce OpenAPI diffs, security headers, `llms.txt`, and SSRF checks on every PR with [**DevPulse AI-Ready PR Gate (GitHub Marketplace)**](https://github.com/marketplace/actions/devpulse-ai-ready-pr-gate).
- **24×7 Hosted Cloud MCP & Apify Store:** Run zero-config scheduled jobs on [Apify Store (`devpulse_labs/openfda-regulatory-radar-mcp`)](https://apify.com/devpulse_labs/openfda-regulatory-radar-mcp) or wire Claude Desktop, Cursor, and Windsurf directly to [`https://mcp.apify.com/?actors=devpulse_labs/openfda-regulatory-radar-mcp`](https://mcp.apify.com/?actors=devpulse_labs/openfda-regulatory-radar-mcp) · [GitHub Source](https://github.com/allengoldon/openfda-regulatory-radar-mcp).
