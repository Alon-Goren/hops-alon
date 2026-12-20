-- Raw layer DDL (DuckDB). Schemas stand in for BigQuery datasets.
-- See RAW_TABLES.md for the design and the meaning of each column.

create schema if not exists raw_rudderstack;
create schema if not exists raw_app_cdc;
create schema if not exists raw_stripe;
create schema if not exists raw_crm;

-- ---------------------------------------------------------------------------
-- RudderStack. Every table shares the common columns below.
-- ---------------------------------------------------------------------------

create table if not exists raw_rudderstack.tracks (
    id                       varchar,     -- message_id, dedup key
    anonymous_id             varchar,
    user_id                  varchar,
    "timestamp"              timestamp,   -- corrected event time
    original_timestamp       timestamp,
    sent_at                  timestamp,
    received_at              timestamp,
    uuid_ts                  timestamp,   -- load time
    context_library_name     varchar,
    context_ip               varchar,     -- PII
    context_user_agent       varchar,
    context_page_path        varchar,
    context_page_referrer    varchar,
    context_campaign_source  varchar,
    context_campaign_medium  varchar,
    context_campaign_name    varchar,
    context_workspace_id     varchar,
    context_flags            varchar,     -- JSON {flag_key: variant}
    event                    varchar,
    event_text               varchar
);

-- Common columns only (used as a template for the tables below).
create table if not exists raw_rudderstack._common as
select * exclude (event, event_text) from raw_rudderstack.tracks limit 0;

create table if not exists raw_rudderstack.identifies as
select *, null::varchar as context_traits_email, null::varchar as context_traits_name
from raw_rudderstack._common limit 0;

create table if not exists raw_rudderstack.groups as
select *, null::varchar as group_id from raw_rudderstack._common limit 0;

create table if not exists raw_rudderstack.pages as
select *, null::varchar as name, null::varchar as path, null::varchar as url,
          null::varchar as referrer, null::varchar as search, null::varchar as title
from raw_rudderstack._common limit 0;

-- Per-event tables: common columns + event + event properties.
create table if not exists raw_rudderstack.user_signed_up as
select *, null::varchar as event, null::varchar as signup_method from raw_rudderstack._common limit 0;

create table if not exists raw_rudderstack.workspace_created as
select *, null::varchar as event, null::varchar as workspace_name from raw_rudderstack._common limit 0;

create table if not exists raw_rudderstack.member_invited as
select *, null::varchar as event, null::varchar as invitee_role from raw_rudderstack._common limit 0;

create table if not exists raw_rudderstack.document_created as
select *, null::varchar as event, null::varchar as object_id, null::varchar as creation_source from raw_rudderstack._common limit 0;

create table if not exists raw_rudderstack.table_created as
select * from raw_rudderstack.document_created limit 0;

create table if not exists raw_rudderstack.app_created as
select * from raw_rudderstack.document_created limit 0;

create table if not exists raw_rudderstack.automation_created as
select * from raw_rudderstack.document_created limit 0;

create table if not exists raw_rudderstack.automation_run as
select *, null::varchar as event, null::varchar as automation_id, null::varchar as "trigger" from raw_rudderstack._common limit 0;

create table if not exists raw_rudderstack.connection_added as
select *, null::varchar as event, null::varchar as connector_name from raw_rudderstack._common limit 0;

create table if not exists raw_rudderstack.skill_created as
select *, null::varchar as event, null::varchar as skill_id from raw_rudderstack._common limit 0;

create table if not exists raw_rudderstack.checkout_started as
select *, null::varchar as event, null::varchar as plan from raw_rudderstack._common limit 0;

drop table raw_rudderstack._common;

-- ---------------------------------------------------------------------------
-- Production DB via CDC (append-only: one row per change).
-- ---------------------------------------------------------------------------
create table if not exists raw_app_cdc.users (
    user_id varchar, email varchar /* PII */, full_name varchar /* PII */,
    created_at timestamp, is_internal boolean,
    _cdc_change_type varchar, _cdc_source_ts timestamp, _cdc_uuid varchar, _cdc_ingested_at timestamp
);

create table if not exists raw_app_cdc.workspaces (
    workspace_id varchar, name varchar, created_at timestamp, created_by_user_id varchar,
    is_internal boolean, deleted_at timestamp,
    _cdc_change_type varchar, _cdc_source_ts timestamp, _cdc_uuid varchar, _cdc_ingested_at timestamp
);

create table if not exists raw_app_cdc.memberships (
    membership_id varchar, workspace_id varchar, user_id varchar, role varchar,
    joined_at timestamp, invited_by_user_id varchar, removed_at timestamp,
    _cdc_change_type varchar, _cdc_source_ts timestamp, _cdc_uuid varchar, _cdc_ingested_at timestamp
);

create table if not exists raw_app_cdc.documents (
    id varchar, workspace_id varchar, created_by_user_id varchar, created_at timestamp,
    creation_source varchar, deleted_at timestamp,
    _cdc_change_type varchar, _cdc_source_ts timestamp, _cdc_uuid varchar, _cdc_ingested_at timestamp
);
create table if not exists raw_app_cdc.data_tables  as select * from raw_app_cdc.documents limit 0;
create table if not exists raw_app_cdc.apps         as select * from raw_app_cdc.documents limit 0;
create table if not exists raw_app_cdc.automations  as select * from raw_app_cdc.documents limit 0;

create table if not exists raw_app_cdc.feature_flags (
    flag_key varchar, description varchar, is_experiment boolean,
    created_at timestamp, archived_at timestamp,
    _cdc_change_type varchar, _cdc_source_ts timestamp, _cdc_uuid varchar, _cdc_ingested_at timestamp
);

create table if not exists raw_app_cdc.feature_flag_targets (
    flag_key varchar, workspace_id varchar, variant varchar, updated_at timestamp,
    _cdc_change_type varchar, _cdc_source_ts timestamp, _cdc_uuid varchar, _cdc_ingested_at timestamp
);

-- ---------------------------------------------------------------------------
-- Stripe via ELT (current state per object).
-- ---------------------------------------------------------------------------
create table if not exists raw_stripe.customers (
    id varchar, email varchar /* PII */, metadata_workspace_id varchar,
    created timestamp, _synced_at timestamp
);

create table if not exists raw_stripe.subscriptions (
    id varchar, customer_id varchar, status varchar, plan varchar,
    amount integer, currency varchar, created timestamp,
    canceled_at timestamp, ended_at timestamp, _synced_at timestamp
);

create table if not exists raw_stripe.invoices (
    id varchar, customer_id varchar, subscription_id varchar, billing_reason varchar,
    amount_paid integer, currency varchar, status varchar,
    created timestamp, paid_at timestamp, _synced_at timestamp
);

-- ---------------------------------------------------------------------------
-- CRM via ELT (current state).
-- ---------------------------------------------------------------------------
create table if not exists raw_crm.companies (
    company_id varchar, name varchar, domain varchar, workspace_id varchar,
    employee_count integer, industry varchar, lifecycle_stage varchar,
    updated_at timestamp, _synced_at timestamp
);
