"""Generate 60 days of synthetic raw data for the Hops analytics prototype.

Writes every raw table defined in prototype/raw/ddl.sql into a DuckDB file, plus
ground-truth tables computed from the simulation's own state (not from the raw
tables), so the dbt models can be checked against an independent answer.

Usage:  python prototype/data/generate.py [path/to/hops.duckdb]
"""

from __future__ import annotations

import csv
import json
import os
import random
import sys
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import duckdb

# ---------------------------------------------------------------------------
# Parameters
# ---------------------------------------------------------------------------
SEED = 42
WINDOW_START = datetime(2026, 10, 12)              # Monday
DAYS = 60
WINDOW_END = WINDOW_START + timedelta(days=DAYS)   # exclusive (Fri 2026-12-11)
NOW = WINDOW_END + timedelta(hours=6)              # "current time" of the warehouse
BASE_FROM = datetime(2026, 4, 1)                   # existing customer base created from here

N_BASE_WORKSPACES = 600
NEW_SIGNUPS_PER_DAY = 15
N_ANONYMOUS_ONLY_VISITORS = 3000

P_DUPLICATE = 0.01        # RudderStack at-least-once redelivery
P_LATE_DUPLICATE = 0.3    # share of redeliveries that arrive 1-2 days after the first copy
P_LATE = 0.02             # loaded hours to days after the event
P_MISSING_WS = 0.005      # product events where instrumentation missed workspace_id
P_CLOCK_SKEW = 0.01       # client clock wrong (original_timestamp off)

SKILLS_SECOND_WAVE = WINDOW_START + timedelta(days=30)

# Definitions mirrored by the ground truth (the dbt models implement the same rules in SQL)
ACTIVE_EVENTS = {
    "agent_message_sent", "document_created", "document_edited", "table_created", "table_edited",
    "app_created", "app_used", "automation_created", "connection_added", "skill_created", "skill_used",
}  # + automation_run where trigger = 'manual'
KEY_ACTION_EVENTS = {"document_created", "table_created", "app_created", "automation_created"}
FEATURES = {
    "documents": {"document_created", "document_edited"},
    "tables": {"table_created", "table_edited"},
    "apps": {"app_created", "app_used"},
    "automations": {"automation_created", "automation_run:manual"},
    "connections": {"connection_added"},
    "skills": {"skill_created", "skill_used"},
}
PER_EVENT_TABLES = {
    "user_signed_up", "workspace_created", "member_invited", "document_created", "table_created",
    "app_created", "automation_created", "automation_run", "connection_added", "skill_created",
    "checkout_started",
}
PRODUCT_EVENTS_WITH_WS = ACTIVE_EVENTS | {"automation_run", "member_invited", "checkout_started",
                                          "settings_viewed", "app_opened", "login"}

rng = random.Random(SEED)
dup_rng = random.Random(SEED + 1)   # separate stream: duplicate timing must not change the simulation


def rid(prefix: str) -> str:
    return f"{prefix}_{rng.getrandbits(52):013x}"


def fmt(ts: datetime | None) -> str:
    return "" if ts is None else ts.strftime("%Y-%m-%d %H:%M:%S.%f")


def week_start(ts: datetime) -> datetime:
    d = datetime(ts.year, ts.month, ts.day)
    return d - timedelta(days=d.weekday())


# ---------------------------------------------------------------------------
# Domain objects
# ---------------------------------------------------------------------------
@dataclass
class User:
    id: str
    email: str
    name: str
    created_at: datetime
    kind: str                      # base | creator | invited | internal
    is_internal: bool = False
    devices: list = field(default_factory=list)          # anonymous_ids
    identified_devices: set = field(default_factory=set)
    workspaces: list = field(default_factory=list)       # [(Workspace, joined_at, weight)]
    p0: float = 0.3
    half_life: float | None = None
    floor: float = 0.0
    last_ws: str | None = None


@dataclass
class Workspace:
    id: str
    name: str
    domain: str
    created_at: datetime
    creator: User
    is_internal: bool = False
    is_new: bool = False           # self-serve signup inside the window
    objects: dict = field(default_factory=lambda: defaultdict(list))  # type -> [(id, creator_id)]
    flags: dict = field(default_factory=dict)  # flag -> on_since (datetime) ; absent = off
    paid_at: datetime | None = None
    aha_at: datetime | None = None
    no_create_until: datetime | None = None


# raw rows per table, ground-truth action log
rows: dict[str, list[dict]] = defaultdict(list)
truth: list[tuple] = []           # (ts, user_id, workspace_id, event_key, is_internal)
stats: dict[str, int] = defaultdict(int)

users: list[User] = []
workspaces: list[Workspace] = []

FIRST = ["Noa", "Lior", "Dana", "Amit", "Maya", "Yoni", "Tal", "Omer", "Shira", "Eitan", "Gal", "Roni",
         "Alex", "Sam", "Jordan", "Taylor", "Chris", "Robin", "Jamie", "Avery"]
LAST = ["Levi", "Cohen", "Mizrahi", "Peretz", "Biton", "Friedman", "Smith", "Garcia", "Chen", "Brown"]
UTMS = [("google", "cpc", "brand"), ("google", "cpc", "generic"), ("linkedin", "paid_social", "q4_launch"),
        ("newsletter", "email", "weekly"), ("", "", ""), ("", "", ""), ("producthunt", "referral", "")]


def cdc(table: str, ts: datetime, change: str, record: dict) -> None:
    lag = timedelta(minutes=rng.uniform(1, 20))
    rows[f"raw_app_cdc.{table}"].append({
        **record, "_cdc_change_type": change, "_cdc_source_ts": fmt(ts),
        "_cdc_uuid": rid("cdc"), "_cdc_ingested_at": fmt(min(ts + lag, NOW)),
    })


def new_user(kind: str, created_at: datetime, domain: str, internal: bool = False) -> User:
    first, last = rng.choice(FIRST), rng.choice(LAST)
    u = User(id=rid("usr"), email=f"{first.lower()}.{last.lower()}{rng.randint(1, 999)}@{domain}",
             name=f"{first} {last}", created_at=created_at, kind=kind, is_internal=internal)
    u.devices.append(rid("anon"))
    users.append(u)
    cdc("users", created_at, "INSERT", {"user_id": u.id, "email": u.email, "full_name": u.name,
                                        "created_at": fmt(created_at), "is_internal": str(internal).lower()})
    return u


def new_workspace(creator: User, created_at: datetime, internal: bool = False, is_new: bool = False,
                  domain: str | None = None) -> Workspace:
    domain = domain or creator.email.split("@")[1]
    name = domain.split(".")[0].capitalize()
    ws = Workspace(id=rid("ws"), name=name, domain=domain, created_at=created_at, creator=creator,
                   is_internal=internal, is_new=is_new)
    workspaces.append(ws)
    cdc("workspaces", created_at + timedelta(seconds=1), "INSERT", {
        "workspace_id": ws.id, "name": name, "created_at": fmt(created_at),
        "created_by_user_id": creator.id, "is_internal": str(internal).lower(), "deleted_at": ""})
    add_member(ws, creator, created_at + timedelta(seconds=1), invited_by=None, role="admin")
    # flags at creation
    if rng.random() < 0.5:
        set_flag(ws, "new_editor", created_at + timedelta(seconds=2))
    if is_new:
        p_skills = 0.3 if created_at < SKILLS_SECOND_WAVE else 0.6
        if rng.random() < p_skills:
            set_flag(ws, "skills_v2", created_at + timedelta(seconds=2))
    return ws


def add_member(ws: Workspace, u: User, joined_at: datetime, invited_by: User | None, role="member",
               weight: float = 1.0) -> None:
    u.workspaces.append((ws, joined_at, weight))
    cdc("memberships", joined_at, "INSERT", {
        "membership_id": rid("mem"), "workspace_id": ws.id, "user_id": u.id, "role": role,
        "joined_at": fmt(joined_at), "invited_by_user_id": invited_by.id if invited_by else "",
        "removed_at": ""})


def set_flag(ws: Workspace, flag: str, ts: datetime) -> None:
    ws.flags[flag] = ts
    cdc("feature_flag_targets", ts, "INSERT", {"flag_key": flag, "workspace_id": ws.id,
                                               "variant": "on", "updated_at": fmt(ts)})


def flags_json(ws: Workspace | None, ts: datetime) -> str:
    if ws is None:
        return ""
    return json.dumps({f: ("on" if f in ws.flags and ws.flags[f] <= ts else "off")
                       for f in ("skills_v2", "new_editor")}, separators=(",", ":"))


def create_object(ws: Workspace, kind: str, u: User, ts: datetime, source: str | None = None) -> str:
    oid = rid(kind[:3])
    ws.objects[kind].append((oid, u.id))
    table = {"document": "documents", "table": "data_tables", "app": "apps", "automation": "automations"}[kind]
    source = source or rng.choices(["blank", "template", "ai"], [50, 35, 15])[0]
    cdc(table, ts, "INSERT", {"id": oid, "workspace_id": ws.id, "created_by_user_id": u.id,
                              "created_at": fmt(ts), "creation_source": source, "deleted_at": ""})
    if ts >= WINDOW_START and rng.random() < 0.03:       # a few get soft-deleted later
        dts = ts + timedelta(days=rng.uniform(1, 20))
        if dts < WINDOW_END:
            cdc(table, dts, "UPDATE", {"id": oid, "workspace_id": ws.id, "created_by_user_id": u.id,
                                       "created_at": fmt(ts), "creation_source": source, "deleted_at": fmt(dts)})
    return oid, source


# ---------------------------------------------------------------------------
# RudderStack emission (applies delivery quirks; records ground truth first)
# ---------------------------------------------------------------------------
def _common(ts, user_id, anon_id, ws_id, lib, path=None, referrer=None, utm=("", "", ""), flags=""):
    skew = timedelta(hours=rng.choice([-3, 2, 5])) if rng.random() < P_CLOCK_SKEW else timedelta(0)
    sent = ts + skew + timedelta(milliseconds=rng.randint(50, 3000))
    received = ts + timedelta(milliseconds=rng.randint(100, 4000))
    if rng.random() < P_LATE:
        load = received + timedelta(hours=rng.uniform(2, 72))
        stats["late_rows"] += 1
    else:
        load = received + timedelta(minutes=rng.uniform(1, 30))
    return {
        "id": rid("msg"), "anonymous_id": anon_id or "", "user_id": user_id or "",
        "timestamp": fmt(ts), "original_timestamp": fmt(ts + skew), "sent_at": fmt(sent),
        "received_at": fmt(received), "uuid_ts": fmt(min(load, NOW)),
        "context_library_name": "rudder-analytics.js" if lib == "web" else "rudder-sdk-node",
        "context_ip": "" if lib != "web" else f"10.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}",
        "context_user_agent": "" if lib != "web" else rng.choice(["Chrome/131", "Safari/18.2", "Firefox/133", "Edge/131"]),
        "context_page_path": path or "", "context_page_referrer": referrer or "",
        "context_campaign_source": utm[0], "context_campaign_medium": utm[1], "context_campaign_name": utm[2],
        "context_workspace_id": ws_id or "", "context_flags": flags,
    }


def _redelivered_at(first_load: str) -> str:
    delay = timedelta(minutes=rng.uniform(1, 90))
    if dup_rng.random() < P_LATE_DUPLICATE:
        delay = timedelta(hours=dup_rng.uniform(24, 48))
        stats["late_duplicates"] += 1
    return fmt(min(datetime.fromisoformat(first_load) + delay, NOW))


def _append(table: str, row: dict) -> None:
    rows[table].append(row)
    if rng.random() < P_DUPLICATE:
        dup = dict(row)
        dup["uuid_ts"] = _redelivered_at(row["uuid_ts"])
        rows[table].append(dup)
        stats[f"duplicate_rows:{table}"] += 1


def track(event: str, ts: datetime, u: User | None, ws: Workspace | None, *, lib="web", anon=None,
          props: dict | None = None, truth_key: str | None = None) -> None:
    if ts >= WINDOW_END:
        return
    props = props or {}
    if u is not None:
        truth.append((ts, u.id, ws.id if ws else None, truth_key or event, u.is_internal or (ws and ws.is_internal)))
    ws_id = ws.id if ws else None
    if ws_id and lib == "web" and event in PRODUCT_EVENTS_WITH_WS and rng.random() < P_MISSING_WS:
        ws_id = None
        stats["missing_workspace_id"] += 1
    base = _common(ts, u.id if u else None, anon, ws_id, lib, path="/app" if lib == "web" else None,
                   flags=flags_json(ws, ts) if lib == "web" else "")
    # one message -> tracks row (+ per-event row); a redelivery duplicates both
    is_dup = rng.random() < P_DUPLICATE
    copies = 2 if is_dup else 1
    for c in range(copies):
        b = dict(base)
        if c == 1:
            b["uuid_ts"] = _redelivered_at(base["uuid_ts"])
            stats["duplicate_messages"] += 1
        rows["raw_rudderstack.tracks"].append({**b, "event": event, "event_text": event.replace("_", " ").title()})
        if event in PER_EVENT_TABLES:
            rows[f"raw_rudderstack.{event}"].append({**b, "event": event, **props})


def page(ts, u: User | None, anon, path, url_host, ws=None, utm=("", "", ""), referrer=""):
    if ts >= WINDOW_END:
        return
    search = "" if not utm[0] else f"?utm_source={utm[0]}&utm_medium={utm[1]}&utm_campaign={utm[2]}"
    row = _common(ts, u.id if u else None, anon, ws.id if ws else None, "web", path=path, referrer=referrer,
                  utm=utm, flags=flags_json(ws, ts))
    _append("raw_rudderstack.pages", {**row, "name": path.strip("/").split("/")[0] or "home", "path": path,
                                      "url": f"https://{url_host}{path}{search}", "referrer": referrer,
                                      "search": search, "title": f"Hops | {path}"})


def identify(ts, u: User, anon):
    if ts >= WINDOW_END:
        return
    row = _common(ts, u.id, anon, None, "web")
    _append("raw_rudderstack.identifies", {**row, "context_traits_email": u.email, "context_traits_name": u.name})
    u.identified_devices.add(anon)


def group(ts, u: User, anon, ws: Workspace):
    if ts >= WINDOW_END:
        return
    row = _common(ts, u.id, anon, ws.id, "web", flags=flags_json(ws, ts))
    _append("raw_rudderstack.groups", {**row, "group_id": ws.id})
    u.last_ws = ws.id


# ---------------------------------------------------------------------------
# Billing and CRM
# ---------------------------------------------------------------------------
# The subscription plans on hops.ai/pricing (read 2026-12-20): (plan, USD cents per month, share of new subscriptions).
# Team AI is one plan sold at four prices. Pay as you go is not a subscription, so those workspaces have no row here.
# The shares are assumptions, and so is the Enterprise amount (the site says "Custom").
PLANS = [("team_ai", 20_000, 45), ("team_ai", 50_000, 25), ("team_ai", 100_000, 15),
         ("team_ai", 200_000, 10), ("enterprise", 500_000, 5)]


def pay(ws: Workspace, ts: datetime, payer: User, emit_events: bool = True) -> None:
    plan, amount = rng.choices([p[:2] for p in PLANS], [p[2] for p in PLANS])[0]
    if emit_events:
        track("checkout_started", ts - timedelta(minutes=rng.uniform(2, 30)), payer, ws, props={"plan": plan})
    cus = rid("cus")
    missing_meta = (not ws.is_new) and rng.random() < 0.04
    if missing_meta:
        stats["stripe_customers_without_workspace"] += 1
    rows["raw_stripe.customers"].append({"id": cus, "email": payer.email,
                                         "metadata_workspace_id": "" if missing_meta else ws.id,
                                         "created": fmt(ts), "_synced_at": fmt(NOW - timedelta(hours=1))})
    sub = rid("sub")
    rows["raw_stripe.subscriptions"].append({"id": sub, "customer_id": cus, "status": "active", "plan": plan,
                                             "amount": amount, "currency": "usd", "created": fmt(ts),
                                             "canceled_at": "", "ended_at": "", "_synced_at": fmt(NOW - timedelta(hours=1))})
    k, inv_ts = 0, ts
    while inv_ts < WINDOW_END:
        rows["raw_stripe.invoices"].append({
            "id": rid("in"), "customer_id": cus, "subscription_id": sub,
            "billing_reason": "subscription_create" if k == 0 else "subscription_cycle",
            "amount_paid": amount, "currency": "usd", "status": "paid", "created": fmt(inv_ts),
            "paid_at": fmt(inv_ts + timedelta(seconds=rng.randint(5, 120))), "_synced_at": fmt(NOW - timedelta(hours=1))})
        k += 1
        inv_ts = ts + timedelta(days=30 * k)
    ws.paid_at = ts


def make_crm() -> None:
    for ws in workspaces:
        if ws.is_internal:
            continue
        if rng.random() < (0.9 if ws.paid_at else 0.5):
            stats["crm_companies"] += 1
            linked = rng.random() < 0.85
            emp = int(rng.lognormvariate(3.3, 1.2)) + 1
            rows["raw_crm.companies"].append({
                "company_id": rid("co"), "name": ws.name, "domain": ws.domain,
                "workspace_id": ws.id if linked else "", "employee_count": emp,
                "industry": rng.choice(["software", "agency", "finance", "healthcare", "retail", "education"]),
                "lifecycle_stage": "customer" if ws.paid_at else rng.choice(["lead", "opportunity"]),
                "updated_at": fmt(NOW - timedelta(days=rng.uniform(0, 30))), "_synced_at": fmt(NOW - timedelta(hours=2))})


# ---------------------------------------------------------------------------
# Population
# ---------------------------------------------------------------------------
def company_domain() -> str:
    return f"{rng.choice(['acme', 'nova', 'blue', 'peak', 'orbit', 'lumen', 'atlas', 'delta', 'kite', 'zen'])}{rng.randint(100, 99999)}.com"


def build_base() -> None:
    span = (WINDOW_START - timedelta(days=1) - BASE_FROM).total_seconds()
    for _ in range(N_BASE_WORKSPACES):
        created = BASE_FROM + timedelta(seconds=rng.uniform(0, span))
        domain = company_domain()
        creator = new_user("base", created, domain)
        ws = new_workspace(creator, created, domain=domain)
        engagement = rng.choices([0.6, 0.3, 0.1, 0.01], [15, 35, 30, 20])[0]
        creator.p0 = engagement
        for _ in range(rng.choices([0, 1, 2, 3, 5], [30, 25, 20, 15, 10])[0]):
            joined = created + timedelta(days=rng.uniform(1, (WINDOW_START - created).days or 1))
            joined = min(joined, WINDOW_START - timedelta(hours=1))
            m = new_user("base", joined, domain)
            m.p0 = max(0.01, engagement * rng.uniform(0.4, 1.2))
            add_member(ws, m, joined, invited_by=creator)
        # existing content
        scale = {0.6: 4, 0.3: 2, 0.1: 1, 0.01: 0.3}[engagement]
        for kind, n in (("document", 8), ("table", 3), ("app", 1), ("automation", 1.5)):
            for _ in range(int(rng.expovariate(1 / (n * scale)) if scale else 0)):
                ts = created + timedelta(seconds=rng.uniform(0, (WINDOW_START - created).total_seconds()))
                create_object(ws, kind, creator, ts)
        if rng.random() < 0.25 and engagement >= 0.1:
            pay_ts = created + timedelta(days=rng.uniform(7, max(8, (WINDOW_START - created).days)))
            pay(ws, min(pay_ts, WINDOW_START - timedelta(days=1)), creator, emit_events=False)
    # a few base users are also members of a second base workspace
    for u in rng.sample([u for u in users if u.kind == "base"], 60):
        other = rng.choice(workspaces)
        if other.id not in {w.id for w, _, _ in u.workspaces}:
            joined = max(other.created_at, u.created_at) + timedelta(days=rng.uniform(1, 10))
            if joined < WINDOW_START:
                add_member(other, u, joined, invited_by=other.creator, weight=0.25)
    # skills_v2 first rollout wave, before the window
    for ws in workspaces:
        if rng.random() < 0.3:
            set_flag(ws, "skills_v2", WINDOW_START - timedelta(days=7) + timedelta(hours=rng.uniform(0, 24)))


def build_internal() -> None:
    created = BASE_FROM - timedelta(days=200)
    admin = new_user("internal", created, "hops.ai", internal=True)
    ws = new_workspace(admin, created, internal=True, domain="hops.ai")
    admin.p0 = 0.7
    for _ in range(5):
        u = new_user("internal", created + timedelta(days=rng.uniform(1, 100)), "hops.ai", internal=True)
        u.p0 = 0.7
        add_member(ws, u, u.created_at, invited_by=admin)
    for kind in ("document", "table", "automation"):
        for _ in range(5):
            create_object(ws, kind, admin, created + timedelta(days=rng.uniform(1, 150)))
    set_flag(ws, "skills_v2", created + timedelta(days=150))


def skills_second_wave() -> None:
    for ws in workspaces:
        if "skills_v2" not in ws.flags and ws.created_at < SKILLS_SECOND_WAVE and not ws.is_internal:
            if rng.random() < 0.43:          # ~30% of all existing workspaces
                set_flag(ws, "skills_v2", SKILLS_SECOND_WAVE + timedelta(hours=rng.uniform(9, 12)))


def anonymous_visit(ts, anon, utm, n_pages):
    t = ts
    for i in range(n_pages):
        page(t, None, anon, rng.choice(["/", "/pricing", "/blog/ai-agents", "/templates", "/customers"]),
             "hops.ai", utm=utm if i == 0 else ("", "", ""), referrer="https://www.google.com/" if i == 0 else "")
        t += timedelta(minutes=rng.uniform(0.5, 4))


def build_signup(signup_ts: datetime) -> None:
    domain = company_domain()
    u = new_user("creator", signup_ts, domain)
    anon = u.devices[0]
    utm = rng.choice(UTMS)
    # pre-signup marketing visits (same root-domain cookie -> same anonymous_id)
    orphaned = rng.random() < 0.05
    pre_anon = rid("anon") if orphaned else anon
    if orphaned:
        stats["orphaned_presignup_cookies"] += 1
    for _ in range(rng.randint(1, 3)):
        anonymous_visit(signup_ts - timedelta(days=rng.uniform(0.01, 10)), pre_anon, utm, rng.randint(1, 4))
    page(signup_ts - timedelta(minutes=2), None, anon, "/signup", "app.hops.ai")
    identify(signup_ts, u, anon)
    track("user_signed_up", signup_ts + timedelta(seconds=1), u, None, lib="node",
          props={"signup_method": rng.choice(["google", "email"])})
    ws = new_workspace(u, signup_ts + timedelta(seconds=3), is_new=True, domain=domain)
    track("workspace_created", signup_ts + timedelta(seconds=4), u, ws, lib="node", props={"workspace_name": ws.name})
    group(signup_ts + timedelta(seconds=5), u, anon, ws)
    if rng.random() < 0.1:                       # second device, logs in later
        u.devices.append(rid("anon"))
    # trajectory
    will_aha = rng.random() < 0.55
    if will_aha:
        ws.aha_at = signup_ts + timedelta(days=rng.uniform(0, 6.5))
        u.p0, u.half_life, u.floor = 0.6, 25, 0.2
    else:
        ws.no_create_until = signup_ts + timedelta(days=7.5)
        u.p0, u.half_life, u.floor = 0.35, 4, 0.02
    p_pay = 0.22 if will_aha else 0.0
    if rng.random() < p_pay:
        pay_ts = max(ws.aha_at + timedelta(hours=rng.uniform(1, 48)), signup_ts + timedelta(days=rng.uniform(2, 29)))
        if pay_ts < signup_ts + timedelta(days=30) and pay_ts < WINDOW_END:
            ws.paid_at = pay_ts                  # settled during the activity loop
    elif rng.random() < 0.05:
        ws.paid_at = None
        stats["abandoned_checkouts"] += 1
        t = signup_ts + timedelta(days=rng.uniform(1, 20))
        if t < WINDOW_END:
            track("checkout_started", t, u, ws, props={"plan": "team_ai"})
    # invites
    for _ in range(rng.choices([0, 1, 2, 3], [50, 25, 15, 10])[0]):
        inv_ts = signup_ts + timedelta(days=rng.uniform(1, 14))
        if inv_ts >= WINDOW_END:
            continue
        track("member_invited", inv_ts, u, ws, props={"invitee_role": "member"})
        if rng.random() > 0.8:
            continue
        join_ts = inv_ts + timedelta(hours=rng.uniform(1, 48))
        if join_ts >= WINDOW_END:
            continue
        existing = [x for x in users if x.kind in ("creator", "base") and x.created_at < inv_ts and x is not u]
        if rng.random() < 0.15 and existing:
            m = rng.choice(existing)            # already a Hops user -> now in two workspaces
            weight = 0.3
            stats["multi_workspace_users"] += 1
        else:
            m = new_user("invited", join_ts, domain)
            weight = 1.0
            m.p0, m.half_life, m.floor = 0.35, 15, 0.1
        add_member(ws, m, join_ts, invited_by=u, weight=weight)
        identify(join_ts, m, m.devices[0])
        group(join_ts + timedelta(seconds=2), m, m.devices[0], ws)


# ---------------------------------------------------------------------------
# Activity
# ---------------------------------------------------------------------------
ACTIONS = [  # (event, weight, needs_object_kind, creates_object_kind, needs_flag)
    ("agent_message_sent", 6.0, None, None, None),
    ("document_created", 1.0, None, "document", None),
    ("document_edited", 3.0, "document", None, None),
    ("table_created", 0.6, None, "table", None),
    ("table_edited", 2.0, "table", None, None),
    ("app_created", 0.3, None, "app", None),
    ("app_used", 1.5, "app", None, None),
    ("automation_created", 0.4, None, "automation", None),
    ("automation_run", 0.8, "automation", None, None),
    ("connection_added", 0.2, None, None, None),
    ("skill_created", 0.4, None, None, "skills_v2"),
    ("skill_used", 1.2, None, None, "skills_v2"),
    ("settings_viewed", 0.5, None, None, None),
]


def p_active(u: User, day_start: datetime) -> float:
    if u.half_life is None:
        return u.p0
    age = (day_start - u.created_at).days
    return max(u.floor, u.p0 * 0.5 ** (age / u.half_life))


def do_action(event, u, ws, anon, ts):
    if event in ("document_created", "table_created", "app_created", "automation_created"):
        kind = event.split("_")[0]
        oid, src = create_object(ws, kind, u, ts)
        track(event, ts, u, ws, anon=anon, props={"object_id": oid, "creation_source": src})
    elif event == "automation_run":
        aid = rng.choice(ws.objects["automation"])[0]
        track(event, ts, u, ws, anon=anon, props={"automation_id": aid, "trigger": "manual"},
              truth_key="automation_run:manual")
    elif event == "connection_added":
        track(event, ts, u, ws, anon=anon, props={"connector_name": rng.choice(["slack", "gmail", "hubspot", "notion", "drive"])})
    elif event == "skill_created":
        track(event, ts, u, ws, anon=anon, props={"skill_id": rid("skl")})
    else:
        track(event, ts, u, ws, anon=anon)


def session(u: User, ws: Workspace, start: datetime, forced: str | None = None) -> None:
    anon = u.devices[-1] if (len(u.devices) > 1 and rng.random() < 0.4) else u.devices[0]
    t = start
    if anon not in u.identified_devices:
        identify(t, u, anon)
    track(rng.choice(["app_opened", "login"]), t, u, ws, anon=anon)
    if u.last_ws != ws.id:
        group(t + timedelta(seconds=1), u, anon, ws)
    for _ in range(rng.randint(1, 3)):
        t += timedelta(seconds=rng.uniform(5, 90))
        page(t, u, anon, rng.choice(["/app/home", "/app/docs", "/app/tables", "/app/automations", "/app/agent"]),
             "app.hops.ai", ws=ws)
    n = 0 if (forced is None and rng.random() < 0.2) else 1 + int(rng.expovariate(1 / 4))
    can_create = ws.no_create_until is None or t >= ws.no_create_until
    if forced:
        t += timedelta(minutes=rng.uniform(0.5, 5))
        do_action(forced, u, ws, anon, t)
    for _ in range(n):
        t += timedelta(minutes=rng.uniform(0.3, 6))
        options = [(e, w) for e, w, need, creates, flag in ACTIONS
                   if (need is None or ws.objects[need])
                   and (creates is None or can_create)
                   and (flag is None or (flag in ws.flags and ws.flags[flag] <= t))]
        do_action(rng.choices([e for e, _ in options], [w for _, w in options])[0], u, ws, anon, t)


def simulate() -> None:
    for d in range(DAYS):
        day = WINDOW_START + timedelta(days=d)
        if day == SKILLS_SECOND_WAVE:
            skills_second_wave()
        # new self-serve signups today
        for _ in range(max(0, int(rng.gauss(NEW_SIGNUPS_PER_DAY, 4)))):
            build_signup(day + timedelta(hours=rng.uniform(6, 22)))
        for _ in range(N_ANONYMOUS_ONLY_VISITORS // DAYS):
            anonymous_visit(day + timedelta(hours=rng.uniform(0, 24)), rid("anon"), rng.choice(UTMS), rng.randint(1, 3))
        # sessions
        for u in list(users):
            memberships = [(w, j, wt) for w, j, wt in u.workspaces if j < day + timedelta(days=1)]
            if not memberships:
                continue
            forced_today = [w for w, _, _ in memberships
                            if w.creator is u and w.aha_at and day <= w.aha_at < day + timedelta(days=1)]
            if forced_today:
                ws = forced_today[0]
                ws_aha, ws.aha_at = ws.aha_at, None          # consume
                session(u, ws, ws_aha - timedelta(minutes=3),
                        forced=rng.choice(["document_created", "table_created", "app_created", "automation_created"]))
                continue
            if rng.random() >= p_active(u, day):
                continue
            ws = rng.choices([w for w, _, _ in memberships], [wt for _, _, wt in memberships])[0]
            start = max(day + timedelta(hours=rng.uniform(6, 22)), max(j for w, j, _ in memberships if w is ws) + timedelta(minutes=5))
            if start < day + timedelta(days=1):
                session(u, ws, start)
        # scheduled automation runs (system-initiated)
        for ws in workspaces:
            for aid, owner_id in ws.objects["automation"]:
                if rng.random() < 0.6:
                    owner = next((x for x in [ws.creator] if x.id == owner_id), ws.creator)
                    track("automation_run", day + timedelta(hours=rng.uniform(0, 24)), owner, ws, lib="node",
                          props={"automation_id": aid, "trigger": "scheduled"}, truth_key="automation_run:scheduled")
        # payments due today
        for ws in workspaces:
            if ws.is_new and ws.paid_at and day <= ws.paid_at < day + timedelta(days=1) and not ws.flags.get("_paid"):
                ws.flags["_paid"] = ws.paid_at
                pay(ws, ws.paid_at, ws.creator)
    for ws in workspaces:
        ws.flags.pop("_paid", None)


# ---------------------------------------------------------------------------
# Ground truth (from simulation state, independent of the raw tables)
# ---------------------------------------------------------------------------
def ground_truth() -> dict[str, list[dict]]:
    ws_by_id = {w.id: w for w in workspaces}
    acts = [(ts, uid_, wid, ev) for ts, uid_, wid, ev, internal in truth
            if not internal and ws_by_id.get(wid) is not None and not ws_by_id[wid].is_internal]
    active = [(ts, uid_, wid, ev) for ts, uid_, wid, ev in acts
              if ev in ACTIVE_EVENTS or ev == "automation_run:manual"]

    weeks = sorted({week_start(WINDOW_START + timedelta(days=d)) for d in range(DAYS)})
    wau = defaultdict(set)
    ws_active = defaultdict(set)
    for ts, uid_, wid, ev in active:
        wau[week_start(ts)].add(uid_)
        ws_active[week_start(ts)].add(wid)
    gt_wau = [{"week_start": fmt(w), "is_partial_week": str(w + timedelta(days=7) > WINDOW_END).lower(),
               "wau": len(wau[w])} for w in weeks]

    # funnel
    first_key = {}
    for ts, uid_, wid, ev in acts:
        if ev in KEY_ACTION_EVENTS and (wid not in first_key or ts < first_key[wid]):
            first_key[wid] = ts
    cohorts = defaultdict(lambda: {"workspaces": 0, "key_action_7d": 0, "paid_30d": 0})
    for ws in workspaces:
        if not ws.is_new:
            continue
        c = cohorts[week_start(ws.created_at)]
        c["workspaces"] += 1
        k = first_key.get(ws.id)
        if k and k <= ws.created_at + timedelta(days=7):
            c["key_action_7d"] += 1
            if ws.paid_at and k <= ws.paid_at <= ws.created_at + timedelta(days=30):
                c["paid_30d"] += 1
    gt_funnel = [{"cohort_week": fmt(w), **cohorts[w],
                  "key_action_mature": str(w + timedelta(days=7 + 7) <= WINDOW_END).lower(),
                  "paid_mature": str(w + timedelta(days=7 + 30) <= WINDOW_END).lower()}
                 for w in weeks if w in cohorts]

    # feature adoption
    usage = defaultdict(set)   # (week, feature) -> workspaces
    for ts, uid_, wid, ev in acts:
        for f, evs in FEATURES.items():
            if ev in evs:
                usage[(week_start(ts), f)].add(wid)
    gt_adopt = []
    for w in weeks:
        w_end = min(w + timedelta(days=7), WINDOW_END)
        for f in FEATURES:
            eligible = {wid for wid in ws_active[w]
                        if f != "skills" or ("skills_v2" in ws_by_id[wid].flags and ws_by_id[wid].flags["skills_v2"] < w_end)}
            adopted = usage[(w, f)] & eligible
            gt_adopt.append({"week_start": fmt(w), "feature_key": f, "eligible_workspaces": len(eligible),
                             "adopting_workspaces": len(adopted)})
    return {"ground_truth.wau_weekly": gt_wau, "ground_truth.funnel_cohorts": gt_funnel,
            "ground_truth.feature_adoption_weekly": gt_adopt}


# ---------------------------------------------------------------------------
# Load
# ---------------------------------------------------------------------------
def load(db_path: str, gt: dict) -> None:
    if os.path.exists(db_path):
        os.remove(db_path)
    con = duckdb.connect(db_path)
    ddl = os.path.join(os.path.dirname(__file__), "..", "raw", "ddl.sql")
    con.execute(open(ddl, encoding="utf-8").read())
    con.execute("create schema ground_truth")
    con.execute("create table ground_truth.wau_weekly (week_start timestamp, is_partial_week boolean, wau integer)")
    con.execute("create table ground_truth.funnel_cohorts (cohort_week timestamp, workspaces integer, key_action_7d integer,"
                " paid_30d integer, key_action_mature boolean, paid_mature boolean)")
    con.execute("create table ground_truth.feature_adoption_weekly (week_start timestamp, feature_key varchar,"
                " eligible_workspaces integer, adopting_workspaces integer)")
    con.execute("create table ground_truth.generation_stats (stat varchar, value integer)")
    gt["ground_truth.generation_stats"] = [{"stat": k, "value": v} for k, v in sorted(stats.items())]
    with tempfile.TemporaryDirectory() as tmp:
        for table, data in list(rows.items()) + list(gt.items()):
            if not data:
                continue
            schema, name = table.split(".")
            cols = [r[0] for r in con.execute(
                "select column_name from information_schema.columns where table_schema=? and table_name=? order by ordinal_position",
                [schema, name]).fetchall()]
            path = os.path.join(tmp, f"{table}.csv")
            with open(path, "w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=cols, extrasaction="raise")
                w.writeheader()
                for r in data:
                    w.writerow({c: r.get(c, "") for c in cols})
            con.execute(f'insert into {schema}."{name}" by name select * from read_csv(?, header=true, all_varchar=true)',
                        [path.replace("\\", "/")])
    summary = con.execute("""
        select schema_name || '.' || table_name, estimated_size
        from duckdb_tables() order by 1""").fetchall()
    con.close()
    for t, n in summary:
        print(f"{t:45s} {n:>9,}")


def flag_catalogue() -> None:
    for key, desc, created in (("new_editor", "New document editor", BASE_FROM - timedelta(days=30)),
                               ("skills_v2", "Skills: reusable agent instructions (gradual rollout)",
                                WINDOW_START - timedelta(days=10))):
        cdc("feature_flags", created, "INSERT", {"flag_key": key, "description": desc, "is_experiment": "false",
                                                 "created_at": fmt(created), "archived_at": ""})


def main() -> None:
    db_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "hops.duckdb")
    flag_catalogue()
    build_internal()
    build_base()
    simulate()
    make_crm()
    gt = ground_truth()
    load(os.path.abspath(db_path), gt)
    print("\nquirks:", dict(stats))


if __name__ == "__main__":
    main()
