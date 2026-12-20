"""Turn the last dbt run into alerts, one per problem, addressed to the owner who can fix it.

Reads dbt's own artifacts (run_results.json, manifest.json), so every test is alertable with no extra setup:
- who:     test `meta.owner`, else the group of the model it tests (dbt/models/_groups.yml)
- what:    the test's failing rows, when it stores them (tests/monitoring)
- so what: the governed metrics at risk: test `meta.affects`; for a stale source, the metrics that declare it in
           `meta.sources`; otherwise everything downstream in dbt lineage (which overstates)
- do what: test `meta.runbook`

The prototype prints the messages. In production the same text is posted to one Slack channel after each run.

Usage:  python prototype/monitoring/send_alerts.py [path/to/dbt/target] [path/to/hops.duckdb]
"""
from __future__ import annotations

import json
import pathlib
import sys

import duckdb

ROOT = pathlib.Path(__file__).resolve().parents[1]
CHANNEL = "#data-alerts"


def downstream_metrics(manifest: dict, start: list[str]) -> list[str]:
    seen, queue = set(), list(start)
    while queue:
        node = queue.pop()
        if node not in seen:
            seen.add(node)
            queue += manifest["child_map"].get(node, [])
    return sorted(n.split(".")[-1] for n in seen if n.startswith("metric."))


def metrics_reading(manifest: dict, sources: set[str]) -> list[str]:
    return sorted(m["name"] for m in manifest["metrics"].values() if sources & set(m["config"]["meta"].get("sources", [])))


def failing_rows(db: str, relation: str | None, limit: int = 5) -> list[dict]:
    if not relation:
        return []
    con = duckdb.connect(db, read_only=True)
    try:
        cur = con.execute(f"select * from {relation} limit {limit}")
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except duckdb.Error:
        return []
    finally:
        con.close()


def build_alerts(target: pathlib.Path, db: str) -> list[dict]:
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    results = json.loads((target / "run_results.json").read_text(encoding="utf-8"))["results"]
    owners = {g["name"]: g["owner"] for g in manifest["groups"].values()}
    alerts = []
    for r in results:
        if r["status"] not in ("warn", "fail", "error"):
            continue
        node = manifest["nodes"].get(r["unique_id"]) or manifest["unit_tests"].get(r["unique_id"], {})
        meta = (node.get("config") or {}).get("meta") or {}
        parents = (node.get("depends_on") or {}).get("nodes", [])
        tested = manifest["nodes"].get(node.get("attached_node") or (parents[0] if parents else ""), {})
        owner = meta.get("owner") or (node.get("config") or {}).get("group") or (tested.get("config") or {}).get("group") \
            or "analytics_engineering"
        rows = failing_rows(db, node.get("relation_name") if r["status"] in ("warn", "fail") else None)
        stale = {row["source_name"] for row in rows if "source_name" in row}
        alerts.append({
            "severity": "warn" if r["status"] == "warn" else "error",
            "check": node.get("name", r["unique_id"]),
            "owner": owners[owner],
            "rows": rows,
            "message": r.get("message") or "",
            "metrics": meta.get("affects") or (metrics_reading(manifest, stale) if stale
                                               else downstream_metrics(manifest, parents or [r["unique_id"]])),
            "runbook": meta.get("runbook", "Open the failing test in the dbt project and check the rows it returns."),
        })
    return sorted(alerts, key=lambda a: (a["severity"], a["check"]))


def render(alert: dict) -> str:
    lines = [f"[{alert['severity'].upper()}] {alert['check']}  ->  {alert['owner']['slack']} ({alert['owner']['name']})"]
    lines += ["    " + ", ".join(f"{k}={v}" for k, v in row.items()) for row in alert["rows"]] or [f"    {alert['message']}"]
    if alert["metrics"]:
        lines.append(f"    may affect: {', '.join(alert['metrics'])}")
    lines.append(f"    next step:  {alert['runbook']}")
    return "\n".join(lines)


def main() -> None:
    target = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dbt" / "target"
    db = sys.argv[2] if len(sys.argv) > 2 else str(ROOT / "hops.duckdb")
    alerts = build_alerts(target, db)
    print(f"{CHANNEL}: {len(alerts)} alert(s)\n")
    print("\n\n".join(render(a) for a in alerts))


if __name__ == "__main__":
    main()
