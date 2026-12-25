# OpenFDA Medical Device Recall, 510(k) & Drug Enforcement Radar MCP

**Monitor live US FDA medical device recalls, 510(k) premarket clearances, and Class I/II/III drug enforcement reports via official openFDA JSON APIs with automatic K-number cross-linking and `0–100` regulatory urgency scoring — zero scraping, zero required API keys.**

| ☁️ Try Hosted Cloud MCP (24×7) | ⚡ Run Zero-Install via `uvx` | 📄 White-Label Preview & Starter Kit |
| --- | --- | --- |
| [**Launch on Apify Cloud MCP →**](https://mcp.apify.com/?actors=devpulse_labs/openfda-regulatory-radar-mcp)<br>[Apify Store (`devpulse_labs`)](https://apify.com/devpulse_labs/openfda-regulatory-radar-mcp) | [**Copy `.vscode/mcp.json` & `uvx` →**](#quick-start-zero-install-uvx--ide-mcp-setup)<br>[GitHub Source](https://github.com/allengoldon/openfda-regulatory-radar-mcp) | [**Preview White-Label RegTech PDF (`Cmd/Ctrl+P`) →**](https://allengoldon.github.io/previews/us-regulatory-sec-federal-register-dossier.html)<br>[**Buy MCP Starter Kit ($29/$49)**](https://havsoul.gumroad.com/l/mcp-production-starter-kit) · [**All-Access ($99/$149)**](https://havsoul.gumroad.com/l/devpulse-all-access-bundle) |

> **Free Browser Sandboxes, Playbook & CI Gate:** [**Free MCP Client Sandbox Tester**](https://allengoldon.github.io/mcp-client-sandbox-tester/) · [**Free MCP Config Studio**](https://allengoldon.github.io/mcp-config-studio/) · [**MCP Server SSRF & DNS-Pinning Production Guide**](https://allengoldon.github.io/guides/mcp-server-ssrf-dns-pinning-production-guide.html) · [**DevPulse AI-Ready PR Gate (GitHub Marketplace)**](https://github.com/marketplace/actions/devpulse-ai-ready-pr-gate)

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

## Quick Start: Zero-Install `uvx` & IDE MCP Setup

No third-party dependencies required for local CLI or MCP mode (Python 3.9+ standard library only).

### 1. Run Immediately via `uvx` (Zero Clone)

```bash
# Triage recent Class I & II infusion pump recalls + 510(k) clearances via uvx
uvx --from git+https://github.com/allengoldon/openfda-regulatory-radar-mcp \
  openfda-regulatory-radar-mcp \
  --query "infusion pump" \
  --recall-classes "Class I,Class II" \
  --format markdown

# Local CLI run filtering by manufacturer and exporting FDA_REGULATORY_BRIEF.md
python3 -B -m src.main \
  --firm "Medtronic" \
  --sources "device_recall,device_510k" \
  --lookback-days 180 \
  --format markdown \
  --output-json ./out/fda_signals.json \
  --output-md ./out/FDA_REGULATORY_BRIEF.md
```

### 2. VS Code (`.vscode/mcp.json`)

```json
{
  "servers": {
    "openfda-regulatory-radar": {
      "type": "stdio",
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

### 3. Claude Desktop / Cursor / Windsurf (`mcp.json`)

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

### 4. Hosted Cloud MCP (24×7 Zero-Maintenance)

- **One-Click Cloud MCP:** [`https://mcp.apify.com/?actors=devpulse_labs/openfda-regulatory-radar-mcp`](https://mcp.apify.com/?actors=devpulse_labs/openfda-regulatory-radar-mcp)
- **Apify Store Actor:** [`https://apify.com/devpulse_labs/openfda-regulatory-radar-mcp`](https://apify.com/devpulse_labs/openfda-regulatory-radar-mcp)

---

## Free CLI/MCP vs. Commercial Production Kits ($29–$49 / $99–$149 Bundle)

| Capability | Free Open-Source CLI & MCP (MIT) | [MCP Production Starter Kit ($29 Starter / $49 Pro)](https://havsoul.gumroad.com/l/mcp-production-starter-kit) | [DevPulse All-Access Bundle ($99 Solo / $149 Team)](https://havsoul.gumroad.com/l/devpulse-all-access-bundle) |
| --- | :---: | :---: | :---: |
| Live OpenFDA device recalls, 510(k) cross-links & drug enforcement JSON + MD | ✅ | ✅ | ✅ |
| `uvx` Stdio MCP Server + Apify Cloud MCP integration | ✅ | ✅ | ✅ |
| **5 Hardened Python & TypeScript MCP Server Templates (DNS-Pinned SSRF + PPE Guards)** | — | ✅ | ✅ |
| **White-label Print/PDF Compliance Dossiers & US Regulatory Intelligence Kit** ([Live Preview](https://allengoldon.github.io/previews/us-regulatory-sec-federal-register-dossier.html)) | — | — | ✅ |
| **All 10+ RegTech, DevSecOps, AI FinOps, GEO/SEO & MCP Starter Kits (Save 60%+)** | — | — | ✅ |
| **Pricing Model** | Free (MIT) / Pay-Per-Event on Apify | **One-time purchase (Commercial source license)** | **One-time purchase (All future v1.x updates)** |

---

## Key Capabilities

- **100% Official US FDA OpenFDA JSON APIs (Zero Scraping, Optional API Key):**
  - **Device Recalls:** `https://api.fda.gov/device/recall.json` (firm, product description, root cause, `k_numbers`, `product_code`, `openfda.device_class`).
  - **510(k) Premarket Clearances:** `https://api.fda.gov/device/510k.json` (`k_number`, applicant, device name, `decision_date`, advisory committee, product code).
  - **Drug Enforcement Reports:** `https://api.fda.gov/drug/enforcement.json` (`Class I`/`II`/`III`, recalling firm, NDCs, reason for recall).
- **Automatic 510(k) K-Number Cross-Linking & `0–100` Urgency Scoring:** Cross-checks recalled K-numbers against `device/510k.json`, flags active recall overlaps, and scores `regulatory_urgency_score` (`critical >= 80`, `high >= 60`, `medium >= 40`).
- **Zero-PII & SSRF-Hardened Networking:** Drops contact names, street addresses, and ZIP codes; redacts `api_key` parameters from errors; enforces allowlisted HTTPS port `443` (`api.fda.gov` only) with `10 MiB` bounded decompression.

---

## Pay-Per-Event (PPE) Pricing & Input Parameters

| Event Name | Description | Unit Price (USD) |
| --- | --- | ---: |
| `apify-actor-start` | Charged once when an OpenFDA Regulatory Radar run initializes | `$0.005` |
| `openfda-api-query` | Charged per official `api.fda.gov` endpoint page queried | `$0.010` |
| `regulatory-510k-crosslink` | Charged per recalled device K-number cross-linked against `device/510k.json` | `$0.005` |
| `regulatory-signal-emitted` | Charged per deduplicated, scored, Zero-PII signal emitted | `$0.003` |

Example run (3 endpoint queries + 2 510(k) cross-links + 20 signals): `$0.005 + 3 × $0.010 + 2 × $0.005 + 20 × $0.003 = $0.105`.

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `query` / `keywords` | string / stringList | `""` / `[]` | Free-text query and OR-matched regulatory keywords. |
| `firm` / `productCodes` / `kNumbers` | string / stringList | `""` / `[]` | Manufacturer, 3-letter FDA product codes, or 510(k) K-numbers. |
| `sources` | stringList | `["device_recall", "device_510k", "drug_enforcement"]` | OpenFDA endpoints to query. |
| `recallClasses` / `lookbackDays` | stringList / integer | `[]` / `90` | `Class I`/`II`/`III` filter and notification window in days. |
| `crosslink510k` / `maxOutputItems` | boolean / integer | `true` / `30` | Toggle 510(k) cross-linking and cap ranked records (`1–200`). |
| `openfdaApiKey` / `maxBudgetCents` | secret / integer | _(unset)_ / `0` | Optional OpenFDA API key (`isSecret: true`) and soft budget cap. |

### Exposed MCP Tools & Resources

- **Tools:** `search_fda_regulatory_signals`, `lookup_510k_clearance`, `get_fda_regulatory_brief`, `list_openfda_sources`
- **Resources:** `openfda-radar://sources`, `openfda-radar://pricing`
- **Output Artifacts:** Apify Dataset (`items`), Key-Value Store `OUTPUT`, Key-Value Store `FDA_REGULATORY_BRIEF.md`.

---

## Testing

```bash
python3 -B -m unittest discover -s tests -p "test_*.py" -v
```

---

## Upgrade to Production Automation, White-Label Packs & 24×7 Hosted MCP

- **Vertical Toolkit:** [**MCP Production Starter Kit ($29 Starter / $49 Pro)**](https://havsoul.gumroad.com/l/mcp-production-starter-kit) — 5 Python stdlib & TypeScript MCP server templates (`stdio` + Streamable HTTP) with DNS-pinned SSRF defense, Zero-PII scrubbing, and PPE budget circuit breakers. Also see [**US Regulatory Intelligence Kit ($49/$99)**](https://havsoul.gumroad.com/l/us-regulatory-sec-federal-register-pack) ([**White-Label PDF Preview**](https://allengoldon.github.io/previews/us-regulatory-sec-federal-register-dossier.html) — `Cmd/Ctrl+P`).
- **Full 10-in-1 Engineering, FinOps, GEO & DevSecOps Suite (Save 60%+):** Unlock [**DevPulse All-Access Bundle ($99 Solo / $149 Team)**](https://havsoul.gumroad.com/l/devpulse-all-access-bundle).
- **Automated GitHub CI/CD PR Blocking Gate:** Install [**DevPulse AI-Ready PR Gate (GitHub Marketplace)**](https://github.com/marketplace/actions/devpulse-ai-ready-pr-gate) ([Source](https://github.com/allengoldon/devpulse-ai-ready-pr-gate)).
- **24×7 Hosted Cloud MCP & Apify Store:** Run zero-config scheduled jobs on [Apify Store (`devpulse_labs/openfda-regulatory-radar-mcp`)](https://apify.com/devpulse_labs/openfda-regulatory-radar-mcp) or wire Claude Desktop, Cursor, and Windsurf directly to [`https://mcp.apify.com/?actors=devpulse_labs/openfda-regulatory-radar-mcp`](https://mcp.apify.com/?actors=devpulse_labs/openfda-regulatory-radar-mcp) · [GitHub Source](https://github.com/allengoldon/openfda-regulatory-radar-mcp).
