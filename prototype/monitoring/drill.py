"""Failure drill: break a copy of the warehouse in three realistic ways and show which alerts fire, and to whom.

1. A web release renames `agent_message_sent`  -> the event drops to zero, and an unclassified event appears
2. The same release loses workspace_id on some events  -> coverage test
3. The Stripe sync stopped 30 hours ago  -> source freshness

The real prototype/hops.duckdb is not touched. Ground-truth tests are excluded: production has no ground truth,
so the alerts must be enough on their own.

Usage:  python prototype/monitoring/drill.py     (about 30 seconds)
"""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

import duckdb

import send_alerts

ROOT = pathlib.Path(__file__).resolve().parents[1]
DBT = pathlib.Path(sys.executable).parent / "dbt"

BREAK = """
update raw_rudderstack.tracks set event = 'agent_message_submitted'
    where event = 'agent_message_sent' and "timestamp" >= (select max("timestamp")::date from raw_rudderstack.tracks);
update raw_rudderstack.tracks set context_workspace_id = null
    where context_library_name = 'rudder-analytics.js' and hash(id) % 10 = 0
      and "timestamp" >= (select max("timestamp")::date from raw_rudderstack.tracks);
update raw_stripe.customers     set _synced_at = _synced_at - interval 30 hour;
update raw_stripe.subscriptions set _synced_at = _synced_at - interval 30 hour;
update raw_stripe.invoices      set _synced_at = _synced_at - interval 30 hour;
"""


def main() -> None:
    source = ROOT / "hops.duckdb"
    if not source.exists():
        sys.exit("prototype/hops.duckdb not found: run `python prototype/run.py` first.")
    with tempfile.TemporaryDirectory() as tmp:
        db, target = os.path.join(tmp, "hops.duckdb"), pathlib.Path(tmp, "target")
        shutil.copy(source, db)
        con = duckdb.connect(db)
        con.execute(BREAK)
        con.close()
        print("Broke a copy of the warehouse. Running dbt build on it ...\n")
        run = subprocess.run([str(DBT), "build", "--profiles-dir", ".", "--target-path", str(target), "--exclude", "source:ground_truth+"],
                             cwd=ROOT / "dbt", env={**os.environ, "HOPS_DUCKDB": db}, capture_output=True, text=True,
                             encoding="utf-8", errors="replace")
        if not (target / "run_results.json").exists():
            sys.exit(run.stdout + run.stderr)
        alerts = send_alerts.build_alerts(target, db)
        print(f"{send_alerts.CHANNEL}: {len(alerts)} alert(s)\n")
        print("\n\n".join(send_alerts.render(a) for a in alerts))
        missed = {"alert_event_volume", "alert_source_freshness", "events_missing_workspace_id"} - {a["check"] for a in alerts}
        if missed:
            sys.exit(f"\nDRILL FAILED, no alert from: {sorted(missed)}")
        print("\nDRILL OK: every injected failure raised an alert.")


if __name__ == "__main__":
    main()
