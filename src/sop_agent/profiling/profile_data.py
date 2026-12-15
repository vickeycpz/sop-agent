"""Profile the raw data and write reports/data_profile_auto.md.

Runs every query in sql/profiling_*.sql, plus a column-by-column data quality check
of the USAID file (blanks, numbers or dates mixed with text).

Run from the project root, with the venv active:
    python -m sop_agent.profiling.profile_data
"""

from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from sop_agent.config import DB_PATH, REPORTS_DIR, SQL_DIR

USAID_TABLE = "raw.usaid_scms_shipments"

# Date formats tried in order. SCMS dates look like "2-Jun-06" or "6/2/06".
# Two-digit-year formats (%y) must come before four-digit ones (%Y): otherwise "6/2/06"
# is read as the year 6 AD. Dates outside 1990-2035 are treated as invalid (NULL).
DATE_FORMATS = [
    "%d-%b-%y", "%d-%b-%Y", "%m/%d/%y", "%m/%d/%Y", "%Y-%m-%d", "%Y-%m-%d %H:%M:%S",
]
DATE_MIN_YEAR, DATE_MAX_YEAR = 1990, 2035


# --------------------------------------------------------------------------- helpers
def parse_sql_file(path: Path) -> list[dict]:
    """Split a .sql file into blocks that start with '-- name:'."""
    blocks, current = [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        meta = re.match(r"--\s*(name|title|note|requires):\s*(.*)", line.strip())
        if meta and meta.group(1) == "name":
            current = {"name": meta.group(2).strip(), "title": "", "note": "", "requires": [],
                       "sql": []}
            blocks.append(current)
        elif meta and current is not None:
            key, value = meta.group(1), meta.group(2).strip()
            current[key] = [c.strip() for c in value.split(",") if c.strip()] \
                if key == "requires" else value
        elif current is not None:
            current["sql"].append(line)
    for b in blocks:
        b["sql"] = "\n".join(b["sql"]).strip().rstrip(";")
    return blocks


def table_exists(con: duckdb.DuckDBPyConnection, full_name: str) -> bool:
    schema, table = full_name.split(".")
    return con.execute(
        "SELECT count(*) FROM information_schema.tables WHERE table_schema = ? AND table_name = ?",
        [schema, table],
    ).fetchone()[0] > 0


def columns_of(con: duckdb.DuckDBPyConnection, full_name: str) -> list[str]:
    schema, table = full_name.split(".")
    rows = con.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = ? AND table_name = ? ORDER BY ordinal_position",
        [schema, table],
    ).fetchall()
    return [r[0] for r in rows]


def to_markdown(df: pd.DataFrame) -> str:
    """Small markdown table writer (avoids an extra dependency)."""
    if df.empty:
        return "_No rows._"

    def fmt(v):
        if v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NaT:
            return ""
        if isinstance(v, pd.Timestamp):
            return v.strftime("%Y-%m-%d") if v == v.normalize() else str(v)
        if isinstance(v, bool):
            return str(v)
        if isinstance(v, (int, np.integer)):
            return f"{int(v):,}"
        if isinstance(v, (float, np.floating)):
            v = float(v)
            if v.is_integer():
                return f"{v:,.0f}"
            if abs(v) < 1:
                return f"{v:.3f}"  # small prices: 0.032, not 0.0
            return f"{v:,.2f}" if abs(v) < 100 else f"{v:,.1f}"
        return str(v).replace("|", "/").replace("\n", " ")

    head = "| " + " | ".join(df.columns) + " |"
    sep = "| " + " | ".join("---" for _ in df.columns) + " |"
    body = ["| " + " | ".join(fmt(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join([head, sep, *body])


# --------------------------------------------------------------------------- USAID column check
def usaid_column_quality(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """One row per column: blanks, distinct values, share that parses as number or date."""
    rows = []
    for col in columns_of(con, USAID_TABLE):
        q = f'''
            WITH v AS (SELECT nullif(trim("{col}"), '') AS x FROM {USAID_TABLE})
            SELECT
                count(*)                                    AS total,
                count(x)                                    AS non_blank,
                count(DISTINCT x)                           AS distinct_values,
                count(try_cast(replace(x, ',', '') AS DOUBLE)) AS numeric_ok,
                count(parse_d(x))                           AS date_ok
            FROM v'''
        total, non_blank, distinct, numeric_ok, date_ok = con.execute(q).fetchone()
        pct_num = 100.0 * numeric_ok / non_blank if non_blank else 0.0
        pct_date = 100.0 * date_ok / non_blank if non_blank else 0.0

        flag, examples = "", ""
        if 10 <= pct_date < 100:
            flag = "dates mixed with text"
            cond = "parse_d(x) IS NULL"
        elif 10 <= pct_num < 100:
            flag = "numbers mixed with text"
            cond = "try_cast(replace(x, ',', '') AS DOUBLE) IS NULL"
        if flag:
            ex = con.execute(f'''
                WITH v AS (SELECT nullif(trim("{col}"), '') AS x FROM {USAID_TABLE})
                SELECT x, count(*) AS n FROM v WHERE x IS NOT NULL AND {cond}
                GROUP BY x ORDER BY n DESC LIMIT 3''').fetchall()
            examples = "; ".join(f'"{x[:40]}" ({n:,})' for x, n in ex)

        rows.append({
            "column": col,
            "blank_pct": round(100.0 * (total - non_blank) / total, 1) if total else 0.0,
            "distinct": distinct,
            "numeric_pct": round(pct_num, 1),
            "date_pct": round(pct_date, 1),
            "issue": flag,
            "top_text_values": examples,
        })
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- main
def main() -> int:
    if not DB_PATH.exists():
        print(f"No database at {DB_PATH}. Run first: python -m sop_agent.ingest.load_raw")
        return 1
    con = duckdb.connect(str(DB_PATH), read_only=True)
    fmts = ", ".join(f"'{f}'" for f in DATE_FORMATS)
    con.execute(
        f"""CREATE TEMP MACRO parse_d(x) AS (
            CASE WHEN year(try_strptime(trim(x), [{fmts}]))
                      BETWEEN {DATE_MIN_YEAR} AND {DATE_MAX_YEAR}
                 THEN try_strptime(trim(x), [{fmts}]) END)"""
    )

    out = [
        "# Data profile (generated)",
        "",
        (
            f"Generated {datetime.now():%Y-%m-%d %H:%M} from `{DB_PATH.name}` by "
            "`python -m sop_agent.profiling.profile_data`. Do not edit by hand: write your "
            "conclusions in `docs/data_profile.md`."
        ),
        "",
    ]

    sections = [
        ("SupplyGraph (FMCG manufacturer)", "raw.supplygraph_daily",
         SQL_DIR / "profiling_supplygraph.sql"),
        ("USAID SCMS (pharma procurement)", USAID_TABLE, SQL_DIR / "profiling_usaid.sql"),
    ]
    for heading, table, sql_file in sections:
        out += [f"## {heading}", ""]
        print(f"\n== {heading}")
        if not table_exists(con, table):
            msg = f"Table `{table}` not loaded yet - section skipped."
            out += [f"_{msg}_", ""]
            print("  " + msg)
            continue
        available = set(columns_of(con, table))
        for block in parse_sql_file(sql_file):
            missing = [c for c in block["requires"] if c not in available]
            out += [f"### {block['title'] or block['name']}", ""]
            if block["note"]:
                out += [f"_{block['note']}_", ""]
            if missing:
                msg = f"Skipped: column(s) not found: {', '.join(missing)}"
                out += [msg, ""]
                print(f"  {block['name']}: {msg}")
                continue
            try:
                df = con.execute(block["sql"]).df()
                out += [to_markdown(df), ""]
                print(f"  {block['name']}: {len(df)} rows")
            except duckdb.Error as exc:
                out += [f"Query failed: `{exc}`", ""]
                print(f"  {block['name']}: FAILED - {exc}")

        if table == USAID_TABLE:
            out += [
                "### Column-by-column data quality",
                "",
                (
                    "_Columns where many values are numbers or dates but some are text. "
                    "Each one becomes a cleaning rule and a dbt test later._"
                ),
                "",
            ]
            quality = usaid_column_quality(con)
            out += [to_markdown(quality), ""]
            flagged = quality[quality["issue"] != ""]
            print(f"  column quality: {len(quality)} columns checked, {len(flagged)} flagged")

    con.close()
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report = REPORTS_DIR / "data_profile_auto.md"
    report.write_text("\n".join(out), encoding="utf-8")
    print(f"\nReport written: {report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
