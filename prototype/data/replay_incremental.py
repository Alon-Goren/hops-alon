"""Check that product_events built in daily increments equals a full rebuild, with late events and duplicates.

Copies hops.duckdb's raw rows into a scratch database one load day at a time and runs the dbt model after each
day, the way production would. Then it compares the result, row by row, with a full refresh.

Usage:  python prototype/data/replay_incremental.py [days=6] [lookback_days]
        (lookback_days overrides event_lookback_days; 0 should fail, which proves the check works)
"""
import os
import subprocess
import sys
import tempfile
from datetime import timedelta

import duckdb

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DBT = os.path.join(os.path.dirname(sys.executable), "dbt")
DAYS = int(sys.argv[1]) if len(sys.argv) > 1 else 6
VARS = ["--vars", f"event_lookback_days: {int(sys.argv[2])}"] if len(sys.argv) > 2 else []
LOAD_COL = {"raw_rudderstack": "uuid_ts", "raw_app_cdc": "_cdc_ingested_at"}


def dbt(db: str, *args: str) -> None:
    r = subprocess.run([DBT, *args, *VARS, "--profiles-dir", ".", "--target-path", os.path.join(os.path.dirname(db), "target")],
                       cwd=os.path.join(ROOT, "dbt"), env={**os.environ, "HOPS_DUCKDB": db}, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode:
        sys.exit(r.stdout + r.stderr)


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "replay.duckdb")
        src = os.path.join(ROOT, "hops.duckdb").replace("\\", "/")

        def sql(q: str):
            con = duckdb.connect(db)
            try:
                con.execute(f"attach '{src}' as src (read_only)")
                return con.execute(q).fetchall()
            finally:
                con.close()

        tables = sql("select schema_name, table_name from duckdb_tables() where database_name = 'src' "
                     "and schema_name in ('raw_rudderstack', 'raw_app_cdc') and table_name not like '\\_%' escape '\\'")
        for s in LOAD_COL:
            sql(f"create schema {s}")
        for s, t in tables:
            sql(f'create table {s}."{t}" as from src.{s}."{t}" limit 0')
        end = sql("select max(uuid_ts) from src.raw_rudderstack.tracks")[0][0]
        cutoffs = [end - timedelta(days=d) for d in range(DAYS, -1, -1)]

        prev = None
        late_dups = 0
        for i, cut in enumerate(cutoffs):
            for s, t in tables:
                c = LOAD_COL[s]
                after = f"and {c} > '{prev}'" if prev else ""
                sql(f'insert into {s}."{t}" from src.{s}."{t}" where {c} <= \'{cut}\' {after}')
            if prev:   # copies of messages that an earlier run already stored
                late_dups += sql(f"select count(*) from raw_rudderstack.tracks t join silver.product_events e "
                                 f"on e.message_id = t.id where t.uuid_ts > '{prev}'")[0][0]
            else:
                dbt(db, "seed")
            dbt(db, "run", "--select", "+product_events")
            n, ids = sql("select count(*), count(distinct message_id) from silver.product_events")[0]
            print(f"run {i + 1:>2} loaded to {cut:%Y-%m-%d %H:%M}  events {n:>7,}  duplicates {n - ids}")
            assert n == ids, "duplicate message_id"
            prev = cut

        sql("create table main.incremental as from silver.product_events")
        dbt(db, "run", "--select", "product_events", "--full-refresh")
        diff = sql("select (select count(*) from (from main.incremental except from silver.product_events)), "
                   "(select count(*) from (from silver.product_events except from main.incremental))")[0]
        print(f"\nredelivered copies of already-stored events: {late_dups}")
        print(f"rows that differ from a full refresh: {diff[0]} extra, {diff[1]} missing")
        assert late_dups > 0, "the replay did not exercise late duplicates"
        assert diff == (0, 0), "incremental result differs from a full refresh"
        print("OK")


if __name__ == "__main__":
    main()
