"""Charts for the three example metrics, read from the dbt semantic layer (MetricFlow).

The numbers come from the same governed metrics the agents use (query_metrics in the MCP server),
so a chart can never disagree with an agent's answer. Output: one self-contained HTML page.

Usage:  python prototype/charts/build_charts.py   ->  prototype/charts/metrics.html
"""

from __future__ import annotations

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.argv = sys.argv[:1]
sys.path.insert(0, str(HERE.parent / "mcp"))
import metrics_server as ms  # noqa: E402  (sets up MetricFlow on the dbt project)


def q(metrics, group_by, filters=None, order_by=None):
    r = ms.query_metrics(metrics, group_by, filters, order_by or ["metric_time__week"])
    if r["status"] != "ok":
        raise RuntimeError(r)
    return r


def rows_as_dicts(r):
    return [dict(zip(r["columns"], row)) for row in r["rows"]]


def week(s: str) -> str:
    return s[:10]


wau = q(["weekly_active_users"], ["metric_time__week"])
key_mature = rows_as_dicts(q(["signups", "key_action_workspaces", "signup_to_key_action_rate"], ["metric_time__week"],
                             [{"dimension": "funnel_workspace__is_key_action_mature", "op": "=", "value": True}]))
paid_mature = rows_as_dicts(q(["signups", "key_action_workspaces", "paid_workspaces", "signup_to_paid_rate"],
                              ["metric_time__week"], [{"dimension": "funnel_workspace__is_paid_mature", "op": "=", "value": True}]))
adoption = q(["feature_adoption_rate", "eligible_workspaces", "adopting_workspaces"],
             ["metric_time__week", "adoption_row__feature_key"],
             order_by=["metric_time__week", "adoption_row__feature_key"])

data_as_of = wau["data_as_of"]
partial_week = max(week(r[0]) for r in wau["rows"])

payload = {
    "data_as_of": data_as_of[:16],
    "partial_week": partial_week,
    "wau": [{"week": week(w), "value": v} for w, v in wau["rows"]],
    "funnel_pooled": {
        "cohorts": [week(r["metric_time__week"]) for r in paid_mature],
        "signups": sum(r["signups"] for r in paid_mature),
        "key_action": sum(r["key_action_workspaces"] for r in paid_mature),
        "paid": sum(r["paid_workspaces"] for r in paid_mature),
    },
    "funnel_rates": {
        "key_action": [{"week": week(r["metric_time__week"]), "value": r["signup_to_key_action_rate"],
                        "n": r["signups"]} for r in key_mature],
        "paid": [{"week": week(r["metric_time__week"]), "value": r["signup_to_paid_rate"], "n": r["signups"]}
                 for r in paid_mature],
    },
    "adoption": [{"week": week(d["metric_time__week"]), "feature": d["adoption_row__feature_key"],
                  "value": d["feature_adoption_rate"], "eligible": d["eligible_workspaces"],
                  "adopting": d["adopting_workspaces"]} for d in rows_as_dicts(adoption)],
    "skills_wave_2": "2026-11-09",
    "definitions": {**wau["definitions"], **adoption["definitions"]},
}

html = (HERE / "template.html").read_text(encoding="utf-8").replace("/*__DATA__*/null", json.dumps(payload))
out = HERE / "metrics.html"
out.write_text(html, encoding="utf-8")
print(f"wrote {out}")
