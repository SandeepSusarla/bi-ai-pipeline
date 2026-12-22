-- OLTP-style "shop" schema: a PostgreSQL copy of the Olist order tables.
-- Run with search_path set to the target schema (shop, or shop_test in tests).
-- created_at / updated_at hold SIMULATED business time written by the loader
-- and replay.py, so later incremental loads (dlt cursor on updated_at) are
-- deterministic. See docs/decisions/0002-replay-simulated-oltp.md.

CREATE TABLE IF NOT EXISTS customers (
    customer_id TEXT PRIMARY KEY,
    customer_unique_id TEXT NOT NULL,
    -- TEXT, not INTEGER: zip prefixes have leading zeros ("01310").
    customer_zip_code_prefix TEXT NOT NULL,
    customer_city TEXT NOT NULL,
    customer_state CHAR(2) NOT NULL,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_customers_unique_id ON customers (customer_unique_id);

CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers (customer_id),
    order_status TEXT NOT NULL,
    order_purchase_timestamp TIMESTAMP NOT NULL,
    order_approved_at TIMESTAMP,
    order_delivered_carrier_date TIMESTAMP,
    order_delivered_customer_date TIMESTAMP,
    order_estimated_delivery_date TIMESTAMP,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_orders_updated_at ON orders (updated_at);

CREATE TABLE IF NOT EXISTS order_items (
    order_id TEXT NOT NULL REFERENCES orders (order_id),
    order_item_id INTEGER NOT NULL,
    product_id TEXT NOT NULL,
    seller_id TEXT NOT NULL,
    shipping_limit_date TIMESTAMP NOT NULL,
    price NUMERIC(10, 2) NOT NULL,
    freight_value NUMERIC(10, 2) NOT NULL,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL,
    PRIMARY KEY (order_id, order_item_id)
);

CREATE TABLE IF NOT EXISTS order_payments (
    order_id TEXT NOT NULL REFERENCES orders (order_id),
    payment_sequential INTEGER NOT NULL,
    payment_type TEXT NOT NULL,
    payment_installments INTEGER NOT NULL,
    payment_value NUMERIC(10, 2) NOT NULL,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL,
    PRIMARY KEY (order_id, payment_sequential)
);

-- One row per replayed day: an audit trail and the guard against
-- skipping or going back in time.
CREATE TABLE IF NOT EXISTS replay_log (
    replay_date DATE PRIMARY KEY,
    orders_inserted INTEGER NOT NULL,
    orders_updated INTEGER NOT NULL,
    reviews_written INTEGER NOT NULL,
    customers_moved INTEGER NOT NULL,
    run_at TIMESTAMP NOT NULL DEFAULT now()
);

-- Which Airflow run owns which shop day (ingestion/shop_day.py). A retried or cleared run gets the
-- same day again, and a new day starts only when the previous one is completed in Snowflake.
CREATE TABLE IF NOT EXISTS day_runs (
    shop_day DATE PRIMARY KEY,
    run_id TEXT NOT NULL UNIQUE,
    claimed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ
);
