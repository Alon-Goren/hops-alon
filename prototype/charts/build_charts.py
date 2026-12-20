"""Charts for the three example metrics, read from the dbt semantic layer (MetricFlow).

The numbers come from the same governed metrics the agents use (query_metrics in the MCP server),
so a chart can never disagree with an agent's answer. Distinct counts and rates can't be re-added in
the browser, so every date range, grain, filter and group-by is a new query.

Usage:  python prototype/charts/build_charts.py            ->  prototype/charts/metrics.html (default view)
        python prototype/charts/build_charts.py --serve    ->  http://127.0.0.1:8765 (interactive)
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--serve", action="store_true", help="serve the interactive page on 127.0.0.1")
parser.add_argument("--port", type=int, default=8765)
ARGS = parser.parse_args()

HERE = pathlib.Path(__file__).resolve().parent
sys.argv = sys.argv[:1]
sys.path.insert(0, str(HERE.parent / "mcp"))
import metrics_server as ms  # noqa: E402  (sets up MetricFlow on the dbt project)

GRAINS = ["day", "week", "month", "year"]
TOP_N = 8  # number of categorical colours; more series than this can't be told apart
SKILLS_WAVE_2 = dt.date(2026, 11, 9)
MAX_ROWS = 100_000

# What the page can filter and group by, and the dimension that carries it for each metric.
# A missing entry means the metric has no such attribute.
ENTITIES = {
    "plan": {"label": "Plan", "active": "activity__workspace_plan", "adoption": "adoption_row__workspace_plan"},
    "size": {"label": "Company size", "active": "workspace__company_size_band",
             "funnel": "workspace__company_size_band", "adoption": "workspace__company_size_band"},
    "source": {"label": "Signup source", "funnel": "funnel_workspace__signup_source"},
    "workspace": {"label": "Workspace", "active": "workspace", "adoption": "workspace"},
}
CARD_METRIC = {"active": "weekly_active_users", "funnel": "signups", "adoption": "feature_adoption_rate"}


def query(metrics, group_by, filters=()):
    r = ms.run_query(metrics, group_by, list(filters), [g for g in group_by if g.startswith("metric_time")] or None,
                     max_rows=MAX_ROWS, entities=("workspace",))
    if r["status"] != "ok":
        raise RuntimeError(r.get("error") or r.get("reason"))
    return r


def rows(r):
    return [dict(zip(r["columns"], row)) for row in r["rows"]]


def day(s: str) -> dt.date:
    return dt.date.fromisoformat(s[:10])


def bucket(d: dt.date, grain: str) -> dt.date:
    if grain == "week":
        return d - dt.timedelta(days=d.weekday())
    if grain == "month":
        return d.replace(day=1)
    return d.replace(month=1, day=1) if grain == "year" else d


def bucket_end(start: dt.date, grain: str) -> dt.date:
    if grain == "month":
        return (start + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
    if grain == "year":
        return start.replace(month=12, day=31)
    return start + dt.timedelta(days=6 if grain == "week" else 0)


def load_options() -> dict:
    """Date range of the data, and the values each filter offers."""
    days = [day(r[0]) for r in query(["weekly_active_users"], ["metric_time__day"])["rows"]]
    values = {}
    for key, ent in ENTITIES.items():
        if key == "workspace":  # thousands of them: the page takes an ID instead
            continue
        found = set()
        for card, metric in CARD_METRIC.items():
            if card in ent:
                found |= {row[0] for row in query([metric], [ent[card]])["rows"] if row[0] is not None}
        # size bands sort by their lower bound, 'unknown' goes last
        values[key] = sorted(found, key=lambda v: (v == "unknown", int(v.split("-")[0].rstrip("+")) if v[0].isdigit() else 0, v))
    features = sorted(r[0] for r in query(["feature_adoption_rate"], ["adoption_row__feature_key"])["rows"])
    return {"first_day": str(min(days)), "last_day": str(max(days)), "values": values, "features": features,
            "labels": {k: e["label"] for k, e in ENTITIES.items()}}


OPTIONS = load_options()
FIRST_DAY, LAST_DAY = day(OPTIONS["first_day"]), day(OPTIONS["last_day"])


def parse_state(params: dict) -> dict:
    """Validate the page's controls. Raises ValueError on anything unexpected."""
    state = {"grain": params.get("grain") or "week", "group": params.get("group", ""),
             "feature": params.get("feature", ""), "rate": params.get("rate") or "paid"}
    state["from"] = dt.date.fromisoformat(params.get("from") or str(FIRST_DAY))
    state["to"] = dt.date.fromisoformat(params.get("to") or str(LAST_DAY))
    if state["grain"] not in GRAINS or state["group"] not in ("", *ENTITIES) or state["rate"] not in ("paid", "key_action"):
        raise ValueError("Unknown grain, group or rate.")
    if state["feature"] not in ("", *OPTIONS["features"]):
        raise ValueError("Unknown feature.")
    if state["from"] > state["to"]:
        raise ValueError("'From' is after 'To'.")
    state["filters"] = {k: params[k].strip() for k in ENTITIES if params.get(k, "").strip()}
    return state


class Card:
    """One metric card: which filters apply, the query filters, the group dimension and the caveats."""

    def __init__(self, key: str, state: dict, grain: str | None = None):
        self.state, self.grain = state, grain or state["grain"]
        self.caveats: list[str] = []
        self.notes: list[str] = []
        self.as_of = ""
        missing = [ENTITIES[k]["label"].lower() for k in state["filters"] if key not in ENTITIES[k]]
        # A filter that can't be applied blocks the card: unfiltered numbers would look filtered.
        self.blocked = f"This metric can't be filtered by {', '.join(missing)}. Clear that filter to see it." if missing else ""
        self.group = state["group"]
        if self.group and key not in ENTITIES[self.group]:
            self.notes.append(f"Can't be grouped by {ENTITIES[self.group]['label'].lower()}; showing the total.")
            self.group = ""
        self.dim = ENTITIES[self.group][key] if self.group else None
        time = "metric_time__week" if key == "adoption" else "metric_time__day"  # adoption has no daily grain
        start = bucket(state["from"], "week") if key == "adoption" else state["from"]
        # the days the query covers: adoption is filtered by week start, so it always takes whole weeks
        self.lo = start
        self.hi = bucket_end(bucket(state["to"], "week"), "week") if key == "adoption" else state["to"]
        self.where = [{"dimension": time, "op": ">=", "value": str(start)},
                      {"dimension": time, "op": "<=", "value": str(state["to"])}]
        self.where += [{"dimension": ENTITIES[k][key], "op": "=", "value": v}
                       for k, v in state["filters"].items() if key in ENTITIES[k]]

    def q(self, metrics, group_by, extra=()):
        r = query(metrics, group_by, self.where + list(extra))
        self.caveats += [c for c in r["caveats"] if c not in self.caveats]
        self.as_of = r["data_as_of"][:16]
        return rows(r)

    def period(self, row) -> str:
        return str(bucket(day(row[f"metric_time__{self.grain}"]), self.grain))

    def periods(self, keys, extra_partial=()) -> list[dict]:
        lo, hi = max(self.lo, FIRST_DAY), min(self.hi, LAST_DAY)
        # the last day of data is itself incomplete
        return [{"key": k, "partial": day(k) < lo or bucket_end(day(k), self.grain) >= min(hi + dt.timedelta(days=1), LAST_DAY)
                 or k in extra_partial} for k in sorted(set(keys))]

    def groups(self, data) -> list[tuple[str | None, str, int]]:
        """(value, label, colour slot) per series. The slot follows the value, so filtering never repaints a series."""
        if not self.dim:
            return [(None, "", 0)]
        present = {r[self.dim] for r in data}
        domain = OPTIONS["values"].get(self.group) or sorted(present)
        if len(domain) > TOP_N:
            self.notes.append(f"Showing the first {TOP_N} of {len(domain)} values.")
        return [(v, v, i) for i, v in enumerate(domain[:TOP_N]) if v in present]

    def result(self, **extra) -> dict:
        return {"blocked": self.blocked, "notes": self.notes, "caveats": self.caveats, "as_of": self.as_of,
                "grain": self.grain, **extra}


def active_card(state) -> dict:
    c = Card("active", state)
    grain = c.grain
    title = "Weekly active users" if grain == "week" else f"Active users per {grain}"
    if grain != "week":
        c.notes.append(f"The governed metric is weekly. This is the same active-user count per {grain}, not WAU.")
    if c.blocked:
        return c.result(title=title, periods=[], series=[])
    time = f"metric_time__{grain}"
    top, extra = [], []
    if c.group == "workspace":
        totals = sorted((r for r in c.q(["weekly_active_users"], ["workspace"]) if r["workspace"] != "unknown"),
                        key=lambda r: (-r["weekly_active_users"], r["workspace"]))
        top = [r["workspace"] for r in totals[:TOP_N]]
        if not top:
            return c.result(title=title, periods=[], series=[])
        extra = [{"dimension": "workspace", "op": "in", "value": top}]
        c.caveats.clear()  # the ranking query's caveats are not about the chart
        c.notes.append(f"Showing the {len(top)} workspaces with the most active users in the range.")
    data = c.q(["weekly_active_users"], [time, c.dim] if c.dim else [time], extra)
    groups = [(w, w, i) for i, w in enumerate(top)] if top else c.groups(data)
    series = [{"name": label or "Active users", "slot": slot,
               "values": {c.period(r): r["weekly_active_users"] for r in data if not c.dim or r[c.dim] == value}}
              for value, label, slot in groups]
    periods = c.periods(c.period(r) for r in data)
    for s in series:  # no row means nobody was active, which is a zero and not a gap
        s["values"] = {p["key"]: s["values"].get(p["key"], 0) for p in periods}
    return c.result(title=title, periods=periods, series=series)


def funnel_card(state) -> dict:
    c = Card("funnel", state)
    title = "Signup → first key action (7 days) → paid (30 days)"
    if c.blocked:
        return c.result(title=title, periods=[], series=[], pooled=[], table=None, grouped=False)
    time = f"metric_time__{c.grain}"
    by = [time, c.dim] if c.dim else [time]

    def mature(flag):
        return [{"dimension": f"funnel_workspace__is_{flag}_mature", "op": "=", "value": True}]

    key_rows = c.q(["signups", "key_action_workspaces", "signup_to_key_action_rate"], by, mature("key_action"))
    paid_rows = c.q(["signups", "key_action_workspaces", "paid_workspaces", "signup_to_paid_rate"], by, mature("paid"))
    # all signups, mature or not, to tell which periods leave some out
    total = {c.period(r): r["signups"] for r in rows(query(["signups"], [time], c.where))}

    def immature(data):  # periods where some signup weeks are left out because their window is still open
        n = {}
        for r in data:
            n[c.period(r)] = n.get(c.period(r), 0) + r["signups"]
        return {k for k in n if n[k] < total[k]}

    def series_of(data, metric, name, slot, value=None):
        picked = [r for r in data if value is None or r[c.dim] == value]
        return {"name": name, "slot": slot, "values": {c.period(r): r[metric] for r in picked},
                "extra": {c.period(r): f"of {r['signups']:,}" for r in picked}}

    if c.dim:
        shown = paid_rows if state["rate"] == "paid" else key_rows
        metric = "signup_to_paid_rate" if state["rate"] == "paid" else "signup_to_key_action_rate"
        series = [series_of(shown, metric, label, slot, value) for value, label, slot in c.groups(shown)]
        keys, partial = [c.period(r) for r in shown], immature(shown)
    else:
        series = [series_of(key_rows, "signup_to_key_action_rate", "Signup → key action", 0),
                  series_of(paid_rows, "signup_to_paid_rate", "Signup → paid", 1)]
        keys, partial = [c.period(r) for r in key_rows + paid_rows], immature(key_rows) | immature(paid_rows)

    pooled = [["Signed up", sum(r["signups"] for r in paid_rows)],
              ["Key action ≤7d", sum(r["key_action_workspaces"] for r in paid_rows)],
              ["Paid ≤30d", sum(r["paid_workspaces"] for r in paid_rows)]] if paid_rows else []

    def pct(v):
        return "–" if v is None else f"{v:.0%}"

    paid_by = {(c.period(r), r.get(c.dim)): r["signup_to_paid_rate"] for r in paid_rows}
    table_rows = []
    for r in key_rows:
        k = (c.period(r), r.get(c.dim))
        table_rows.append([k[0], *([r[c.dim]] if c.dim else []), f"{r['signups']:,}", pct(r["signup_to_key_action_rate"]),
                           pct(paid_by[k]) if k in paid_by else "not mature"])
    table = {"head": ["Signup period", *([ENTITIES[c.group]["label"]] if c.dim else []),
                      "Signups", "→ key action (7d)", "→ paid (30d)"], "rows": table_rows}
    return c.result(title=title, periods=c.periods(keys, partial), series=series, pooled=pooled, table=table,
                    grouped=bool(c.dim))


def adoption_card(state) -> dict:
    c = Card("adoption", state, "week" if state["grain"] == "day" else state["grain"])
    if state["grain"] == "day":
        c.notes.append("Adoption has no daily grain; showing weeks.")
    if c.group == "workspace":
        c.notes.append("One workspace's adoption is only 0% or 100%, so it isn't grouped. Filter by workspace instead.")
        c.group, c.dim = "", None
    feature = state["feature"]
    if c.dim and not feature:
        feature = "skills"
        c.notes.append("Grouping needs one feature; showing Skills.")
    title = "Feature adoption rate" + (f": {feature.capitalize()}" if feature else "")
    if c.blocked:
        return c.result(title=title, periods=[], series=[])
    time = f"metric_time__{c.grain}"
    split = c.dim or "adoption_row__feature_key"
    only = [{"dimension": "adoption_row__feature_key", "op": "=", "value": feature}] if feature else []
    data = c.q(["feature_adoption_rate", "eligible_workspaces", "adopting_workspaces"], [time, split], only)
    groups = c.groups(data) if c.dim else [(f, f.capitalize(), i) for i, f in enumerate(OPTIONS["features"])
                                           if not feature or f == feature]
    series = []
    for value, label, slot in groups:
        picked = [r for r in data if r[split] == value]
        series.append({"name": label, "slot": slot,
                       "values": {c.period(r): r["feature_adoption_rate"] for r in picked},
                       "extra": {c.period(r): f"({r['adopting_workspaces']:,}/{r['eligible_workspaces']:,})" for r in picked}})
    ref = str(bucket(SKILLS_WAVE_2, c.grain)) if c.grain in ("week", "month") and feature in ("", "skills") else None
    return c.result(title=title, periods=c.periods(c.period(r) for r in data), series=series, ref=ref)


def build_payload(state: dict) -> dict:
    cards = {"active": active_card(state), "funnel": funnel_card(state), "adoption": adoption_card(state)}
    return {"options": OPTIONS, "cards": cards,
            "state": {**state, "from": str(state["from"]), "to": str(state["to"])}}


def page(payload: dict, live: bool) -> str:
    data = json.dumps(payload).replace("</", "<\\/")
    template = (HERE / "template.html").read_text(encoding="utf-8")
    return template.replace("/*__LIVE__*/false", json.dumps(live)).replace("/*__DATA__*/null", data)


class Handler(BaseHTTPRequestHandler):
    def send(self, status: int, content_type: str, body: str) -> None:
        raw = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        # Refuse other host names, so a web page can't reach this server by rebinding its DNS name to 127.0.0.1.
        if self.headers.get("Host", "").rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
            return self.send(403, "text/plain", "forbidden")
        url = urllib.parse.urlsplit(self.path)
        if url.path not in ("/", "/api/data"):
            return self.send(404, "text/plain", "not found")
        try:
            payload = build_payload(parse_state(dict(urllib.parse.parse_qsl(url.query))))
        except (ValueError, RuntimeError) as exc:
            return self.send(400, "application/json", json.dumps({"error": str(exc)}))
        if url.path == "/api/data":
            return self.send(200, "application/json", json.dumps(payload))
        return self.send(200, "text/html", page(payload, live=True))


if ARGS.serve:
    server = HTTPServer(("127.0.0.1", ARGS.port), Handler)  # one request at a time: MetricFlow isn't thread-safe
    print(f"Serving on http://127.0.0.1:{ARGS.port}  (Ctrl+C to stop)", flush=True)
    server.serve_forever()
else:
    out = HERE / "metrics.html"
    out.write_text(page(build_payload(parse_state({})), live=False), encoding="utf-8")
    print(f"wrote {out}")
