"""Project paths, so every script finds the data no matter where it is started from."""

from pathlib import Path

# src/sop_agent/config.py -> parents[2] is the project root
PROJECT_ROOT = Path(__file__).resolve().parents[2]

DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
SUPPLYGRAPH_DIR = RAW_DIR / "supplygraph"  # git clone of github.com/CIOL-SUST/SupplyGraph
USAID_DIR = RAW_DIR / "usaid_scms"  # the Supply Chain Shipment Pricing CSV goes here

WAREHOUSE_DIR = DATA_DIR / "warehouse"
DB_PATH = WAREHOUSE_DIR / "sop.duckdb"

SQL_DIR = PROJECT_ROOT / "sql"
REPORTS_DIR = PROJECT_ROOT / "reports"
