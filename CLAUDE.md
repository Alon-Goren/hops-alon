# Working in this repo

A design ([DESIGN_SHORT.md](DESIGN_SHORT.md) for the overview, [DESIGN.md](DESIGN.md) for the detail) and a local prototype ([prototype/README.md](prototype/README.md)) for replacing Amplitude with warehouse-native product analytics.

## Set up and run

1. From the repo root run `python prototype/run.py` (`python3` on macOS / Linux). It needs Python 3.11 to 3.13 and internet access for pip, takes 3 to 5 minutes the first time, and is safe to re-run. Allow a 10-minute timeout, or run it in the background.
2. Success is: `dbt build` ends with `ERROR=0` and `WARN=1`, and the script prints `READY`. The one warning (`unmapped_stripe_customers`, 2 rows) is intended. Any other warning or failure is real: report it.
3. The `hops-metrics` MCP server in `.mcp.json` starts only after that. Tell the user to restart Claude Code and approve it.
4. Optional checks, independent of each other: `prototype/monitoring/drill.py` (alerts) and `prototype/data/replay_incremental.py` (incremental loads). Run both with the `.venv` Python.

## Answering questions about the data

- Answer metric questions only with the `hops-metrics` tools. Don't query `prototype/hops.duckdb` directly to produce a KPI.
- Give the definition, `data_as_of` and every caveat with the number.
- If no metric fits, say so and use `request_new_metric`. Don't approximate with another metric.

## Changing the project

- What counts as active, as a key action or as feature usage is in `prototype/dbt/seeds/*.csv`, not in SQL. After changing a seed, run `dbt build --full-refresh --select event_catalogue+` so history is restated.
- Bronze renames and types only. Joins and dedup go in Silver, marts and metrics in Gold.
- Gold has enforced contracts: a new column also needs a row with `data_type` in `_gold.yml`.
