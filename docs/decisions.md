# Decision log

One entry per decision: what was decided, why, and what would make us change it.

## D-001 · Warehouse: DuckDB + dbt
- **Decision:** DuckDB file as the warehouse; dbt (dbt-duckdb) for transformations from Phase 2.
- **Why:** free, no server, runs on a laptop and in GitHub Actions, anyone can clone and run it.
  dbt adapters let the same models move to Snowflake or Fabric later.
- **Revisit if:** several users must write at the same time, or data grows beyond a laptop.

## D-002 · Data sources: real data first, synthetic only for gaps
- **Decision:** SupplyGraph (FMCG manufacturer) for the demand → supply → delivery cascade;
  USAID SCMS (pharma procurement) for supplier delivery, lead time and price.
  Synthetic data only for what no public source has (budget, forecast versions, prices,
  contract terms such as MOQ / batch size / price tiers).
- **Why:** real patterns make the agent's findings credible; synthetic parts are documented.
- **Note:** the two sources are different organisations and are never presented as one company.

## D-003 · Raw layer keeps source values unchanged
- **Decision:** `raw` tables keep values exactly as in the files (USAID: every column as text).
  Only reshaping is allowed (SupplyGraph wide files → long table). Cleaning happens in dbt staging.
- **Why:** the raw layer stays auditable; every cleaning rule is visible and tested in dbt.

## D-004 · Timeline
- **Decision:** FY2023 for the S&OP model; simulated "today" = 2023-08-09 (last SupplyGraph day).
  Jan–Jul = actuals, Aug–Dec = forecast → full-year outlook vs. budget.
- **Revisit if:** another dataset with a longer history replaces SupplyGraph.

## D-005 · MCP server opens the database read-only, per call
- **Decision:** each tool opens a read-only connection and closes it before returning.
- **Why:** DuckDB allows one writer at a time; this lets the loader and dbt rebuild the
  warehouse while Claude Desktop is running.

## Open questions
- Planning grain: product × week or product × month for the S&OP views?
- How to map the duplicate product column `POP001L12P.1` (see data_profile.md)?
- Which USAID date and cost fields are reliable enough to use (see data_profile.md)?
