# Prototype: raw events → governed metrics → agent answer

Everything here runs locally on DuckDB. It answers the three example questions (WAU, signup → key action → paid funnel, feature adoption) end to end, and checks every answer against an independent ground truth. Design context: [overview](../DESIGN_SHORT.md), or the [full design](../DESIGN.md) §5, §6 and §9. References like "DESIGN §5.5" are to the full design.

## Run it

**You need** Python 3.11, 3.12 or 3.13, and internet access for pip. No cloud account, API key or database. It works on Windows, macOS and Linux, though only Windows has been tested.

### With Claude Code

Open Claude Code in the repo root and paste:

> Set up and run the prototype, then tell me whether the result matches the README.

[CLAUDE.md](../CLAUDE.md) tells it what to run and what to expect. Afterwards, restart Claude Code, approve the `hops-metrics` server when asked, and try:

- "What was WAU in each of the last four full weeks?"
- "Where do we lose people between signup and paying?"
- "How did skills adoption change after the second rollout wave?"
- "What is our net revenue retention?" It should refuse, and offer to request the metric.

### By hand

From the repo root (`python3` on macOS and Linux):

```powershell
python prototype/run.py
```

The first run takes 3 to 5 minutes, mostly pip. It is safe to repeat. It creates `.venv`, then:

| Step | What you should see |
|---|---|
| Generate raw data | Row counts per table. Same data every time (seed 42) |
| `dbt build` | `PASS=95 WARN=1 ERROR=0`. The warning is intended: 2 Stripe customers without a workspace |
| Ask the three questions | The answers, then one refused metric and one rejected SQL filter |
| Draw the charts | [charts/metrics.html](charts/metrics.html), with the same numbers the agent gives |

### Expected answers

| Question | Answer |
|---|---|
| WAU, week of 30 Nov (latest full week) | 1,535 |
| Signups of 12 Oct – 2 Nov (complete cohorts) | 462 signups → 233 reach the key action → 52 paid |
| Skills adoption, weeks of 2 Nov → 9 Nov → 16 Nov | 68% → 53% → 63% (second rollout wave on 11 Nov) |

### Optional checks

Alerts: break a copy of the data in three ways, and see who gets told (about 30 seconds).

```powershell
.venv\Scripts\python prototype\monitoring\drill.py
```

Incremental loads: replay the last days one at a time, and compare with a full rebuild (about a minute).

```powershell
.venv\Scripts\python prototype\data\replay_incremental.py
```

On macOS and Linux, use `.venv/bin/python` and forward slashes.

### If something goes wrong

| Symptom | Fix |
|---|---|
| `hops-metrics` doesn't connect | Run `run.py` first: the server needs the built database. It also sets the right Python path in `.mcp.json` for macOS and Linux. Then restart Claude Code |
| DuckDB says the file is locked | Another process has `prototype/hops.duckdb` open. Close it, or restart Claude Code |
| Start again from zero | Delete `.venv` and `prototype/hops.duckdb`, then run `run.py` |

### Filter and group the charts

`metrics.html` is a fixed snapshot. To filter by date, plan, company size, signup source or workspace, to group by one of them, and to switch between day, week, month and year, run the chart server from the repo root and open http://127.0.0.1:8765:

```powershell
.venv\Scripts\python prototype\charts\build_charts.py --serve
```

Every change is a new query on the semantic layer. A card whose metric has no such attribute says so instead of showing unfiltered numbers. Only weekly active users is a governed metric: at other date groups the card shows the same active-user count and is labelled accordingly.

## What's where

| Path | What it is |
|---|---|
| `run.py` | Sets up and runs everything |
| `raw/RAW_TABLES.md`, `raw/ddl.sql` | Raw table design: what RudderStack, CDC, Stripe and the CRM land, and the synthetic-data plan |
| `data/generate.py` | Simulates 60 days of product use. Emits raw rows with delivery quirks, and records ground truth from its own state |
| `dbt/seeds/` | `event_catalogue.csv` (is each event an active action, a key action, and which feature it counts as) and `feature_catalogue.csv` (features and their gating flags). Owned by Product |
| `dbt/models/bronze/` | Views, one per source table (same-shaped tables share one): rename, type, reduce CDC change logs to current state. No joins across sources, no business rules |
| `dbt/models/silver/` | `identity_map`, `flag_access_history`, `workspace_plan_history`, and `product_events`: incremental, deduplicates on message id, and joins the event catalogue once |
| `dbt/models/gold/` | `dim_workspaces`, `fct_user_activity_daily`, `fct_signup_funnel`, `fct_feature_adoption_weekly` with enforced contracts, and the MetricFlow metrics (`_semantic_models.yml`) |
| `dbt/models/monitoring/` | Source freshness, event volume, metric guardrails |
| `dbt/models/_groups.yml` | Owners, and who gets alerted |
| `dbt/tests/` | `reconciliation/` (against ground truth and the production DB), `logic/` (rules that must always hold), `monitoring/` (alerts) |
| `monitoring/` | `send_alerts.py` addresses each failed check to its owner; `drill.py` proves the alerts fire |
| `mcp/metrics_server.py` | MCP server: `list_metrics`, `get_dimensions`, `query_metrics`, `request_new_metric`. Read-only, and accepts no SQL |
| `charts/` | Builds `metrics.html` from the same metrics the agent uses; `--serve` adds filters and grouping |

## How the numbers are checked

| Check | How | Result |
|---|---|---|
| WAU | Distinct active users per ISO week vs `ground_truth.wau_weekly` | Exact, all 9 weeks |
| Funnel | Cohort size, key action within 7d, paid within 30d per signup week vs `ground_truth.funnel_cohorts`; maturity flags agree | Exact, all 9 cohorts |
| Feature adoption | Eligible and adopting workspaces per feature per week vs `ground_truth.feature_adoption_weekly` | Up to 3 workspaces under in some weeks, never over. Cause: usage events with no `workspace_id` that CDC can't backfill |
| Edge cases | dbt unit tests: user in two workspaces, shared device, paid before the key action, overlapping plans | Pass |
| Events vs production DB | Objects created according to events vs the DB, per type, within 1% | Pass |
| Pipeline integrity | Unique message ids; every event in Raw reaches `product_events`; no unclassified events; `workspace_id` on at least 99.5% of active events | Pass |
| Incremental loads | `replay_incremental.py`. With `6 0` it turns the lookback off and should fail | Identical rows, no duplicates |
| Joins to billing | Stripe customers without `metadata_workspace_id` | Warns on 2 (intended) |

The ground truth comes from the simulation's own state (who did what, which workspace paid when, which flags were on). It never reads the raw tables, so it catches mistakes in deduplication, windows and joins. It can't tell whether a definition is the right one, because the same rule is written on both sides. Production has no ground truth: there, the checks in DESIGN §5.5 and the parallel run with Amplitude (§8) play that role.

## Prototype shortcuts (not the production design)

- DuckDB instead of BigQuery, and the SQL is written for DuckDB. `product_events` is incremental (`delete+insert` by event date); the other Silver and Gold models are small full-refresh tables.
- BigQuery access control and the restricted PII model are not built. The MCP server's read-only connection stands in for a per-agent service account.
- `request_new_metric` appends to `mcp/metric_requests.jsonl`, with no review flow behind it. Alerts are printed, not posted to Slack.
- The MCP server runs MetricFlow in-process over stdio. Production deploys it as a shared service with per-agent credentials.
- "Now" is pinned to 11 Dec 2026 for freshness checks (`monitoring_now` in `dbt_project.yml`), because the data ends there.
