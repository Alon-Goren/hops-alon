# Retiring Amplitude: design overview

The short version. Details and reasoning are in the [full design](DESIGN.md) (§ numbers below point there). To run the prototype, see its [README](prototype/README.md).

## Proposal

**Make BigQuery the one place where product, billing, CRM and app data meet, and define every metric once on top of it.** People and AI agents read the same definitions. RudderStack keeps collecting events. Amplitude is switched off after a parallel run shows we can explain the differences.

The main reason is not cost. Amplitude keeps product events away from the rest of our data, and agents can't give reliable answers from definitions hidden inside charts.

## What changes

| Capability | Today | Decision |
|---|---|---|
| Event collection, loading to the warehouse, real-time sends to marketing tools | RudderStack | **Keep** |
| Funnels, retention, cohorts, metric definitions | Amplitude | **Replace** with dbt models and a semantic layer |
| Matching anonymous and signed-in users | Amplitude | **Replace** with an identity map in dbt |
| Event naming and rules | Amplitude (assumed) | **Replace** with a tracking plan in git |
| A/B tests and feature flags | Amplitude Experiment (to confirm) | **Replace before cutover**, if used: the product depends on it at runtime |
| Free-form chart building; Amplitude's own copy of events | Amplitude | **Retire** |
| Joining product data with billing, CRM and flags | Nobody | **New** |

## Architecture

```mermaid
flowchart LR
  P[Product apps] --> RS[RudderStack]
  O[Production DB · Stripe · CRM] --> CDC[CDC / ELT]
  RS --> RAW
  CDC --> RAW
  subgraph BQ[BigQuery + dbt]
    RAW[Raw<br/>as landed] --> BRZ[Bronze<br/>clean, typed] --> SIL[Silver<br/>deduplicated, joined] --> GOLD[Gold<br/>business tables] --> SEM[Metrics<br/>defined once]
  end
  SEM --> AG[AI agents]
  SEM --> BI[Dashboards]
  RS -->|real time| GTM[Marketing tools]
```

**How people and agents get reliable answers (§2.3):**

- Agents choose a metric, dimensions and filters. They never write SQL.
- Every answer comes with its definition, owner, data freshness and caveats.
- If no metric fits, the agent says so and files a request. It doesn't guess.
- A change to a definition is a pull request that its owner approves.

## Alternatives

| Option | Why not, or why |
|---|---|
| Another managed analytics tool | Same problem: events sit in a vendor's store, away from our data |
| Self-hosted analytics tool | We'd run its infrastructure, and it still has its own event store |
| Bought tool on top of BigQuery | Good UI, but a second place to define metrics. Can be added on Gold later |
| **BigQuery + dbt + semantic layer** | **Chosen.** Joins anything, metrics are reviewed like code, and BigQuery is managed |

**What we give up:** point-and-click exploration, and the speed of creating a new cohort in seconds. **What we take on:** owning the funnel logic and its tests.

**Who runs it:** analytics engineering owns models, metrics and agent access. Google runs the infrastructure.

**RudderStack stays for now.** Replacing it at the same time would double the risk. We revisit if the renewal costs more than running our own collector, and few real-time destinations are left (§4.2).

## Three metrics, end to end

| Metric | Definition | Prototype answer |
|---|---|---|
| **Weekly active users** | Signed-in, non-internal users with at least one meaningful action in the week: agent messages, creating or editing content, running an automation by hand. Not logins, page views or scheduled runs | 1,535 (week of 30 Nov) |
| **Signup → key action → paid** | Per workspace, because the workspace pays. First document, table, app or automation within 7 days, then first paid Stripe invoice within 30 days of signup, in that order | 462 → 233 → 52 (4 complete cohorts) |
| **Feature adoption** (our choice) | Of the active workspaces that had access to a feature that week, the share that used it. Needs flag, billing and CRM data, which Amplitude couldn't join | Skills: 68% → 53% → 63% around the second rollout wave |

**Anonymous and signed-in users.** RudderStack records which browser became which user at sign-in. dbt uses that to credit earlier anonymous visits to the first user on that browser, and never merges two known users. None of the three metrics depends on this, because they all start at signup. It matters for marketing attribution (§5.1).

**What counts as active, or as a key action,** is a small CSV that Product owns and approves.

**How we check the numbers (§5.5):**

- The prototype's data generator records the true answers, and the models reproduce them. Feature adoption runs up to 3 workspaces low in some weeks, because a few events arrive without a workspace.
- Unit tests cover edge cases, such as a user in two workspaces or a payment before the key action.
- Production has no true answers. There we reconcile with the production DB and Stripe, and run in parallel with Amplitude.

## Ongoing ownership

| Topic | Approach |
|---|---|
| **Owners** | Product: what metrics mean. Engineering: events. RevOps: Stripe and CRM mapping. Analytics engineering: models and tests. Written in code, so reviews and alerts go to the right team |
| **Monitoring** | Late sources, unusual event volume, missing workspace, duplicates, unclassified events. Each alert names the owner, the affected metrics and the next step |
| **Event and schema changes** | Tracking plan in git. New events need a classification. Breaking a Gold table's columns fails the build |
| **Sensitive data** | Personal data stays below Gold. Agents have no access there, enforced in BigQuery (assumed, not built) |

**Main risks, and how we'd notice:**

| Risk | Detection |
|---|---|
| A release renames or drops an event | Volume alert, unclassified-event alert |
| Events arrive without a workspace | Coverage test (at least 99.5%) |
| Stripe or CRM stops syncing | Freshness alert. Agents quote the older date |
| A paying customer isn't linked to a workspace | Test on Stripe customers. Otherwise they look like a pay-as-you-go workspace |
| An agent gives a confident wrong answer | Governed metrics only, and an audit of agent queries |

## Cost

| Item | Estimate | Basis |
|---|---|---|
| Event volume | ~100M / month | 30k users × 15 active days × 80 events ≈ 36M, × 2–3 for backend and agent events |
| Amplitude | ~$60–120k / year | Order of magnitude for that volume. Needs the real contract |
| BigQuery compute | ~$6k / year | ~8,500 slot-hours a month × $0.06 |

**The trade-off is labour:** we swap a licence for our own engineers' time to build, migrate and maintain this. The licence saving is not the net saving. The dbt platform, LLM usage and a BI tool are also not included (§7).

## Assumptions and questions

**We assume** RudderStack already loads raw events into BigQuery, events can carry a workspace ID, Stripe customers can be linked to workspaces, and nobody needs these metrics in real time.

**We need to know** (all 10 questions are in §1):

1. Which Amplitude products are in use beyond analytics, especially Experiment?
2. Which RudderStack destinations are active?
3. What are the real volumes and contract values?
4. Who signs off on "active", "key action" and "paid"?
5. Where do agents live: Slack, Claude, an internal platform?

## Checks before committing

1. **Run in parallel with Amplitude for 4–6 weeks.** Event counts within 2%, weekly active users and funnel steps within 5%. Differences we can't explain block the cutover.
2. **Test the assumptions on real data:** the share of events with a workspace ID, the share of Stripe customers linked, and whether flag history exists.
3. **See who would miss Amplitude:** which charts were opened in the last 90 days, and by whom. If Product depends on free exploration, choose a UI before cutover.
4. **Get definitions signed off,** and export Amplitude's history before the contract ends.

## What the prototype doesn't show

It runs on DuckDB, so it proves the logic, not BigQuery's cost or speed. Not built: "which accounts…" lookups, retention and cohorts, BigQuery access control, and posting alerts to Slack.
