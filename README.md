# S&OP AI Agent

An AI agent for Sales & Operations Planning: MCP tools over a DuckDB + dbt warehouse built from
public supply chain data. It answers supply, demand and outlook questions with traceable numbers,
and automates exception alerts and outlook commentary.

> Status: Phase 0–1 (setup, raw data loading and profiling).

## Data sources

| Source | What it is | License |
|---|---|---|
| [SupplyGraph](https://github.com/CIOL-SUST/SupplyGraph) (Wasi et al., 2024) | Daily sales orders, production, factory issue and delivery for an FMCG manufacturer, Jan–Aug 2023 | LGPL-2.1 |
| USAID Supply Chain Shipment Pricing Data (SCMS) | Pharma (ARV and HIV lab) procurement shipments, 2006–2015: vendors, scheduled vs. delivered dates, prices, freight | CC BY-ND 4.0 |

Raw data is **not** stored in this repository. Each user downloads it (see setup).

## Setup (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# 1. SupplyGraph
git clone https://github.com/CIOL-SUST/SupplyGraph.git data\raw\supplygraph

# 2. USAID SCMS: download the CSV (Kaggle: "Supply Chain Shipment Pricing Data",
#    or data.usaid.gov) and save it in data\raw\usaid_scms\

# 3. Load and profile
python -m sop_agent.ingest.load_raw
python -m sop_agent.profiling.profile_data   # writes reports\data_profile_auto.md
```

On macOS / Linux, activate with `source .venv/bin/activate` and use `/` in paths.

## Connect to Claude Desktop

Add this entry inside `"mcpServers"` in `claude_desktop_config.json`
(Claude: Settings → Developer → Edit config), with your own paths:

```json
"sop-agent": {
  "command": "C:\\path\\to\\sop-agent\\.venv\\Scripts\\python.exe",
  "args": ["-m", "sop_agent.mcp_server.server"]
}
```

Restart Claude Desktop completely, then ask: *"What data do you have, and how fresh is it?"*

## Project layout

```
src/sop_agent/
  config.py              paths
  ingest/load_raw.py     raw files -> DuckDB schema `raw` (no cleaning)
  profiling/             runs sql/profiling_*.sql -> reports/data_profile_auto.md
  mcp_server/server.py   MCP tools (read-only access to the warehouse)
sql/                     profiling queries (also handy to explore by hand)
docs/                    decisions.md, data_profile.md
data/                    raw files and the DuckDB warehouse (git-ignored)
```
