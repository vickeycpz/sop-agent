"""Load the raw public datasets into DuckDB (schema `raw`).

Rules for the raw layer (the "L" in ELT):
  * keep the source values as they are: no cleaning, no type fixing, no filtering
  * only reshape when the file is not a table (SupplyGraph has one column per product)
  * Known source issue: the daily files have a column 'POP001L12P' and a column 'POP001L12P.1'
    with different numbers, while the product master lists 'POP001L12P' twice. Raw keeps the
    column names exactly as in the files; dbt staging decides how to map them.
  * If a file ever repeats exactly the same column name, the 2nd one gets product_key 'CODE#2'
    so no data is lost (product keeps the code as written).
  * record every load in raw._load_log, so freshness can be checked later
Cleaning and typing happen later in dbt staging models.

Run from the project root, with the venv active:
    python -m sop_agent.ingest.load_raw
"""

from __future__ import annotations

import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd

from sop_agent.config import DB_PATH, SUPPLYGRAPH_DIR, USAID_DIR, WAREHOUSE_DIR

# SupplyGraph file names are inconsistent ("Production .csv", "Delivery To distributor.csv"),
# so files are matched on a normalised name.
SG_METRICS = {
    "salesorder": "sales_order",
    "production": "production",
    "factoryissue": "factory_issue",
    "deliverytodistributor": "delivery",
}


# "group" is a SQL keyword, and "node" means "product" in this dataset
SG_RENAME = {
    "supplygraph_products": {
        "node": "product", "group": "product_group", "sub_group": "product_subgroup"
    },
    "supplygraph_product_plant_storage": {"node": "product"},
}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def snake_case(name: str) -> str:
    """'Freight Cost (USD)' -> 'freight_cost_usd', 'PO / SO #' -> 'po_so'."""
    name = re.sub(r"[^0-9a-zA-Z]+", "_", name.strip().lower())
    return name.strip("_") or "col"


def _log(con: duckdb.DuckDBPyConnection, table: str, source: str, rows: int) -> None:
    con.execute(
        "INSERT INTO raw._load_log VALUES (?, ?, ?, ?)",
        [table, source, rows, datetime.now(timezone.utc).replace(tzinfo=None)],
    )


# --------------------------------------------------------------------------- SupplyGraph
def _find_dataset_root(base: Path) -> Path:
    """Find the 'Homogenoeus' folder (the authors' spelling) inside the cloned repo."""
    hits = [p for p in base.rglob("*") if p.is_dir() and _norm(p.name).startswith("homogen")]
    if not hits:
        raise FileNotFoundError(
            f"SupplyGraph data not found under {base}.\n"
            "  Run: git clone https://github.com/CIOL-SUST/SupplyGraph.git data/raw/supplygraph"
        )
    return hits[0]


def _product_keys(header: list[str]) -> list[str]:
    """Unique key per product column: an exact repeat of a column name gets '#2', '#3'..."""
    seen: dict[str, int] = {}
    keys = []
    for name in header:
        seen[name] = seen.get(name, 0) + 1
        keys.append(name if seen[name] == 1 else f"{name}#{seen[name]}")
    return keys


def _read_temporal(folder: Path, measure: str) -> pd.DataFrame:
    """Read the 4 wide files of one folder (Unit or Weight) into one long table."""
    frames = []
    for csv in sorted(folder.glob("*.csv")):
        metric = SG_METRICS.get(_norm(csv.stem))
        if metric is None:
            print(f"  ! skipped unknown file: {csv.name}")
            continue
        header = pd.read_csv(csv, nrows=0).columns  # pandas renames duplicates ("X.1")...
        raw_header = csv.read_text(encoding="utf-8-sig").splitlines()[0].split(",")
        raw_header = [h.strip() for h in raw_header]  # ...so take the names from the file itself
        if len(raw_header) != len(header):
            raw_header = list(header)
        wide = pd.read_csv(csv)
        wide.columns = ["date", *_product_keys(raw_header[1:])]
        long = wide.melt(id_vars="date", var_name="product_key", value_name=measure)
        long["product"] = long["product_key"].str.split("#").str[0]
        long["metric"] = metric
        long["source_file"] = f"{folder.name}/{csv.name}"
        frames.append(long)
    if len(frames) != 4:
        raise RuntimeError(f"Expected 4 temporal files in {folder}, found {len(frames)}")
    return pd.concat(frames, ignore_index=True)


def load_supplygraph(con: duckdb.DuckDBPyConnection) -> None:
    root = _find_dataset_root(SUPPLYGRAPH_DIR)
    print(f"SupplyGraph: reading {root}")

    temporal = root / "Temporal Data"
    units = _read_temporal(temporal / "Unit", "units")
    tons = _read_temporal(temporal / "Weight", "tons")
    daily = units.merge(
        tons[["date", "product_key", "metric", "tons"]],
        on=["date", "product_key", "metric"],
        how="outer",
    )
    daily["date"] = pd.to_datetime(daily["date"]).dt.date
    daily = daily[["date", "product_key", "product", "metric", "units", "tons", "source_file"]]
    dupes = sorted({k for k in daily["product_key"].unique() if "#" in k})
    if dupes:
        print(f"  ! product codes repeated in the source columns: {', '.join(dupes)}")
    con.register("daily_df", daily)
    con.execute(
        "CREATE OR REPLACE TABLE raw.supplygraph_daily AS "
        "SELECT CAST(date AS DATE) AS date, * EXCLUDE (date) FROM daily_df"
    )
    con.unregister("daily_df")
    _log(con, "raw.supplygraph_daily", str(temporal), len(daily))
    print(f"  raw.supplygraph_daily: {len(daily):,} rows")

    # master data and graph edges: loaded as-is, only column names in snake_case
    nodes = root / "Nodes"
    edges = root / "Edges"
    files = {
        "supplygraph_products": nodes / "Node Types (Product Group and Subgroup).csv",
        "supplygraph_product_plant_storage": nodes / "Nodes Type (Plant & Storage).csv",
        "supplygraph_edges_plant": edges / "Edges (Plant).csv",
        "supplygraph_edges_product_group": edges / "Edges (Product Group).csv",
        "supplygraph_edges_product_subgroup": edges / "Edges (Product Sub-Group).csv",
        "supplygraph_edges_storage": edges / "Edges (Storage Location).csv",
    }
    for table, path in files.items():
        if not path.exists():
            print(f"  ! missing {path.name}, skipped")
            continue
        df = pd.read_csv(path)
        df.columns = [snake_case(c) for c in df.columns]
        df = df.rename(columns=SG_RENAME.get(table, {}))
        con.register("tmp_df", df)
        con.execute(f"CREATE OR REPLACE TABLE raw.{table} AS SELECT * FROM tmp_df")
        con.unregister("tmp_df")
        _log(con, f"raw.{table}", str(path), len(df))
        print(f"  raw.{table}: {len(df):,} rows")


# --------------------------------------------------------------------------- USAID SCMS
def load_usaid(con: duckdb.DuckDBPyConnection) -> None:
    csvs = sorted(USAID_DIR.glob("*.csv")) if USAID_DIR.exists() else []
    if not csvs:
        print(
            f"USAID SCMS: no CSV found in {USAID_DIR} - skipped.\n"
            "  Download 'Supply Chain Shipment Pricing Data' (Kaggle or data.usaid.gov)\n"
            "  and save the CSV in that folder, then run this script again."
        )
        return
    path = csvs[0]
    print(f"USAID SCMS: reading {path.name}")
    try:
        # all_varchar: keep every value as text, exactly as in the file
        df = con.execute(
            "SELECT * FROM read_csv(?, header = true, all_varchar = true)", [str(path)]
        ).df()
    except duckdb.Error:
        # some public CSVs are not UTF-8; fall back to latin-1
        df = pd.read_csv(path, dtype=str, encoding="latin-1", keep_default_na=False)
    original = list(df.columns)
    df.columns = [snake_case(c) for c in df.columns]
    con.register("usaid_df", df)
    con.execute("CREATE OR REPLACE TABLE raw.usaid_scms_shipments AS SELECT * FROM usaid_df")
    con.unregister("usaid_df")
    _log(con, "raw.usaid_scms_shipments", str(path), len(df))
    print(f"  raw.usaid_scms_shipments: {len(df):,} rows, {len(df.columns)} columns")

    mapping = pd.DataFrame({"source_column": original, "raw_column": list(df.columns)})
    con.register("map_df", mapping)
    con.execute("CREATE OR REPLACE TABLE raw.usaid_scms_column_map AS SELECT * FROM map_df")
    con.unregister("map_df")


# --------------------------------------------------------------------------- main
def main() -> int:
    WAREHOUSE_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Warehouse: {DB_PATH}")
    try:
        con = duckdb.connect(str(DB_PATH))
    except duckdb.IOException as exc:
        print(f"\nCould not open the database: {exc}\n"
              "If Claude Desktop is running the MCP server, quit Claude and try again.")
        return 1
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS raw")
        con.execute(
            "CREATE TABLE IF NOT EXISTS raw._load_log "
            "(table_name VARCHAR, source VARCHAR, row_count BIGINT, loaded_at_utc TIMESTAMP)"
        )
        load_supplygraph(con)
        load_usaid(con)
    finally:
        con.close()
    print("\nDone. Next: python -m sop_agent.profiling.profile_data")
    return 0


if __name__ == "__main__":
    sys.exit(main())
