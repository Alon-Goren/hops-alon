# Retiring Amplitude: Warehouse-Native Product Analytics for People and Agents

> **Status:** design proposal + working prototype · **Date:** 2026-12-20
> **TL;DR:** Make BigQuery the single analytical source of truth. RudderStack keeps collecting events (phase 1), dbt turns raw events + operational data (CDC, Stripe, CRM) into governed Gold models, and every metric is defined once. The choice of semantic layer is out of scope; this design relies on the dbt semantic layer (MetricFlow) for now. AI agents answer only from those governed models, and KPIs always come from the semantic layer. Amplitude is switched off after a parallel-run reconciliation. RudderStack is replaced by a thin in-house collector later, only if the economics justify it.

**Short on time?** Read [DESIGN_SHORT.md](DESIGN_SHORT.md), the overview. This document is the reference behind it.

| The assignment asks for | Answered in |
|---|---|
| Assumptions and questions | §1 |
| What each tool does, what to replace, what to retire | §2.1 |
| How people and their agents get reliable answers | §2.3 |
| Alternatives, what we give up, who runs it | §4, §6.1 |
| Three metrics: definitions, "active", anonymous vs signed-in users | §5.1 – §5.4 |
| How we check that the numbers are right | §5.5 |
| Data quality, monitoring, schema changes, sensitive data, failure risks | §6 |
| Estimates and how we got them | §7 |
| Checks before committing | §8 |
| Prototype: what is built and what is not | §9, [prototype/README.md](prototype/README.md) |

---

## 1. Assumptions and questions for you

### Assumptions

| # | Assumption | Source |
|---|---|---|
| A1 | BigQuery is the warehouse; production DB changes already land there via CDC | Confirmed |
| A2 | dbt is already in use | Confirmed |
| A3 | Datadog RUM is being onboarded, so session replay / frontend debugging is covered outside analytics | Confirmed |
| A4 | Stripe stays the billing system; CRM (HubSpot) data lands in BigQuery like any other source | Stated |
| A5 | RudderStack Cloud already loads raw events into BigQuery | Assumed |
| A6 | **Access control is enforced in BigQuery, not in the agent / MCP layer:** per-agent service accounts, Gold exposed through authorized views, policy-tag masking for PII columns, per-workload query limits (A14), and job labels plus `INFORMATION_SCHEMA.JOBS` for audit. Not implemented in this assignment. | Assumed |
| A7 | Workspace = organization = account entity (plan, credits, billing, members, content); a user can belong to several workspaces and works in one at a time | Confirmed (Hops) |
| A8 | Product events can carry `workspace_id` (or can be instrumented to) | Assumed, verify |
| A9 | Stripe customers can be mapped to `workspace_id` (customer metadata or a mapping table) | Assumed, verify |
| A10 | The "active" and "first key action" lists in §5 are starting points for Product to own | Assumed |
| A11 | **This solution is not real-time.** The warehouse path is minutes-to-hours fresh, bounded by each source (§6.2). Each Gold model needs its own agreed freshness SLA with its consumers (Q8). Use cases that need real-time, such as Customer.io triggers on an event, stay on RudderStack's event stream, so that routing must remain (or be rebuilt) before RudderStack can be retired. | Assumed |
| A12 | Volumes and costs as in §7 | Estimated |
| A13 | **The feature-flag system is unknown.** If flags are served by Amplitude Experiment, retiring Amplitude also removes a *runtime* dependency of the product, so the flag migration must finish **before** cutover. Whatever system is used, flag **configuration history** must reach BigQuery, because feature adoption depends on it (§4.3). | Assumed, verify |
| A14 | **BigQuery runs on Editions (capacity pricing), Enterprise edition.** This is the basis of the BigQuery cost estimate in §7, and among the editions, the column masking in A6 needs Enterprise or higher (on-demand pricing has it too). It also lets each workload (dbt pipelines; agents and BI) have its own compute cap, so a runaway query slows down instead of raising the bill, and can't starve dbt. | Assumed, verify (Q3) |

### Questions for you

1. **Q1. Which Amplitude products are used beyond Analytics?** The design presumes Amplitude Experiment is used and replaces it (§4.3), and that session replay is on Datadog RUM (A3). Are Activation / cohort syncs or Guides & Surveys also used? Each one widens the scope.
2. **Q2. Which RudderStack destinations are active, and do we need behavioral activation?** Typically marketing automation:
   - real-time single-event triggers stay on RudderStack destinations
   - behavioral triggers (based on history) would need dbt models + Reverse ETL

   The answer decides whether the dashed Reverse ETL path is built, and the phase 2 build scope.
3. **Q3. What are the real numbers?** Event volume (UI vs backend / agent split), MAU, Amplitude and RudderStack contract value and renewal dates, and how BigQuery is billed today (on-demand or capacity, and which edition). The BigQuery cost estimate assumes Enterprise edition (A14).
4. **Q4. Who signs off on the definitions** of "active" and "first key action"? Product, or a cross-functional metrics owner?
5. **Q5. How much Amplitude history must stay queryable** for year-over-year comparisons, and how much does the current plan retain?
6. **Q6. Where do agents live?** Slack, Claude, an internal agent platform. The MCP server is interface-agnostic, but rollout and auth depend on it.
7. **Q7. What counts as "paid"?** A plan subscription only, or also a one-off credit purchase?
8. **Q8. What freshness SLA does each Gold model need?** For example: weekly metrics daily, the funnel's paid step hourly, activation signals for GTM 15 min. This sets the dbt schedule, the CDC `max_staleness` and the cost. What is `max_staleness` set to today?
9. **Q9. Which system manages feature flags today?** Amplitude Experiment, another vendor, or in-house config? Is the history of flag changes kept, and are A/B tests run on it?
10. **Q10. Does legal accept erasure by unlinking?** When a user's PII and identity links are deleted, may events keep a `user_id` that no longer points to anyone (§6.4)?

---

## 2. Requirements and scope

### 2.1 What each tool does today

| Capability | Today | Decision | Replaced by |
|---|---|---|---|
| Event collection (web / backend SDKs: `track`, `page`, `identify`, `group`) | RudderStack | **Keep** | — |
| Loading raw events into the warehouse | RudderStack → BigQuery | **Keep** | — |
| Real-time fan-out to GTM tools (CRM, email, ad conversions) | RudderStack destinations | **Keep** | — |
| Sending events to Amplitude | RudderStack → Amplitude destination | **Retire** | Switched off at cutover |
| Anonymous → signed-in identity merge | Amplitude (applied at query time, outside our control) | **Replace** | dbt identity map + workspace spine to Stripe / CRM (§5.1): auditable and rebuildable |
| Funnels, retention, cohorts, segmentation | Amplitude UI | **Replace** | dbt Gold models + semantic-layer metrics |
| Metric definitions | Implicit in Amplitude charts | **Replace** | Defined once, in code, in the dbt repo |
| Event taxonomy / governance | Amplitude Data (assumed) | **Replace** (phase 1, before cutover) | Tracking plan YAML in git, enforced by RudderStack Tracking Plans and generated SDK types (§6.3) |
| Behavioral cohorts pushed to GTM tools | Amplitude (if used: see Q2) | **Open question** | If needed: dbt model → Reverse ETL (phase 1 rudderstack)|
| Joining product data with billing / CRM / app state | Nobody (the core pain point) | **New** | dbt joins in BigQuery |
| Feature flags | Unknown (A13, Q9) | **Open question** | If Amplitude serves them: replaced before cutover. In every case, flag history lands in BigQuery (§4.3) |
| Experimentation (A/B tests) | Amplitude Experiment (presumed) | **Replace** (before cutover) | Flags move off Amplitude; exposure events land in BigQuery and results are computed there (§4.3) |
| Free-form chart building: arbitrary funnels and cohorts, clicking through to the users behind a chart | Amplitude UI | **Retire** | Not rebuilt like for like. Canonical metrics plus agents cover the recurring questions, and lookups on Gold cover "which accounts" (§4.1). Reopened if the usage check in §8 shows PMs depend on it |
| Amplitude's own event store and identity graph | Amplitude | **Retire** | A second copy of data that BigQuery already has. History is exported first (§8) |
| Session replay | Datadog RUM (A3) | **Out of analytics scope** | Stays in Datadog, owned by Engineering; no data flows into the warehouse |

### 2.2 Out of scope for this proposal

- **The BI / product-analytics UI.** Any warehouse-native tool can sit on the governed Gold layer and can be swapped later without touching the data. The prototype uses simple charts generated from the semantic layer ([prototype/charts/metrics.html](prototype/charts/metrics.html)).
- **The choice of semantic layer.** The prototype uses dbt MetricFlow. Agents and BI depend only on "a metric is defined once", not on a specific tool.
- **Access-control implementation.** Assumed to be enforced in BigQuery (see A6). It is not built in the prototype.
- **Replacing operational systems** (Stripe, CRM). The goal is to remove analytical fragmentation, not operational tools.

### 2.3 How people and their agents get reliable answers

1. **One definition per metric.** WAU, activation, conversion and feature adoption are defined once, version-controlled and code-reviewed next to the dbt models. No dashboard or agent re-implements them.
2. **Agents answer only from governed sources.** This is the same for every team's agents (GTM, Product, Engineering):

   | Question type | Source | Guardrails |
   |---|---|---|
   | **KPIs: "how many / what rate?"** WAU, conversion, adoption | **Semantic layer** (`list_metrics`, `get_dimensions`, `query_metrics`) | Defined KPIs come **only** from here, and it generates the SQL. Every answer returns the definition, freshness and caveats |
   | **Lookups: "who / which?"** e.g. "which workspaces signed up last week but never reached the key action?" | **Governed Gold models**, read-only | Gold has no PII. Counts and rates still come from the semantic layer |

   **KPI questions can use dbt's own APIs instead of custom code.** The dbt Semantic Layer already exposes metric discovery and querying through its APIs (GraphQL, JDBC, Python SDK), and dbt ships an MCP server that wraps them. Agents can call these directly, so we don't write or maintain a custom MCP layer. It also keeps token use low: the agent sends a metric name, dimensions and filters and gets back a few aggregated rows, instead of reading table schemas, writing SQL and paging through raw results. The trade-off is that these APIs require the paid dbt platform (dbt Cloud); the prototype runs dbt-core locally, so it uses a small custom MCP server with the same tool shape.

   **Agents never send SQL, not even in a filter.** Filters are structured (dimension, operator, value) and checked against allowlists, and the connection is read-only. A free-text filter would be a raw-SQL tool in disguise.

3. **Answers carry their provenance.** Each answer states the metric definition, time window, filters and **data freshness** (the stalest input source; see §6.2), and can show the compiled SQL.
4. **Fail loudly, not plausibly.** If no governed metric or lookup covers a question, the agent says so and doesn't guess. It files a request with the original question and a proposed definition. An analytics engineer reviews the change as a pull request with tests, and the metric's owner also approves any change to an *existing* definition (e.g. Product for "active"). An agent can propose a metric but never approve one.
5. **Tested numbers.** Every Gold metric has reconciliation tests against an independent source (§5.5).

---

## 3. Target architecture

```mermaid
flowchart TB
  subgraph S[1 · Sources]
    P[Product apps<br/>web · backend]
    O[Operational systems<br/>prod DB · Stripe · CRM]
  end
  subgraph C[2 · Collection & ingestion]
    RS[RudderStack<br/>phase 1]
    IH[In-house collector<br/>Cloud Run + Pub/Sub<br/>phase 2, conditional]
    CDC[CDC / ELT]
  end
  subgraph W[3 · BigQuery: single analytical source of truth]
    RAW[Raw<br/>immutable source data]
    BRZ[Bronze<br/>one model per source table<br/>views · typed · current state]
    SIL[Silver<br/>incremental · dedup<br/>joined entities · atomic events]
    GOLD[Gold<br/>business entities · product marts · metrics]
  end
  subgraph X[4 · Consumption]
    AG[AI agents via MCP<br/>GTM · Product · Eng<br/>metrics + entity lookups on Gold]
    BI[BI / product analytics UI<br/>out of scope, swappable]
    RETL[Reverse ETL / GTM activation<br/>open question: Q2]
  end
  P --> RS
  P -.-> IH
  O --> CDC
  RS --> RAW
  IH -.-> RAW
  CDC --> RAW
  RAW --> BRZ --> SIL --> GOLD
  GOLD --> AG
  GOLD --> BI
  GOLD -.-> RETL
  RS -->|real-time destinations| GTM[(CRM · email · ads)]
  RETL -.-> GTM
  style IH stroke-dasharray: 5 5
  style RETL stroke-dasharray: 5 5
```

Dashed boxes and arrows are conditional: the phase 2 collector, and Reverse ETL if Q2 shows behavioral activation is needed. The design supports both without changes to the core.

> **Architecture note:** metric definitions, business logic and semantic context are maintained once, on top of Gold, and shared by every consumer (agents and BI).

| Layer | Contents | Who reads it |
|---|---|---|
| **Raw** | RudderStack tables (`tracks`, per-event tables, `identifies`, `groups`, `pages`), CDC tables, Stripe, CRM, exactly as the loaders land them. Append-only, never edited. | Pipelines only |
| **Bronze** | First dbt layer: one **view** per source table, so nothing is stored twice. Renamed, typed, and CDC change logs reduced to current state. Redelivered events are still here. No joins across sources and no business rules, so a loader or schema change is absorbed here and nowhere else. | Analytics engineers |
| **Silver** | Materialized. Events deduplicated on `message_id` and loaded incrementally (§6.5). Sources joined: one unified events table carrying `user_id` + `workspace_id` and the business classification (§5.2); identity map; users, workspaces, memberships, flags and subscriptions with history. | Analytics engineers |
| **Gold** | Users, workspaces, weekly workspace activity, signup funnel, feature adoption, plus the semantic-layer metric definitions on top. | Agents (metrics and entity lookups), BI, Reverse ETL (if needed) |

**Real-time vs behavioral activation.** A single event that should trigger something immediately (e.g. a welcome email on `user_signed_up`) stays on RudderStack's real-time destinations. A behavioral trigger that needs history (e.g. "created 3 automations in 48h" or "usage dropped 40%") has to be computed in dbt and pushed out with Reverse ETL every 15–60 minutes. Whether that is needed is Q2.

---

## 4. Alternatives

### 4.1 Overall approach

| Option | Examples | Gains | Costs / what we give up | Who runs it | Verdict |
|---|---|---|---|---|---|
| **Managed product-analytics SaaS** | Amplitude, Mixpanel, PostHog Cloud | Polished no-SQL UI on day one | Data stays in a vendor silo, so joining operational data still needs round-trips. Pricing is per event, which grows with AI-agent traffic. Metrics are defined outside our repo. | Vendor | ❌ Doesn't fix the core pain |
| **Self-hosted open source** | An open-source analytics tool or event pipeline we host, e.g. RudderStack OSS (§4.2) | Data stays in our cloud, no license fee | We run stateful infrastructure (databases, queues, upgrades, scaling), so the license saving turns into engineer time. An analytics tool also keeps its own event store, so joining operational data still means moving data between two systems. | Platform team | ❌ False economy |
| **Warehouse-native, bought** | Mitzu, Optimizely Analytics | No-SQL UI on BigQuery with no data copy | A second place where metrics get defined, plus vendor risk (e.g. Amplitude's original warehouse-native mode was marked legacy, and Kubit has repositioned around agent analytics) | Vendor UI, our warehouse | 🟡 Possible UI on top later (out of scope) |
| **Warehouse-native, built in-house** | BigQuery + dbt + semantic layer + MCP | One source of truth; joins anything; metrics as code; fits the AI-first build culture; cheap compute | We write and maintain funnel and retention logic ourselves. PMs lose Amplitude-style free-form exploration (arbitrary funnels, Microscope, instant cohorts). | Analytics engineering (dbt, metrics, MCP). GCP manages the infrastructure. | ✅ **Chosen** |

**What we give up, explicitly:**

1. **Ad-hoc point-and-click exploration.** Mitigation: pre-modeled canonical funnels, retention and cohorts, plus agents for slicing them. A UI can be added on Gold later.
2. **Speed of creating new behavioral definitions.** A new cohort definition becomes a dbt change, not a 10-second UI action. Agents shorten this by filing the request with a proposed definition (§2.3) (this may not be a bad thing).
3. **Out-of-the-box behavioral math.** Retention windows, conversion windows and activity definitions become our code, which makes tests non-negotiable.
4. **Amplitude Experiment's built-in analysis.** If it is used, experiment results have to be computed in the warehouse instead (§4.3), a migration to plan before cutover. Session replay is not lost: it lives in Datadog RUM (A3).

### 4.2 Event collection: phased

| Option | Upfront | Ongoing | GTM fan-out | Main cost | Verdict |
|---|---|---|---|---|---|
| **A. Keep RudderStack Cloud** | ~zero (turn off the Amplitude destination) | Low (vendor) | 200+ destinations built in | License, growing with event volume | ✅ **Phase 1** |
| B. Self-host RudderStack OSS | Medium | High (Postgres job queue, upgrades, scaling) | Same destinations | Infrastructure plus engineer time, and still vendor-dependent | ❌ Worst of both |
| **C. In-house: Cloud Run + Pub/Sub → BigQuery** | Medium | Medium (we own it) | Build per destination, or Reverse ETL | Engineer time; infrastructure is small | 🟡 **Phase 2, conditional** |

**Why self-hosted RudderStack is dropped.** It looks like the natural middle ground, but it combines the downsides of the other two. We would run stateful infrastructure (a Postgres job queue, upgrades, scaling) as with in-house, yet remain vendor-dependent: the open-source edition is source-available (ELv2), relies on RudderStack's hosted control plane, and lacks Tracking Plans, Reverse ETL and Replay. Tracking Plans are what this design uses to enforce the event contract (§6.3). If we are going to own operations, we should own a simpler system (C); if not, we pay the vendor (A).

**RudderStack Cloud vs in-house: the real trade-off.**

| | A. RudderStack Cloud | C. In-house collector |
|---|---|---|
| What we pay for | A license that grows with event volume | Engineer time; infrastructure cost is small and grows linearly |
| Real-time GTM destinations | 200+ built in, maintained by the vendor | Each one built and maintained by us, or moved to Reverse ETL (batch, not real time) |
| Event contract enforcement | Tracking Plans and violation reporting built in | Ours to build: schema validation in the collector or Pub/Sub schemas |
| Operations | The vendor's on-call | Ours: Platform runs it, analytics engineering on call for data issues (§6.1) |
| Reliability building blocks | The vendor's | Pub/Sub: buffering, retries, dead-lettering, up to 31 days of replay. Delivery is at-least-once, so deduplication on `message_id` in Silver is required (it already is) |
| Data path and lock-in | Events pass through a vendor; pricing and roadmap are theirs | Events stay in our GCP project; no lock-in beyond GCP |

**Which SDK the apps use in phase 2.** Either way, the apps already call our own thin wrapper (it sets `workspace_id` once per session, §5.1), so feature code doesn't change.

- **Keep the RudderStack SDK under the wrapper (recommended).** The JS SDK is MIT-licensed and accepts any data-plane URL. If the collector implements the same HTTP API (`/v1/batch`, `/v1/track`, …), the switch is a configuration change: no re-instrumentation, and the stored `anonymous_id` carries over, so identity stitching (§5.1) isn't broken at cutover. The cost: we follow RudderStack's API shape, and an upstream SDK change is ours to absorb (pin the version, or fork it, which the license allows).
- **Build our own SDK.** Full control of the payload and no dependency on RudderStack's API. The cost: we rebuild batching, retries, offline queueing and cookie handling, re-instrument the server-side SDKs, and risk resetting every browser's `anonymous_id` at cutover, which orphans pre-signup history for marketing attribution.

**Why phased.** Retiring Amplitude and retiring RudderStack are two separate migrations. Doing both at once doubles the risk, and the warehouse design does not depend on which tool collects events: it only reads Raw.

**Phase 2 trigger.** Both must hold: the RudderStack renewal costs more than the engineering time to run the collector and rebuild the destinations we still need, **and** the destination audit (Q2) shows few enough real-time destinations remain to build them or move them to Reverse ETL. The real numbers come from Q3.

### 4.3 Feature flags

Which system serves flags today is unknown (A13, Q9), and choosing a flag tool is a separate decision. Retiring Amplitude touches flags in two ways:

1. **If Amplitude Experiment is in use, it must be replaced before cutover.** Flags are a *runtime* dependency: the product asks the flag service what to show. Ending the Amplitude contract first would change product behavior, not just reporting. If A/B tests run on it, their analysis also needs a new home: an exposure event (the user actually reached the flagged code) lands in BigQuery like any other event, and results are computed there.
2. **Flag history must reach BigQuery, whichever system serves the flags.** Feature adoption (§5.4) divides by the workspaces that *had access*, so we need to know which workspaces had a flag on, and when. If flags live in the production DB, the history arrives through the existing CDC; if a vendor serves them, through its API or export. If no history is kept today, adoption of flag-gated features can only be measured from the day we start recording it.

---

## 5. Example metrics

All three metrics run end to end in the prototype: synthetic raw events → dbt → semantic layer → MCP → agent answer.

### 5.1 Users, workspaces and identity

These facts are confirmed by Hops:

- The **workspace (= organization) is the account entity.** Plan, credits, billing, members, roles, settings and content (spaces, documents, tables, automations) all belong to a workspace.
- A **user** is a personal sign-in identity and can be a member of **several workspaces**. Role, credit limit and content are separate in each. A user works in one workspace at a time; switching reloads the app.

Identity is resolved in two places that do different jobs. RudderStack keeps an ID alive **in the browser, going forward**. dbt links IDs **in the warehouse, backwards and across systems**.

#### Step 1: RudderStack, live in the browser

Example journey: Monday blog visit → Wednesday signup → Friday login on a phone.

| When / where | What RudderStack does | What lands in BigQuery |
|---|---|---|
| **Monday, first visit** to `hops.ai` (marketing site) | The SDK generates a random `anonymous_id` (`anon_A`) and stores it in a cookie plus local storage. | `pages` rows with `anonymous_id = anon_A`, `user_id = NULL` |
| **Tuesday**, same browser | Reads the stored cookie, so `anon_A` is reused. | More `anon_A` rows |
| **Wednesday**, moves from `hops.ai` to `app.hops.ai` | **Same root domain:** the SDK sets the cookie on the top-level domain (`.hops.ai`), so the app sees the same `anon_A`. | `anon_A` continues |
| … and if the jump is to a **different domain** (e.g. a docs or partner site) | Cookies aren't shared across domains, so a **new `anonymous_id` is created** unless the link passes it along (`?ajs_aid=anon_A`). | A disconnected `anon_X` |
| **Wednesday, signup** | The app calls `identify(user_id = u_1, traits)`. The call carries **both** `anon_A` and `u_1`; **this row is the link.** From now on the SDK attaches `u_1` to every event. | One `identifies` row (`anon_A`, `u_1`); subsequent events have `user_id = u_1` |
| **Friday, phone browser** | New device, so new `anon_B`. Logging in calls `identify(u_1)` again. | A second link row (`anon_B`, `u_1`) |
| **Logout** | `reset()` clears the user but **keeps `anonymous_id` by default**. Our wrapper also asks for a new `anonymous_id`, so the next person on a shared device doesn't inherit it. | — |

**What RudderStack does *not* do:**

- It **does not rewrite history.** Monday's and Tuesday's rows keep `user_id = NULL` forever. The warehouse is append-only.
- It **cannot link IDs that never met.** If a browser's cookie expires before signup, the earlier visits are orphaned. Safari ITP caps JavaScript-set cookies at 7 days without a visit. Serving the RudderStack SDK and data plane from our own subdomain with server-set cookies mitigates this (and reduces ad-blocker loss), but only if Safari doesn't treat that subdomain as a disguised third party (a CNAME to the vendor). The same applies to a cross-domain jump without `ajs_aid`.

The real-time destinations (CRM, email) receive the `identify` call and merge on their side by their own rules.

#### Step 2: dbt, in the warehouse

1. **Anonymous → user.** An identity map is built from every `identifies` row:
   - each `anonymous_id` maps to the **first** `user_id` it was identified as;
   - an `anonymous_id` later identified as a different user (a shared device) is flagged and only used up to the second identify;
   - **two known `user_id`s are never merged.**

   The map is its own Silver model; the atomic events model keeps `user_id` and `anonymous_id` exactly as they arrived. Only the marketing attribution models (first-touch UTM, visit → signup) join events to the map, which credits Monday's blog visit to `u_1` **retroactively**: the same outcome as Amplitude's merge, but auditable and rebuildable at any time. Product metrics don't use the map, because every post-signup event already carries `user_id`. Keeping it out of the atomic events model also keeps that model incremental: a new signup would otherwise rewrite weeks-old anonymous rows. The attribution models are small and cheap to rebuild in full.
2. **User → business entities, across systems.** Deterministic key joins in Silver build a **workspace spine**:

   | Link | Key | Notes |
   |---|---|---|
   | user → workspace | Event `workspace_id`; CDC `memberships` for "who belongs where" | Many-to-many; the event's own `workspace_id` decides where an action belongs |
   | workspace → Stripe customer | `workspace_id` in Stripe customer metadata | Required (A9); one workspace can have several customers or subscriptions over time |
   | workspace → CRM company | `workspace_id` field on the CRM company | Fallback: email-domain match, flagged as lower confidence |
   | user → CRM contact | Email, in the restricted PII model only | Never exposed in Gold |

   In production the links are kept **with history** (`valid_from` / `valid_to`), because mappings change: a Stripe customer is re-created, CRM companies are merged. The prototype keeps history for plans, flags and devices, and uses the current Stripe and CRM link.

   A missing link is visible where we can see it: no CRM match gives company size `unknown`. **The exception is Stripe:** if a paying customer has no `workspace_id`, nothing on the workspace side shows it, so that workspace reads as `pay_as_you_go`. Only the unmapped-customers test catches it, which is why that test alerts RevOps directly.

#### Why step 1 doesn't affect our three metrics, but step 2 does

- **WAU, the funnel and feature adoption all start at signup.** By then `identify` has run, so every event they count already carries `user_id`. Server-side events always carry it. Anonymous stitching only adds **pre-signup** events, which none of the three metrics count. A broken cookie or a cross-domain jump therefore changes none of the numbers.
- The funnel's signup step comes from the production DB (CDC), not from events, so it doesn't depend on the browser at all.
- Anonymous stitching **does** matter for marketing questions: signup source / UTM attribution, and visit → signup conversion. Those are outside these three metrics, but the identity map exists for them.
- **What these metrics do depend on is step 2:** the event's `workspace_id`, and the workspace → Stripe link (paid step) and workspace → CRM link (slices). The rest of this section and §6.5 cover those.

**Attributing activity to a workspace** is the part that matters here:

- **Instrumentation requirement:** every product event carries `workspace_id`. It is set once per session by the SDK wrapper (a `group(workspace_id)` call plus a global property), and passed explicitly in server-side events. The tracking plan makes it required.
- `user_id` → workspace is **not** inferred from membership. One user acts in several workspaces, so membership can't say *which* one an action belongs to; the event's own `workspace_id` can.
- **Backstop:** content tables from CDC (`automations`, `apps`, `documents`, `tables`) carry `workspace_id` and `created_by`. They are used to reconcile creation events and to fill gaps if an event lacks `workspace_id`.
- **Internal and test** users and workspaces (company email domain, `is_internal` flag) are excluded from every metric.

### 5.2 Weekly Active Users (WAU)

- **Definition:** distinct signed-in users who performed at least one **qualifying active event**.
- **Grain caveat:** a user active in two workspaces counts **once** in company-wide WAU but **once per workspace** when sliced by workspace. Slices therefore add up to more than the total, by design. The agent states this whenever it answers WAU sliced by workspace attributes.
- **Dimensions:** week, workspace plan (Stripe, as of that week), company segment (CRM), signup cohort.

**What counts as "active".** Meaningful, user-initiated product actions, for example:

- sending a message to the Hops agent
- creating or editing a document, table, app or automation
- running an automation manually
- adding a connection or a skill

These do **not** count:

- passive events (`page`, `login`, `app_opened`, viewing settings)
- system-initiated events, e.g. **scheduled automation runs**. They show the product delivering value, but they aren't a person being active. They are a candidate signal for *workspace health*, to discuss with Product.
- bots, internal users and test users

The final list is a Product decision (Q4).

**Where the classification lives: a dbt seed, owned by Product.**

- **Business logic stays in one platform.** The tracking plan describes *what an event is* (name, properties, types). *What it means for the business* ("counts as active") lives only in dbt. Splitting the two keeps the tracking plan a collection contract, and keeps every business rule in the same repo, review flow and lineage as the metrics that use it.
- **Where:** a seed, `event_catalogue.csv`, one row per event:

  | `event_key` | `is_active_action` | `is_key_action` | `feature_key` | `description` |
  |---|---|---|---|---|
  | `document_created` | true | true | documents | User created a document |
  | `automation_run_manual` | true | false | automations | User ran an automation manually |
  | `automation_run_scheduled` | false | false | | System-initiated: scheduled run |
  | `login` | false | false | | Passive: signed in |

  The Silver **atomic product events model** joins it once and materializes `is_active_action`, `is_key_action` and `feature_key`. WAU, the funnel and feature adoption all read those columns, and nothing downstream re-implements the rule.
- **Why a seed and not a list inside the SQL:**
  - **Product can own it.** A PM edits a CSV, or asks an AI assistant to ("count `skill_used` as active"), which opens a PR. Nobody has to read or edit a SQL model. CODEOWNERS on the seed file makes Product the required reviewer.
  - **No drift.** The classification is a table, so the semantic layer, the agents, docs and catalog tools read the same rows. A list hidden inside a `.sql` body can't be parsed by any of them, so it would end up copied into YAML descriptions and drift.
  - **Any model can reuse it** with a join, so no macro is needed later.
- **Property conditions:** when a property changes the meaning (manual vs scheduled automation run), the events model derives an `event_key` from it, and the seed lists that key. The seed holds the decisions; the model only computes the key.
- **Explainable to agents and people.** The `description` column answers "what counts as active?" directly, and agents can query the seed.
- **Tests:**
  - an event in the stream that is **not in the seed** raises a warn-level test, forcing a decision instead of a silent default
  - unique `event_key`, non-null `is_active_action`, and every `feature_key` exists in the feature catalogue (§5.4)
- **Changing the definition restates history.** A seed change is followed by a full refresh of everything downstream (`dbt build --full-refresh --select event_catalogue+`), so the new classification applies to all past weeks and trends stay comparable. This is a deliberate step in the PR: a normal incremental run would only reclassify the last few days. The change is visible in git, and the agent can cite it.

### 5.3 Signup → first key action → paid funnel

- **Grain: the workspace.** "Paid" is a workspace attribute (plan, credits and billing belong to the workspace).
- **Cohort:** workspaces created by a new self-serve signup, grouped by signup week. Invited members joining an existing workspace don't create a new funnel entry, so one paying workspace is never counted several times.
- **Step 1, signup:** the new user's signup, which creates the workspace. The production DB (CDC) `users` / `workspaces` creation timestamps are the source of truth; the `user_signed_up` event is only used to cross-check.
- **Step 2, first key action (the "aha" moment):** the first value-creating action in the workspace, by any member, **within 7 days** of signup. Candidate definitions:
  - first **automation** created
  - first **app** created
  - first **document or table** created

  **The final definition must be agreed with the Product team (Q4).** The design doesn't depend on that choice; it guarantees the data exists to compute any of them:
  - creation events (`automation_created`, `app_created`, `document_created`, `table_created`) carry `user_id`, `workspace_id`, object id and `creation_source` (blank / template / AI-generated)
  - CDC content tables give the same facts from the source of truth, *retroactively*

  So the candidates can be **back-tested before choosing**: for each candidate, compare 30-day paid conversion and week-4 retention of workspaces that did it within 7 days versus those that didn't. Product picks with evidence, and a later change only restates history (§5.2).
- **Step 3, paid:** the workspace's first **paid Stripe invoice** (amount > 0) **within 30 days** of signup. Stripe is the source of truth; product `checkout_*` events are not. Whether a one-off credit purchase counts as "paid" or only a plan subscription does is Q7.
- **Ordering:** steps must happen in order; a step outside its window doesn't count. The cost of this rule: a workspace that **pays before its key action, or without one, is not counted as paid**. So signup → paid is a funnel rate, not total new customers, and the metric description says so. A test lists the excluded workspaces, so the rule can't hide revenue unnoticed.
- **Immaturity:** cohorts younger than their window are flagged "not yet mature", so agents don't report artificially low conversion.

### 5.4 Feature adoption (third metric)

*Of the workspaces that could use a feature, how many actually used it, and who are they?*

- **Why this instead of retention:** retention is the same activity signal as WAU, seen over time. Feature adoption answers a different PM question ("is what we shipped being used, and by whom?"). It also needs the joins Amplitude couldn't do: flag state (production DB), plan entitlement (Stripe) and company profile (CRM). Workspace retention can still be read from the same weekly workspace-activity model without extra modeling.
- **Grain: workspace × feature × week.** A user-level variant (share of a workspace's active members using the feature) shows breadth inside an account.
- **Feature catalogue:** the `feature_key` column of the same `event_catalogue` seed says which events mean "used it", and a second seed, `feature_catalogue.csv`, lists each feature with the flag that gates it (empty = available to all). Same owner and flow as the active-event classification (§5.2). Examples, taken from the app's surface:

  | `feature_key` | Usage events |
  |---|---|
  | `documents` | `document_created`, `document_edited` |
  | `automations` | `automation_created`, `automation_run_manual` |
  | `apps` | `app_created`, `app_used` |
  | `tables` | `table_created`, `table_edited` |
  | `connections` | `connection_added` |
  | `skills` | `skill_created`, `skill_used` |

- **Eligible in week W:** the workspace was active in W (§5.2) **and** had access to the feature. Access means the flag was on (from flag configuration history, §4.3), or the feature is generally available and included in the workspace's plan (Stripe). A flag that was on for any part of the week counts, so the week a rollout starts reads low: some workspaces had access for only a few days.
- **Adopted in week W:** at least one usage event for the feature by any member, inside that workspace (by the event's `workspace_id`).
- **Adoption rate** = adopted ÷ eligible. Companion measures:
  - **time to first use** after access was granted
  - **depth:** the number of the last 4 weeks in which it was used
- **Not in the prototype:** the plan-entitlement condition (no synthetic feature is plan-gated), time to first use, depth, and the rollout-cohort and member-count slices.
- **Slices:**
  - rollout cohort or flag variant
  - plan (Stripe)
  - company size (CRM)
  - member count (CDC)
- **Why "eligible" and not "all workspaces":** during a rollout only some workspaces can see the feature. Dividing by all workspaces would make every partial rollout look like a failure. This is exactly where flag configuration history is needed.

### 5.5 How we check the numbers are right

| Check | Type | Rule | In the prototype |
|---|---|---|---|
| Signups and new workspaces vs production DB | Reconciliation | Exact match per day | By design: signups are read from the DB |
| Paid conversions vs Stripe invoices | Reconciliation | Exact match per day | By design: paid is read from Stripe |
| Creation events vs CDC content tables | Reconciliation | Event counts per object type within ±1% of the DB (the gap is lost events) | ✅ |
| Event counts in Silver vs Raw | Completeness | Every `message_id` in Raw is in Silver, exactly once | ✅ |
| Events with `workspace_id` | Coverage | ≥ 99.5% of active events; no day in the last week below 98% | ✅ |
| Attribution edge cases (user in two workspaces, shared device, redelivered copy, missing workspace) | dbt unit tests | Fixed fixtures with expected outputs | ✅ |
| Funnel order and windows (paid before the key action, late key action, credits only) | dbt unit test + logic test | Fixed fixtures; every step inside its window | ✅ |
| Plans and flags | Logic test | At most one plan, and one state per flag, at any time | ✅ |
| Usage without access | Logic test | 0 workspaces using a feature whose flag was off all week (> 0 means a flag leak or missing flag history) | ✅ |
| **Ground truth** | Synthetic | The data generator records the true values it simulated, and the metrics must reproduce them | ✅ |
| **Parallel run vs Amplitude** | Migration | See §8 | Needs real data |

**What the ground truth proves, and what it doesn't.** It proves the pipeline: deduplication, late data, joins and windows don't lose or invent anything. It doesn't prove that the *definitions* are right, because the same rules are written on both sides. Only Product's sign-off (Q4) and the parallel run can do that.

---

## 6. Ongoing ownership

### 6.1 Who owns what

| Area | Owner |
|---|---|
| Instrumenting events against the tracking plan (including `workspace_id`) | Product / frontend engineering |
| Tracking plan, ingestion checks, dbt models, metric definitions, the agents' MCP server, review of agent-proposed changes | Analytics engineering |
| Definition of "active" and "key action" | Product, approved through a PR |
| GTM destination mappings, campaign logic | RevOps / GTM |
| Production DB replication into BigQuery | Platform |
| Stripe and CRM data, including `workspace_id` on every Stripe customer | RevOps / Finance |
| GCP resources (phase 2 collector, if built) | Platform, with analytics engineering on call for data issues |

**Ownership is written in code, so it can be enforced.** In the prototype:

- [`CODEOWNERS`](.github/CODEOWNERS) makes Product a required reviewer on the event and feature seeds and on the metric definitions.
- Every dbt model belongs to a group with an owner ([`_groups.yml`](prototype/dbt/models/_groups.yml)). Every source, metric and monitoring test names its own.
- Alerts go to that owner, and agents return the metric's owner with each answer.

### 6.2 Data quality and monitoring

**Freshness, per source.** Each source has its own expected latency, and thresholds follow it:

| Source | Expected latency | Controlled by |
|---|---|---|
| RudderStack events | 5–30 minutes | RudderStack warehouse sync interval, which depends on the plan |
| Production DB (CDC) | Minutes to hours | BigQuery `max_staleness` on the CDC tables. Lower staleness means fresher data at higher cost; the setting is a deliberate cost / freshness trade-off. |
| Stripe / CRM (ELT) | The connector's sync schedule | ELT tool |

- dbt source-freshness thresholds are set **per source relative to its expected latency**, not one global number.
- **A metric's freshness is its stalest input.** WAU (events only) is minutes behind; the paid step of the funnel is as fresh as Stripe. Agents report this "data as of" in each answer.

**Other monitoring:**

- **Volume anomalies:** daily count per event compared with the same weekday over the last 4 weeks. Alert on ±50% for high-volume events, and on any regular event dropping to zero. Production can run it hourly.
- **Schema violations:** RudderStack Tracking Plan violations (propagated to `context`) are counted per event per day, with an alert on new violation types.
- **dbt tests:** `unique` / `not_null` on `event_id`, relationships (event → workspace), accepted values, and model contracts on Gold.
- **Attribution health:**
  - % of events carrying `workspace_id`
  - % of `workspace_id`s not yet present in the CDC workspaces table (late-arriving dimension)
  - creation events vs CDC content rows

  Alert on step changes, which usually mean an SDK or instrumentation problem.
- **Metric guardrails:** alert when WAU or signups move more than 30% week over week (a starting point, to tune on real history). Usually that is a pipeline bug, not reality.
- **Unclassified events:** a new event that isn't marked active or inactive raises a warning (§5.2).
- **All alerts go to a single Slack channel, each addressed to a named owner.** An alert carries four things: who can fix it, the failing rows, which metrics are affected, and the next step.
- **Block or warn?** A test blocks the build only when the model would be wrong for everyone (a duplicate key, a broken contract). A problem in one input only warns: missing `workspace_id` must not hold back WAU, which doesn't use it.

**In the prototype:** freshness, event volume, metric guardrails, duplicate rate, `workspace_id` coverage, unclassified events and unmapped Stripe customers are dbt models and tests ([`models/monitoring`](prototype/dbt/models/monitoring), [`tests/monitoring`](prototype/dbt/tests/monitoring)), and [`send_alerts.py`](prototype/monitoring/send_alerts.py) turns the results into addressed messages. [`drill.py`](prototype/monitoring/drill.py) proves it: it renames an event, drops `workspace_id` and stalls Stripe on a copy of the data, and checks that each one raises an alert. Tracking Plan violations need RudderStack, so they aren't built.

### 6.3 Schema and event changes

- The tracking plan is YAML in git: the single source for RudderStack Tracking Plans and generated SDK types. It describes events only; business meaning lives in dbt. A change is a PR reviewed by analytics engineering.
- **Additive changes** (new event, new optional property) need no full refresh, but they are not free:
  - **Code.** A new event shows up in `tracks` and in the events model with no change. RudderStack also creates a Raw table for it; only if we need its own properties does that table have to be added to the Bronze model. A new property on an existing event reaches Silver only once it is added to the model (`on_schema_change: append_new_columns`). Older rows stay NULL, which is correct, because the property didn't exist yet.
  - **Classification.** Every new event needs a row in the `event_catalogue` seed (§5.2). CI on the tracking-plan PR checks that the seed row exists, so the classification usually ships before the first event arrives. Events that land before the seed row is merged are stored as unclassified. If the seed row lands within the 3-day incremental lookback, the next run fixes them. Otherwise a **bounded backfill** rebuilds the events model and the incremental Gold models from the event's first day only.
  - **Reclassifying an existing event** (active ↔ inactive) is not additive: it restates history, so the events model and every Gold model downstream are fully rebuilt. That's intended, because the definition changed. It's rare, and at §7 volumes it costs a few dollars.
- **Breaking changes** (rename, type change) use a new event or property name. Staging maps old and new names to one field during the overlap; the old name is deprecated with a date.
- Gold models have **dbt contracts**, so a breaking column change fails CI instead of silently feeding agents NULLs.
- New events reach agents only once someone adds them to a Gold model or metric, which is a deliberate step (or an agent's request, §2.3).

### 6.4 Sensitive data

- PII (email, name, IP) appears in `identifies` and CDC tables. It stays in Raw, Bronze (both closed to agents) and a restricted Silver PII model. **Gold carries IDs and non-sensitive attributes only.**
- Agents read only the semantic layer and Gold. This holds at two levels: their tools accept no SQL (§2.3), and in BigQuery their service account has no grant below Gold (A6). The second is the real control; the first alone would depend on our code having no holes.
- PII columns are tagged in Bronze, and a test fails if a tagged column name appears in Gold.
- Access control (column masking, per-agent service accounts, query limits, audit) is assumed to be enforced in BigQuery (A6). In production the controls are declared in dbt next to the models they protect, so they are reviewed like code and re-applied on every build.
- **Erasure requests** delete the user's PII and identity links. Events keep a `user_id` that no longer points to anyone, so event history isn't rewritten and past metrics don't change. Whether that is sufficient is a legal decision (Q10).

### 6.5 Main failure risks

| Risk | Impact | Detection | Mitigation |
|---|---|---|---|
| A frontend deploy breaks or renames an event | WAU / funnel silently drops | Volume anomaly, Tracking Plan violations | Tracking plan in CI, generated types |
| Events missing `workspace_id` | Feature adoption and the funnel undercount | Coverage test (≥ 99.5%) | Required property in the tracking plan; CDC content backstop |
| Duplicate events (at-least-once delivery, replays) | Inflated counts | Duplicate rate on `message_id`; uniqueness test on Silver | Deduplicate in Silver, across days (see below) |
| Late or out-of-order events | Recent weeks undercounted | Freshness, late-arrival rate | Each incremental run rebuilds the last 3 days (see below) |
| **CDC lag or ELT (Stripe / CRM) sync gap** | Only metrics that *join* the stale source are affected | Per-source freshness (§6.2), Stripe reconciliation | See below |
| Stripe customer not mapped to a workspace | Paid conversions lost, and the workspace reads as `pay_as_you_go` | Test: Stripe customers without `workspace_id` | Require `workspace_id` in Stripe customer metadata |
| Metric drift (someone redefines WAU elsewhere) | Conflicting answers | Agents and BI only read the semantic layer | Single definition in code |
| Agent answers outside governed sources | Plausible wrong numbers | Audit of agent queries (A6): any KPI not computed through the semantic layer | KPIs only from the semantic layer; agents have no access below Gold; otherwise refuse and file a request (§2.3) |
| An agent is talked into a harmful query (prompt injection) | PII exposed or data changed | Audit of agent queries (A6) | No SQL in any tool, structured filters, read-only access, no grant below Gold |
| Query cost blow-up | Budget | Daily query cost per workload, from BigQuery's job history | Per-workload limits (A14), so one expensive query can't consume everyone's budget. Partitioned and clustered tables keep normal queries small |

**How late events and late duplicates are handled.** A second copy of an event can arrive a day or two after the first, so deduplicating only the newly loaded rows would miss it.

- **Rebuild whole days, don't match rows.** The Silver events table is partitioned by event date and clustered by event type (`event_key`), so a query for a few event types, such as the funnel's key actions, reads only part of each day. Each run deletes and re-inserts every day from 3 days before the last processed load, reading all copies of those days' events from Raw and deduplicating them together.
- **Why not `merge`.** A keyed merge joins new rows to the existing table on `message_id`, and without a partition filter it scans the whole table. On Editions that join is paid for in slot time, and it grows with history. Replacing partitions needs no key join. dbt calls this `insert_overwrite` on BigQuery, where `delete+insert` isn't available.
- **What we give up.** Every run reprocesses about 4 days, even if only a few rows are late. An event that *first* arrives more than 3 days late is missed; a completeness test catches it, and that day is backfilled. A very late duplicate is harmless, because its day is no longer rebuilt.

**How a stale source affects metrics:**

- **Separate models isolate staleness.** Workspace attribution comes from each event's own `workspace_id`, not from a CDC join, so WAU and workspace activity stay correct and fresh while CDC or Stripe lag. A stale source doesn't break or block models that don't read it, and dbt can rebuild selectively (`source_status:fresher+`).
- **Isolation stops at joins.** Models that join the stale source *are* affected: the paid step (Stripe), plan and company-size slices (Stripe / CRM), and a brand-new workspace not yet in the CDC table.
- **Mitigations for those joins:**
  - **left joins with an explicit `unknown` bucket**, never inner joins that silently drop rows (the unmapped Stripe customer in §5.1 is the one case a bucket can't show)
  - a signup cohort counts as complete only once **both** events and Stripe have passed its 30 days, so stale billing data can't make a cohort look finished
  - an incremental **lookback window**, so rows attach once the source catches up
  - agents report the stalest input's freshness with the answer

---

## 7. Estimates

The assignment asks for estimates wherever information is missing, with the working shown. These figures drive the cost case for retiring Amplitude and are replaced by real numbers from Q3.

| Quantity | Estimate | How we got there |
|---|---|---|
| Monthly active users | ~30k | Assumed scale of a growth-stage B2B SaaS |
| Product events / month | ~100M | 30k MAU × ~15 active days × ~80 UI events/day ≈ 36M, then ×2–3 for backend and AI-agent events |
| Amplitude cost | ~$60–120k/yr | Order of magnitude only. Amplitude prices on event volume, and ~100M events/mo means a custom Growth / Enterprise contract with no public price. It could be well above this range. To be replaced with the actual contract (Q3). |
| BigQuery compute (Enterprise edition, A14) | ~$500/mo; cap ~$4.4k/mo | Billed per slot-hour (a slot is a unit of compute), ~$0.06 list price. dbt: hourly runs of ~5 min at 50 slots ≈ 3,000 slot-hours ≈ $180. Agents and BI: ~25 slots on average over ~220 business hours ≈ 5,500 slot-hours ≈ $330. The cap is two workloads × 50 slots running nonstop all month (100 × 730 h × $0.06). Replaced by measured usage during the parallel run |

**Net on the bill:** roughly $60–120k/yr of Amplitude licence against ~$6k/yr of BigQuery compute.

**The real trade-off is labour.** We swap a licence for our own engineers' time: building the models and metrics, running the migration, then owning new events, metric requests and alerts. We don't put a number on it, because it depends on team size, salaries and how much instrumentation is missing today, and we know none of these. So the licence saving is **not** the net saving.

**Cost is therefore not the main reason to do this.** The reason is what Amplitude can't do well: join product data with billing, CRM and flags, and give agents one governed definition per metric.

**Not included:** RudderStack (paid either way in phase 1), the dbt platform fee if we use its APIs (§2.3), LLM usage by the agents, a BI tool, and one overlapping Amplitude period during the parallel run.

---

## 8. Checks before committing

1. **Parallel run and reconciliation (4–6 weeks)** with Amplitude still running:
   - Compare **event counts per event type per day** first. Amplitude's export API filters by *upload* time, so align on event time, and deduplicate on `uuid`.
   - Then compare **user counts** after applying Amplitude's exported **Merged User table**. Amplitude merges identities at query time, and ships the mapping as a separate table in its export, so it has to be joined. Amplitude's docs put the average DAU difference from skipping this step at ~5%, more on web.
   - **Acceptance:** event counts within ±2%; WAU within ±5% with the gaps explained; funnel step counts within ±5%. These tolerances are our choice, to agree with Product. Gaps that aren't explained block cutover.
2. **The answers to Q1, Q2 and Q9.** If behavioral syncs or other Amplitude products beyond Experiment are in use, the scope or the timeline changes before cutover. Confirm that session replay is fully covered by Datadog RUM. If feature flags are served by Amplitude, the flag migration (§4.3) is a hard prerequisite: switching Amplitude off would otherwise change product behavior.
3. **The assumptions the metrics stand on**, each with one query on real data:
   - A8: share of product events that carry `workspace_id` today. Below ~95%, instrumentation comes before any metric work.
   - A9: share of paying Stripe customers that map to a workspace
   - A13: does flag-change history exist, and from what date
4. **Who would miss Amplitude.** From its usage data: which charts were opened in the last 90 days, by whom, and how many are covered by the governed metrics. If PMs rely on free-form exploration every week, the UI decision (§2.2) moves ahead of cutover.
5. **Definitions signed off** (Q4, Q7), with the key-action candidates back-tested (§5.3).
6. **Historical data:** export Amplitude raw history (BigQuery destination or the Export API) before the contract ends. It is for continuity only, not re-modeled.

---

## 9. Prototype

**Stack:** DuckDB + dbt-core + MetricFlow + a small Python MCP server, all local. The SQL is written for DuckDB. The prototype demonstrates the logic (definitions, identity, deduplication, reconciliation), not BigQuery syntax, cost or performance. How to run it and the file map are in [prototype/README.md](prototype/README.md).

| Step | Contents |
|---|---|
| Raw tables | 28 tables in 4 schemas, shaped like what each loader actually lands: RudderStack `tracks` / `identifies` / `groups` / `pages` + per-event tables; append-only CDC for `users`, `workspaces`, `memberships`, content objects and feature flags; Stripe `customers` / `subscriptions` / `invoices`; CRM `companies` ([raw/RAW_TABLES.md](prototype/raw/RAW_TABLES.md)) |
| Synthetic data | 60 days (Mon 12 Oct to Thu 10 Dec 2026) on top of a pre-existing customer base, from a deterministic simulation (`data/generate.py`, seed 42): ~1,500 workspaces, ~2,870 users, ~225k track events, ~68k page views. Includes anonymous pre-signup visits (some on an orphaned cookie or a second device), invited members, multi-workspace users, ~1% duplicate deliveries (about a third of them 1–2 days after the first copy), ~2% late loads, ~0.5% events missing `workspace_id`, a flag rollout in two waves, scheduled (system) automation runs, internal users, and Stripe customers missing their workspace mapping |
| Models | Bronze: 13 views, one per source table, with same-shaped tables sharing one (typing, CDC current state). Silver: identity map, flag access history, plan history, and `product_events`, which is incremental (delete + insert by event date), deduplicates, and takes `is_active_action`, `is_key_action` and `feature_key` from the `event_catalogue` seed. Gold: `dim_workspaces`, `fct_user_activity_daily`, `fct_signup_funnel`, `fct_feature_adoption_weekly`, with enforced contracts. Monitoring: freshness, event volume, guardrails. MetricFlow: 11 metrics with owners, sources and definitions |
| Agent | MCP server (`mcp/metrics_server.py`, registered in `.mcp.json`): `list_metrics`, `get_dimensions`, `query_metrics`, `request_new_metric` (§2.3). Unknown metrics and SQL in filters are refused. Each answer returns the definition, owner, stalest source and caveats |
| Charts | `charts/metrics.html`: WAU, the funnel (pooled mature cohorts and conversion by cohort week) and feature adoption (skills against the other features, with the rollout wave marked), built by `charts/build_charts.py` from the same MetricFlow metrics the agents query |
| Alerts | `monitoring/send_alerts.py` addresses each failed check to its owner; `monitoring/drill.py` breaks a copy of the data and checks that the alerts fire (§6.2) |
| Validation | 65 dbt data tests, 4 unit tests (§5.5), and reconciliation against ground truth computed by the generator from its own state, not from the raw tables. `data/replay_incremental.py` loads the data day by day, late duplicates included, and confirms the incremental events table is identical to a full rebuild |
| **Not built** | Lookups on Gold ("which workspaces …"), retention and cohort metrics, the restricted PII model, BigQuery access control, Reverse ETL, posting alerts to Slack, the review flow behind `request_new_metric` |

**Results.** The models match the ground truth exactly for WAU (every week) and the funnel (every cohort, every step). Feature adoption is 0–3 workspaces lower in some weeks. That gap is expected: an edit or usage event that arrived without `workspace_id` cannot be attributed (creation events are backfilled from CDC). The test allows 1% under, never over. The warning on 2 unmapped Stripe customers is intended: it is the signal Finance would act on.

| Question | Answer from the agent (complete periods) |
|---|---|
| WAU | 943 (week of 12 Oct) → 1,535 (week of 30 Nov); the week of 7 Dec is flagged partial |
| Signup → key action (7d) → paid (30d) | Mature cohorts (12 Oct – 2 Nov): 45–55% reach the key action, 17–30% of those pay, 9–15% of signups pay. Later cohorts are flagged immature |
| Feature adoption (skills) | 62–68% of eligible workspaces before the second rollout wave. Adoption drops to 53% in the wave's first week (many newly eligible workspaces haven't tried it yet), then recovers to 61–63% |
