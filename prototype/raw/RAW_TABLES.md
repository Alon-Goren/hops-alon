# Raw tables: design

The raw layer imitates what each real ingestion tool would land in BigQuery, so the dbt models deal with the same shapes, quirks and duplicates they would meet in production. DuckDB schemas stand in for BigQuery datasets. [`ddl.sql`](ddl.sql) creates every table.

| Schema (BigQuery dataset) | Lands from | Write pattern | Notes |
|---|---|---|---|
| `raw_rudderstack` | RudderStack warehouse destination | Append-only, at-least-once (duplicates possible) | Mirrors RudderStack's layout: `tracks` + one table per event that has properties + `identifies` / `groups` / `pages` |
| `raw_app_cdc` | Production Postgres via CDC (Datastream, **append-only mode**) | One row **per change** (insert / update / delete) | Append-only mode keeps history, which we need for plan-like and flag-config history. Real Datastream nests metadata in a `datastream_metadata` struct; here it is flattened into `_cdc_*` columns. |
| `raw_stripe` | ELT connector (Fivetran-style) | Current state per object, re-synced | History is derived from object timestamps (`created`, `canceled_at`, …) |
| `raw_crm` | ELT connector (HubSpot) | Current state per object | Only companies are needed for the metrics |

PII columns are marked 🔒. They stay in Raw, Bronze and the restricted Silver PII model, and never reach Gold (DESIGN §6.4).

---

## 1. `raw_rudderstack`

### Columns common to every RudderStack table

| Column | Type | Meaning |
|---|---|---|
| `id` | string | `message_id`. **Dedup key**; at-least-once delivery means the same id can appear twice. |
| `anonymous_id` | string | Device / browser ID set by the SDK |
| `user_id` | string | Set after `identify`; NULL before signup |
| `timestamp` | timestamp | Event time, **corrected** for client clock skew. Used for all metrics. |
| `original_timestamp` | timestamp | Client clock (can be wrong) |
| `sent_at` / `received_at` | timestamp | SDK send time / RudderStack receive time |
| `uuid_ts` | timestamp | Load time into the warehouse. `uuid_ts − timestamp` = lateness. |
| `context_library_name` | string | `rudder-analytics.js` (web) or `rudder-sdk-node` (backend) |
| `context_ip` 🔒 | string | |
| `context_user_agent` | string | |
| `context_page_path` / `context_page_referrer` | string | |
| `context_campaign_source` / `_medium` / `_name` | string | UTMs on web events |
| `context_workspace_id` | string | **Design requirement:** the workspace the action belongs to, set globally by the SDK wrapper; NULL on marketing pages and on the few events where instrumentation missed it |
| `context_flags` | string (JSON) | Optional: `{"flag_key": "variant"}` for flags in active rollout, as one JSON column. For ad-hoc slicing only; no metric reads it (feature adoption uses the flag history from CDC) |

### Tables

| Table | One row per | Extra columns |
|---|---|---|
| `tracks` | `track` call (every event, including those with their own table) | `event`, `event_text` |
| `identifies` | `identify` call (signup, each login on a new device) | `context_traits_email` 🔒, `context_traits_name` 🔒 |
| `groups` | `group` call (user enters a workspace / switches) | `group_id` (= workspace_id) |
| `pages` | page view (marketing site and app) | `name`, `path`, `url`, `referrer`, `search`, `title` |
| `user_signed_up` | signup (server-side) | `signup_method` (`google`, `email`) |
| `workspace_created` | workspace creation (server-side) | `workspace_name` |
| `member_invited` | invite sent | `invitee_role` |
| `document_created` / `table_created` / `app_created` / `automation_created` | object creation | `object_id`, `creation_source` (`blank`, `template`, `ai`) |
| `automation_run` | automation execution | `automation_id`, `trigger` (`manual`, `scheduled`) |
| `connection_added` | connector added | `connector_name` |
| `skill_created` | skill created | `skill_id` |
| `checkout_started` | checkout opened | `plan` |

`users` (latest traits per user) is created by RudderStack but **not used**: it has no history, and the production DB is the source of truth for users.

### Event taxonomy

This list describes the events only. What each event *means* (active, feature) is decided in dbt (DESIGN §5.2).

| Event | Source | Has own table | Notes |
|---|---|---|---|
| `user_signed_up` | backend | ✅ | Cross-check only; signup truth = CDC |
| `workspace_created` | backend | ✅ | |
| `member_invited` | web | ✅ | |
| `login`, `app_opened`, `settings_viewed` | web | — | Passive |
| `agent_message_sent` | web | — | |
| `document_created`, `table_created`, `app_created`, `automation_created` | web | ✅ | |
| `document_edited`, `table_edited`, `app_used` | web | — | |
| `automation_run` | backend | ✅ | `trigger = scheduled` is system-initiated, so it is not "active" |
| `connection_added` | web | ✅ | |
| `skill_created` | web | ✅ | |
| `skill_used` | web | — | |
| `checkout_started` | web | ✅ | Cross-check only; paid truth = Stripe |

---

## 2. `raw_app_cdc`

### CDC metadata on every table

| Column | Type | Meaning |
|---|---|---|
| `_cdc_change_type` | string | `INSERT`, `UPDATE`, `DELETE` |
| `_cdc_source_ts` | timestamp | Commit time in Postgres. **Orders the changes.** |
| `_cdc_uuid` | string | Unique per change row |
| `_cdc_ingested_at` | timestamp | Landed in BigQuery (freshness = now − max of this) |

### Tables

The record columns are the Postgres row after the change.

| Table | Key | Columns | History needed for |
|---|---|---|---|
| `users` | `user_id` | `email` 🔒, `full_name` 🔒, `created_at`, `is_internal` | Signup timestamp; internal exclusion |
| `workspaces` | `workspace_id` | `name`, `created_at`, `created_by_user_id`, `is_internal`, `deleted_at` | Funnel step 1; cohort |
| `memberships` | `membership_id` | `workspace_id`, `user_id`, `role`, `joined_at`, `invited_by_user_id` (NULL = creator), `removed_at` | Self-serve vs invited; member count |
| `documents`, `data_tables`, `apps`, `automations` | `id` | `workspace_id`, `created_by_user_id`, `created_at`, `creation_source`, `deleted_at` | Reconciliation of creation events; aha back-test |
| `feature_flags` | `flag_key` | `description`, `is_experiment`, `created_at`, `archived_at` | Flag catalogue |
| `feature_flag_targets` | (`flag_key`, `workspace_id`) | `variant` (`on` / `off`), `updated_at` | **Who had access and when** (feature-adoption eligibility) |

---

## 3. `raw_stripe`

| Table | Key | Columns |
|---|---|---|
| `customers` | `id` | `email` 🔒, `metadata_workspace_id`, `created`, `_synced_at` |
| `subscriptions` | `id` | `customer_id`, `status` (`active`, `past_due`, `canceled`), `plan` (`pro`, `business`), `amount` (monthly, cents), `currency`, `created`, `canceled_at`, `ended_at`, `_synced_at` |
| `invoices` | `id` | `customer_id`, `subscription_id` (NULL for a credit purchase), `billing_reason` (`subscription_create`, `subscription_cycle`, `manual`), `amount_paid` (cents), `currency`, `status` (`paid`, `open`, `void`), `created`, `paid_at`, `_synced_at` |

**Derived from these in Silver:**

- **Plan as of a date** comes from `subscriptions` (`created` … `ended_at`). Workspaces with no active subscription are `pay_as_you_go`.
- **The funnel's "paid"** is the first `invoices` row with `status = paid` and `amount_paid > 0`. Whether `billing_reason = manual` (a credit top-up) counts is DESIGN Q7; the prototype makes it a dbt var.

---

## 4. `raw_crm`

| Table | Key | Columns |
|---|---|---|
| `companies` | `company_id` | `name`, `domain`, `workspace_id` (custom property, may be NULL), `employee_count`, `industry`, `lifecycle_stage`, `updated_at`, `_synced_at` |

---

## 5. What the synthetic data must contain (step 2)

**Window.** 60 days, from Monday 2026-10-12 to Thursday 2026-12-10. The last week is partial and flagged as such.

**Population.**

- An **existing base**: workspaces and users created before the window. They appear as CDC `INSERT` rows dated before the window, so WAU doesn't start from zero.
- **New self-serve signups** during the window. These form the funnel cohorts.

**Behaviors and data quirks**, each one exercising a specific model or test:

| Behavior / quirk | Exercises |
|---|---|
| Anonymous marketing visits before signup, with UTMs; some on a second device; one cookie expired (orphaned visits) | Identity map, attribution (DESIGN §5.1) |
| Invited members joining existing workspaces | Funnel excludes them; adoption counts them |
| Users in **two workspaces**, switching between them (`group` calls) | Workspace attribution; WAU slice caveat |
| Duplicate `id`s (~1%), about a third of them arriving 1–2 days after the first copy | Dedup across incremental runs |
| Late events (`uuid_ts` hours to days after `timestamp`) | Incremental lookback |
| ~0.5% of product events missing `context_workspace_id` | Coverage test; CDC backstop |
| Scheduled automation runs with no human activity | "Active" excludes system events |
| Template-created documents | Property-condition rule |
| One feature (`skills`) on **partial rollout**: flag on for a subset of workspaces, switched on mid-window for some | Adoption eligibility |
| Paid conversions: plan subscriptions (`pro` / `business`) with monthly invoices; some abandoned checkouts | Funnel paid step |
| Stripe customer with missing `metadata_workspace_id` (on a pre-window workspace) | Unmapped → `unknown` bucket test |
| CRM companies with and without `workspace_id` | Company-size slice + `unknown` |
| Internal users (`@hops.ai`) and an internal workspace | Exclusion |

**Ground truth.** The generator also writes `ground_truth_*` tables, computed from its own simulation state rather than from the raw tables: expected WAU per week, funnel counts per cohort, adoption per feature-week. The models must reproduce them (DESIGN §5.5).

**Scale (actual, seed 42).** ~1,460 workspaces (~870 new signups in the window), ~2,800 users, ~220k `tracks` rows and ~67k page views. That's small enough to run in seconds on DuckDB, and big enough for the edge cases to show up in aggregates. Regenerate with `python prototype/data/generate.py`; the run is deterministic.
