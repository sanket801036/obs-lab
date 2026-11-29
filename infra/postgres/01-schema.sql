-- obs-lab schema. One database shared by several services on purpose:
-- that shared database is the setting for the cross-backend lock incident.

CREATE EXTENSION IF NOT EXISTS pg_stat_statements;

CREATE TABLE users (
    id          serial PRIMARY KEY,
    email       text UNIQUE NOT NULL,
    full_name   text NOT NULL,
    status      text NOT NULL DEFAULT 'active',
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE orders (
    id            serial PRIMARY KEY,
    user_id       integer NOT NULL REFERENCES users(id),
    status        text NOT NULL DEFAULT 'pending',
    amount_cents  bigint NOT NULL,
    currency      char(3) NOT NULL DEFAULT 'INR',
    notes         text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);
-- status+created_at is the index the list screen actually uses
CREATE INDEX orders_status_created_idx ON orders (status, created_at DESC);
CREATE INDEX orders_user_idx ON orders (user_id);

CREATE TABLE order_items (
    id                serial PRIMARY KEY,
    order_id          integer NOT NULL REFERENCES orders(id),
    sku               text NOT NULL,
    name              text NOT NULL,
    qty               integer NOT NULL DEFAULT 1,
    unit_price_cents  bigint NOT NULL,
    description       text
);
CREATE INDEX order_items_order_idx ON order_items (order_id);

CREATE TABLE inventory (
    sku        text PRIMARY KEY,
    name       text NOT NULL,
    on_hand    integer NOT NULL DEFAULT 0,
    reserved   integer NOT NULL DEFAULT 0,
    warehouse  text NOT NULL DEFAULT 'pune-1'
);
CREATE INDEX inventory_warehouse_idx ON inventory (warehouse);

CREATE TABLE payments (
    id            serial PRIMARY KEY,
    order_id      integer NOT NULL,
    amount_cents  bigint NOT NULL,
    status        text NOT NULL,
    reference     text,
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX payments_order_idx ON payments (order_id);

CREATE TABLE report_rollups (
    report_date     date PRIMARY KEY,
    orders_counted  bigint NOT NULL,
    revenue_cents   bigint NOT NULL,
    computed_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE sla_rules (
    id                 serial PRIMARY KEY,
    name               text UNIQUE NOT NULL,
    workflow_type      text NOT NULL,
    threshold_minutes  integer NOT NULL,
    severity           text NOT NULL DEFAULT 'warning',
    enabled            boolean NOT NULL DEFAULT true
);

CREATE TABLE workflows (
    id             serial PRIMARY KEY,
    workflow_type  text NOT NULL,
    reference      text NOT NULL,
    status         text NOT NULL DEFAULT 'open',
    assigned_to    text,
    created_at     timestamptz NOT NULL DEFAULT now(),
    closed_at      timestamptz
);
CREATE INDEX workflows_open_idx ON workflows (workflow_type, status, created_at);

CREATE TABLE sla_breaches (
    id           serial PRIMARY KEY,
    rule_id      integer NOT NULL REFERENCES sla_rules(id),
    workflow_id  integer NOT NULL REFERENCES workflows(id),
    age_minutes  integer NOT NULL,
    severity     text NOT NULL,
    detected_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (rule_id, workflow_id)
);
CREATE INDEX sla_breaches_detected_idx ON sla_breaches (detected_at DESC);
