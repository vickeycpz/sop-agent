"""MCP server for the S&OP agent. Day 1: one tool that tells the AI what data exists.

Every tool opens a READ-ONLY DuckDB connection and closes it before returning, so the
loader or dbt can still write to the database while Claude Desktop is running.

Test locally:      python -m sop_agent.mcp_server.server  (it waits for a client; Ctrl+C to stop)
Claude Desktop:    see README.md, section "Connect to Claude Desktop"
"""

from __future__ import annotations

import duckdb
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from sop_agent.config import DB_PATH

mcp = MCPServer(
    "sop-agent",
    instructions=(
        "Tools over an S&OP data warehouse built from public supply chain data: SupplyGraph "
        "(an FMCG manufacturer, daily 2023-01-01 to 2023-08-09) and USAID SCMS (pharma "
        "procurement shipments). Call get_data_status first to see what is loaded and how "
        "fresh it is. Every number you report must come from a tool result."
    ),
)


def _connect() -> duckdb.DuckDBPyConnection:
    if not DB_PATH.exists():
        raise ToolError(
            "The warehouse does not exist yet. Ask the user to run: "
            "python -m sop_agent.ingest.load_raw"
        )
    try:
        return duckdb.connect(str(DB_PATH), read_only=True)
    except duckdb.IOException as exc:
        raise ToolError(
            f"The warehouse is busy (probably being rebuilt). Try again in a minute. ({exc})"
        ) from exc


@mcp.tool()
def get_data_status() -> dict:
    """Describe the data in the warehouse: every table with its row count, when each source
    was last loaded, and the date range of the SupplyGraph daily data.

    Call this first in a conversation, and whenever the user asks what data is available
    or how up to date it is.
    """
    con = _connect()
    try:
        tables = con.execute(
            """
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_schema NOT IN ('information_schema', 'pg_catalog')
            ORDER BY table_schema, table_name
            """
        ).fetchall()
        table_rows = []
        for schema, name in tables:
            n = con.execute(f'SELECT count(*) FROM "{schema}"."{name}"').fetchone()[0]
            table_rows.append({"table": f"{schema}.{name}", "rows": n})

        loads = []
        if any(t["table"] == "raw._load_log" for t in table_rows):
            loads = [
                {"table": t, "source": s, "rows": r, "loaded_at_utc": str(ts)}
                for t, s, r, ts in con.execute(
                    """
                    SELECT table_name, source, row_count, loaded_at_utc
                    FROM raw._load_log
                    QUALIFY row_number() OVER (PARTITION BY table_name
                                               ORDER BY loaded_at_utc DESC) = 1
                    ORDER BY table_name
                    """
                ).fetchall()
            ]

        coverage = None
        if any(t["table"] == "raw.supplygraph_daily" for t in table_rows):
            first, last, products = con.execute(
                "SELECT min(date), max(date), count(DISTINCT product_key) "
                "FROM raw.supplygraph_daily"
            ).fetchone()
            coverage = {"first_date": str(first), "last_date": str(last), "products": products}
    finally:
        con.close()

    return {
        "warehouse": DB_PATH.name,
        "tables": table_rows,
        "last_loads": loads,
        "supplygraph_coverage": coverage,
        "note": "Raw layer only so far. Cleaned dbt models will be added in a later phase.",
    }


def main() -> None:
    mcp.run()  # stdio: Claude Desktop starts this process and talks over stdin/stdout


if __name__ == "__main__":
    main()
