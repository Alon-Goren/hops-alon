"""Governed-metrics MCP server for business agents (DESIGN §2.3, §3).

Agents get ONLY these tools. There is no raw-SQL tool: an agent can answer a question only with a
metric that an analytics engineer defined, tested and reviewed in the dbt project. When no metric
fits, the agent must refuse and call `request_new_metric` ("fail loudly"), which in production opens
a metric request that an analytics engineer reviews as a PR (here it appends to a local JSONL file).

Filters are structured (dimension, operator, value), never SQL text: MetricFlow pastes a filter string into
the query as is, so accepting one would be a raw-SQL tool in disguise. The connection is also read-only.

Every answer carries the metric definitions, their owner, the freshness of the stalest source it reads, and
caveats (partial weeks, immature funnel cohorts, overlapping slices) so the agent can state them with the number.

Run (stdio):   python prototype/mcp/metrics_server.py
Smoke test:    python prototype/mcp/metrics_server.py --demo
"""

from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import re
import sys
from typing import Any

HERE = pathlib.Path(__file__).resolve().parent
DBT_DIR = HERE.parent / "dbt"
REQUESTS_FILE = HERE / "metric_requests.jsonl"

# dbt-duckdb resolves the database path relative to the working directory.
os.chdir(DBT_DIR)
os.environ.setdefault("HOPS_DUCKDB", str(HERE.parent / "hops.duckdb"))
os.environ["HOPS_DBT_TARGET"] = "agent"   # read-only connection (dbt/profiles.yml)

from dbt_metricflow.cli.cli_configuration import CLIConfiguration  # noqa: E402
from metricflow.engine.metricflow_engine import MetricFlowQueryRequest  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402  (mcp>=2; FastMCP in 1.x)

_cfg = CLIConfiguration()
_cfg.setup(dbt_profiles_path=DBT_DIR, dbt_project_path=DBT_DIR, configure_file_logging=False)
engine = _cfg.mf

MAX_ROWS = 500
OPERATORS = {"=", "!=", ">", ">=", "<", "<=", "in"}
SAFE_VALUE = re.compile(r"[\w .,:+&/-]{1,100}")   # no quotes, braces or semicolons: cannot leave the string literal
TIME_DIMENSIONS = {"metric_time__day": "Day of the metric's time",
                   "metric_time__week": "ISO week (Monday start) of the metric's time",
                   "metric_time__month": "Month of the metric's time",
                   "metric_time__year": "Calendar year of the metric's time"}
# Slicing by these attributes also reads the source they come from.
DIMENSION_SOURCES = {"workspace_plan": "stripe", "monthly_price_usd": "stripe", "company_size_band": "crm"}

mcp = MCPServer(
    "hops-metrics",
    instructions=(
        "Answer analytics questions about Hops ONLY with these governed metrics. "
        "1) list_metrics to find a metric; 2) get_dimensions for valid group_by names; 3) query_metrics. "
        "Always state the metric definition, the data_as_of time and every caveat returned with the numbers. "
        "If no metric answers the question, do not approximate with another metric: tell the user it is not "
        "defined yet and call request_new_metric with a proposed definition."
    ),
)


def _metrics_by_name() -> dict[str, Any]:
    return {m.name: m for m in engine.list_metrics(include_dimensions=True)}


def _release_db() -> None:
    """Close the DuckDB file after each call so `dbt build` (the single writer) is never blocked."""
    _cfg.dbt_artifacts.adapter.cleanup_connections()


def _meta(metric: Any) -> dict:
    return (metric.config.meta if metric.config else None) or {}


def _freshness(catalogue: dict, metrics: list[str], dimensions: list[str]) -> tuple[dt.datetime, str, list[str]]:
    """data_as_of of the stalest source behind the answer, its name, and the late sources."""
    sources = {src for m in metrics for src in _meta(catalogue[m]).get("sources", [])}
    sources |= {src for dim in dimensions for suffix, src in DIMENSION_SOURCES.items() if dim.endswith(suffix)}
    rows = _cfg.sql_client.query("select source_name, data_as_of, status, hours_stale from monitoring.mon_source_freshness").rows
    used = [row for row in rows if row[0] in sources]
    stalest = min(used, key=lambda row: row[1])
    return stalest[1], stalest[0], [f"{row[0]} last loaded {row[3]}h ago" for row in used if row[2] != "ok"]


def _where(filters: list[dict], allowed: set[str], entities: tuple[str, ...] = ()) -> list[str]:
    """Build MetricFlow filters from structured input. Raises ValueError on anything outside the allowlists."""
    out = []
    for f in filters:
        dim, op, value = f.get("dimension"), f.get("op", "="), f.get("value")
        if dim not in allowed and dim not in entities:
            raise ValueError(f"Unknown dimension {dim!r}. Use a name from get_dimensions.")
        if op not in OPERATORS:
            raise ValueError(f"Unknown operator {op!r}. Use one of {sorted(OPERATORS)}.")
        if (op == "in") != isinstance(value, list) or value == []:
            raise ValueError("Use a non-empty list with 'in', and a single value with any other operator.")
        literals = []
        for v in value if isinstance(value, list) else [value]:
            if isinstance(v, bool):
                literals.append(str(v).lower())
            elif isinstance(v, (int, float)):
                literals.append(repr(v))
            elif isinstance(v, str) and SAFE_VALUE.fullmatch(v):
                literals.append(f"'{v}'")
            else:
                raise ValueError(f"Value {v!r} is not allowed in a filter.")
        ref = (f"TimeDimension('metric_time', '{dim.rsplit('__', 1)[1]}')" if dim in TIME_DIMENSIONS
               else f"Entity('{dim}')" if dim in entities else f"Dimension('{dim}')")
        rhs = f"({', '.join(literals)})" if op == "in" else literals[0]
        out.append(f"{{{{ {ref} }}}} {op} {rhs}")
    return out


KEY_ACTION_METRICS = {"key_action_workspaces", "signup_to_key_action_rate"}
PAID_METRICS = {"paid_workspaces", "key_action_to_paid_rate", "signup_to_paid_rate"}
# Known only for workspaces that paid: any other funnel metric split by these would show ~100% conversion.
FIRST_PAID_DIMENSIONS = {"funnel_workspace__first_paid_plan", "funnel_workspace__first_paid_monthly_price_usd"}
ADOPTION_METRICS = {"eligible_workspaces", "adopting_workspaces", "feature_adoption_rate"}


def _caveats(metrics: list[str], group_by: list[str], filters: list[dict], as_of: dt.datetime, late: list[str]) -> list[str]:
    out, asked = [], set(metrics)
    if late:
        out.append(f"Stale source: {'; '.join(late)}. Recent numbers that depend on it are incomplete.")
    if any(g.startswith("metric_time") for g in group_by):
        week_start = (as_of - dt.timedelta(days=as_of.weekday())).date()
        out.append(f"The latest period may be incomplete: data runs to {as_of:%Y-%m-%d %H:%M}, "
                   f"so the week starting {week_start} is partial. Do not compare it with full weeks.")
    if "weekly_active_users" in asked and "metric_time__week" not in group_by:
        out.append("weekly_active_users is defined per ISO week; query it with metric_time__week.")
    if "weekly_active_users" in asked and any(not g.startswith("metric_time") for g in group_by):
        out.append("Slices add up to more than total WAU: a user active in two workspaces counts once in each slice they "
                   "appear in, but once in the company total. Never sum the slices.")
    mature = {f["dimension"] for f in filters if f.get("op", "=") == "=" and f.get("value") is True}
    # each step needs its own window; a cohort past 30 days is also past 7
    if asked & PAID_METRICS and "funnel_workspace__is_paid_mature" not in mature:
        out.append("Recent signup cohorts have not had their full 30-day window to pay and under-count. "
                   "Filter funnel_workspace__is_paid_mature = true for complete cohorts.")
    if asked & KEY_ACTION_METRICS and not mature & {"funnel_workspace__is_paid_mature", "funnel_workspace__is_key_action_mature"}:
        out.append("Recent signup cohorts have not had their full 7-day window for the key action and under-count. "
                   "Filter funnel_workspace__is_key_action_mature = true for complete cohorts.")
    if asked & ADOPTION_METRICS:
        one_feature = any(f["dimension"] == "adoption_row__feature_key" and f.get("op", "=") == "=" for f in filters)
        if "adoption_row__feature_key" not in group_by and not one_feature:
            out.append("Adoption is defined per feature: group or filter by adoption_row__feature_key. Without it the "
                       "numbers mean 'any feature'.")
        if "metric_time__week" not in group_by:
            out.append("Adoption is defined per week. Over a longer period these are workspaces eligible / adopting in at "
                       "least one week, so the rate is higher than the weekly rate.")
    return out


@mcp.tool()
def list_metrics() -> list[dict]:
    """List every governed metric with its label, business definition and owner."""
    return [{"name": m.name, "label": m.label, "type": str(m.type.value), "definition": m.description,
             "owner": _meta(m).get("owner")}
            for m in sorted(engine.list_metrics(include_dimensions=False), key=lambda m: m.name)]


@mcp.tool()
def get_dimensions(metrics: list[str]) -> list[dict]:
    """Dimensions you can group or filter by for ALL the given metrics. Use the returned `name` exactly.
    Time: metric_time__day / metric_time__week / metric_time__month / metric_time__year."""
    unknown = set(metrics) - set(_metrics_by_name())
    if unknown:
        return [{"error": f"Unknown metric(s): {sorted(unknown)}. Call list_metrics."}]
    out = [{"name": name, "description": text} for name, text in TIME_DIMENSIONS.items()]
    for d in engine.simple_dimensions_for_metrics(metrics):
        name = d.granularity_free_dunder_name
        if "metric_time" in name:
            continue
        out.append({"name": name, "description": d.description})
    return out


@mcp.tool()
def query_metrics(metrics: list[str], group_by: list[str] | None = None, filters: list[dict] | None = None,
                  order_by: list[str] | None = None, limit: int | None = None) -> dict:
    """Query governed metrics.

    metrics:  names from list_metrics.
    group_by: names from get_dimensions, e.g. ["metric_time__week", "adoption_row__feature_key"].
    filters:  list of {"dimension": name from get_dimensions, "op": one of = != > >= < <= in, "value": ...}, ANDed,
              e.g. [{"dimension": "adoption_row__feature_key", "op": "=", "value": "skills"}]
              or [{"dimension": "metric_time__day", "op": ">=", "value": "2026-11-01"}]. SQL is not accepted.
    order_by: e.g. ["metric_time__week"] or ["-weekly_active_users"].
    Returns rows plus definitions, data_as_of and caveats that MUST be reported with the answer."""
    return run_query(metrics, group_by, filters, order_by, limit)


def run_query(metrics: list[str], group_by: list[str] | None = None, filters: list[dict] | None = None,
              order_by: list[str] | None = None, limit: int | None = None, *,
              max_rows: int = MAX_ROWS, entities: tuple[str, ...] = ()) -> dict:
    """query_metrics for in-repo callers (the charts). `entities` also allows filtering on those join keys, and
    `max_rows` raises the row cap. Neither is exposed to agents."""
    catalogue = _metrics_by_name()
    unknown = [m for m in metrics if m not in catalogue]
    if unknown:
        return {"status": "refused",
                "reason": f"No governed metric named {unknown}. Do not approximate it with another metric. "
                          "Tell the user it is not defined and call request_new_metric."}
    group_by, filters = group_by or [], filters or []
    if FIRST_PAID_DIMENSIONS & {*group_by, *(f.get("dimension") for f in filters)} and set(metrics) != {"paid_workspaces"}:
        return {"status": "refused",
                "reason": "First-paid plan and price exist only for workspaces that paid, so a rate or signup count split by "
                          "them is wrong. Query paid_workspaces by price, query signups without it, and divide."}
    limit = max(1, min(limit or max_rows, max_rows))
    try:
        where = _where(filters, {d["name"] for d in get_dimensions(metrics)}, entities)
        request = MetricFlowQueryRequest.create(
            metric_names=metrics, group_by_names=group_by, where_constraints=where or None,
            order_by_names=order_by, limit=limit)
        result = engine.query(request)
        sql = engine.explain(request).sql_statement.sql
        as_of, stalest, late = _freshness(catalogue, metrics, group_by + [f["dimension"] for f in filters])
    except Exception as exc:  # invalid dimension, bad filter, ...
        return {"status": "error", "error": str(exc).strip()[:2000],
                "hint": "Check names with get_dimensions; dimension names are entity-qualified."}
    finally:
        _release_db()
    table = result.result_df
    caveats = _caveats(metrics, group_by, filters, as_of, late)
    if len(table.rows) == limit:
        caveats.append(f"The result was cut at {limit} rows and may be incomplete.")
    return {
        "status": "ok",
        "columns": list(table.column_names),
        "rows": [[c.isoformat() if isinstance(c, (dt.date, dt.datetime)) else c for c in r] for r in table.rows],
        "definitions": {m: catalogue[m].description for m in metrics},
        "owners": {m: _meta(catalogue[m]).get("owner") for m in metrics},
        "data_as_of": str(as_of),
        "stalest_source": stalest,
        "caveats": caveats,
        "sql": sql,
    }


@mcp.tool()
def request_new_metric(question: str, proposed_name: str, proposed_definition: str, requested_by: str = "agent") -> dict:
    """Use when no governed metric answers the question. Files a metric request with a proposed
    definition, which an analytics engineer reviews as a PR. Never invent the number instead."""
    ticket = {"id": f"METRIC-{int(dt.datetime.now().timestamp())}", "created_at": dt.datetime.now().isoformat(),
              "question": question, "proposed_name": proposed_name,
              "proposed_definition": proposed_definition, "requested_by": requested_by, "status": "open"}
    with open(REQUESTS_FILE, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(ticket) + "\n")
    return {"status": "requested", "ticket": ticket,
            "message_for_user": "This metric isn't defined yet, so I can't give a trustworthy number. "
                                f"I opened {ticket['id']} for the analytics team with the proposed definition."}


def _demo() -> None:
    def show(title, obj):
        print(f"\n=== {title}")
        print(json.dumps(obj, indent=2, default=str)[:3000])
    show("list_metrics", [m["name"] for m in list_metrics()])
    r = query_metrics(["weekly_active_users"], ["metric_time__week"], order_by=["metric_time__week"])
    r.pop("sql")
    show("WAU by week", r)
    r = query_metrics(["signups", "signup_to_key_action_rate", "key_action_to_paid_rate", "signup_to_paid_rate"],
                      ["metric_time__week"], [{"dimension": "funnel_workspace__is_paid_mature", "op": "=", "value": True}],
                      order_by=["metric_time__week"])
    r.pop("sql")
    show("Funnel, mature cohorts", r)
    r = query_metrics(["feature_adoption_rate", "eligible_workspaces"], ["metric_time__week", "adoption_row__feature_key"],
                      [{"dimension": "adoption_row__feature_key", "op": "=", "value": "skills"}], order_by=["metric_time__week"])
    r.pop("sql")
    show("Skills adoption", r)
    show("Unknown metric -> refused", query_metrics(["net_revenue_retention"]))
    show("SQL in a filter -> rejected", query_metrics(["signups"], filters=[
        {"dimension": "funnel_workspace__signup_source", "op": "=", "value": "x'; select email from bronze.stg_app_users --"}]))


if __name__ == "__main__":
    if "--demo" in sys.argv:
        _demo()
    else:
        mcp.run()
