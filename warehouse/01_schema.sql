-- =====================================================================
-- BrewPulse warehouse (ClickHouse)
-- Layers:
--   raw    cdc_events                  every Debezium event, as received
--   stream rt_*                        typed latest state from CDC (speed layer)
--   batch  dim_*, fact_*               cleaned history + dimensions (batch layer)
--   ops    alerts, dq_issues, etl_*, recon_daily
-- All statements are idempotent: clickhouse-init runs this on every start.
-- =====================================================================

CREATE DATABASE IF NOT EXISTS brewpulse_dw;

-- ---------------------------------------------------------------------
-- RAW: Debezium landing (pattern from the week 7 lab)
-- Offsets are committed only after this insert, so a crash replays
-- events; the (topic, partition, offset) key makes replays harmless.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS brewpulse_dw.cdc_events
(
    topic           LowCardinality(String),
    kafka_partition UInt32,
    kafka_offset    UInt64,
    operation       LowCardinality(String),
    message_key     String,
    payload         String,
    source_ts       DateTime64(3, 'UTC'),
    ingested_at     DateTime64(3, 'UTC')
)
ENGINE = ReplacingMergeTree(ingested_at)
PARTITION BY toYYYYMMDD(ingested_at)
ORDER BY (topic, kafka_partition, kafka_offset)
TTL toDateTime(ingested_at) + INTERVAL 30 DAY;

-- Pipeline throughput and end-to-end latency per minute (append-only, so a
-- SummingMergeTree materialized view is exact).
CREATE TABLE IF NOT EXISTS brewpulse_dw.cdc_throughput_minute
(
    minute        DateTime('UTC'),
    topic         LowCardinality(String),
    events        SimpleAggregateFunction(sum, UInt64),
    lag_ms_sum    SimpleAggregateFunction(sum, UInt64),
    lag_ms_max    SimpleAggregateFunction(max, UInt64)
)
ENGINE = AggregatingMergeTree
ORDER BY (minute, topic);

CREATE MATERIALIZED VIEW IF NOT EXISTS brewpulse_dw.mv_cdc_throughput_minute
TO brewpulse_dw.cdc_throughput_minute AS
SELECT
    toStartOfMinute(ingested_at)                                   AS minute,
    topic,
    count()                                                        AS events,
    sum(toUInt64(greatest(0, dateDiff('millisecond', source_ts, ingested_at)))) AS lag_ms_sum,
    max(toUInt64(greatest(0, dateDiff('millisecond', source_ts, ingested_at)))) AS lag_ms_max
FROM brewpulse_dw.cdc_events
WHERE operation IN ('c', 'u', 'd')
GROUP BY minute, topic;

-- ---------------------------------------------------------------------
-- STREAM: typed current state, upserted by the CDC consumer.
-- _version is the Kafka offset (one partition per topic), so the newest
-- change always wins in ReplacingMergeTree.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS brewpulse_dw.rt_orders
(
    order_id        UInt64,
    order_number    String,
    branch_id       UInt16,
    employee_id     UInt32,
    customer_id     UInt32,           -- 0 = walk-in, no loyalty card
    channel         LowCardinality(String),
    payment_method  LowCardinality(String),
    status          LowCardinality(String),
    subtotal        Decimal(10, 2),
    discount_amount Decimal(10, 2),
    total_amount    Decimal(10, 2),
    ordered_at      DateTime64(3, 'UTC'),
    updated_at      DateTime64(3, 'UTC'),
    _version        UInt64,
    _deleted        UInt8,
    _ingested_at    DateTime64(3, 'UTC')
)
ENGINE = ReplacingMergeTree(_version)
PARTITION BY toYYYYMM(ordered_at)
ORDER BY order_id;

CREATE TABLE IF NOT EXISTS brewpulse_dw.rt_order_items
(
    order_item_id   UInt64,
    order_id        UInt64,
    product_id      UInt32,
    quantity        Int32,
    unit_price      Decimal(8, 2),
    discount_amount Decimal(8, 2),
    line_total      Decimal(10, 2),
    _version        UInt64,
    _deleted        UInt8,
    _ingested_at    DateTime64(3, 'UTC')
)
ENGINE = ReplacingMergeTree(_version)
ORDER BY order_item_id;

CREATE TABLE IF NOT EXISTS brewpulse_dw.rt_inventory_levels
(
    branch_id        UInt16,
    ingredient_id    UInt32,
    quantity_on_hand Decimal(12, 2),
    reorder_point    Decimal(12, 2),
    reorder_qty      Decimal(12, 2),
    updated_at       DateTime64(3, 'UTC'),
    _version         UInt64,
    _deleted         UInt8,
    _ingested_at     DateTime64(3, 'UTC')
)
ENGINE = ReplacingMergeTree(_version)
ORDER BY (branch_id, ingredient_id);

CREATE TABLE IF NOT EXISTS brewpulse_dw.rt_inventory_movements
(
    movement_id        UInt64,
    branch_id          UInt16,
    ingredient_id      UInt32,
    movement_type      LowCardinality(String),
    quantity_change    Decimal(12, 2),
    reference_order_id UInt64,
    moved_at           DateTime64(3, 'UTC'),
    _version           UInt64,
    _deleted           UInt8,
    _ingested_at       DateTime64(3, 'UTC')
)
ENGINE = ReplacingMergeTree(_version)
PARTITION BY toYYYYMM(moved_at)
ORDER BY movement_id;

-- ---------------------------------------------------------------------
-- DIMENSIONS (batch pipeline)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS brewpulse_dw.dim_date
(
    date_key     Date,
    year         UInt16,
    quarter      UInt8,
    month        UInt8,
    month_name   LowCardinality(String),
    day          UInt8,
    day_of_week  UInt8,               -- 1 = Monday
    day_name     LowCardinality(String),
    is_weekend   UInt8,
    week_of_year UInt8,
    holiday_name String               -- Cambodian public holidays that move sales
)
ENGINE = ReplacingMergeTree
ORDER BY date_key;

CREATE TABLE IF NOT EXISTS brewpulse_dw.dim_branch
(
    branch_id   UInt16,
    branch_code LowCardinality(String),
    branch_name String,
    city        LowCardinality(String),
    latitude    Float64,
    longitude   Float64,
    opened_on   Date,
    seats       UInt16,
    is_active   UInt8,
    _loaded_at  DateTime64(3, 'UTC')
)
ENGINE = ReplacingMergeTree(_loaded_at)
ORDER BY branch_id;

-- Slowly changing dimension, type 2: a price change keeps the old row
-- (closed with valid_to) and adds a new current row.
CREATE TABLE IF NOT EXISTS brewpulse_dw.dim_product
(
    product_key  UInt64,
    product_id   UInt32,
    sku          LowCardinality(String),
    product_name String,
    category     LowCardinality(String),
    size         LowCardinality(String),
    unit_price   Decimal(8, 2),
    unit_cost    Decimal(8, 2),
    is_active    UInt8,
    valid_from   DateTime64(3, 'UTC'),
    valid_to     DateTime64(3, 'UTC'),
    is_current   UInt8,
    row_hash     String,
    _version     UInt64
)
ENGINE = ReplacingMergeTree(_version)
ORDER BY (product_id, valid_from);

CREATE TABLE IF NOT EXISTS brewpulse_dw.dim_ingredient
(
    ingredient_id   UInt32,
    ingredient_name String,
    unit            LowCardinality(String),
    unit_cost       Decimal(10, 4),
    _loaded_at      DateTime64(3, 'UTC')
)
ENGINE = ReplacingMergeTree(_loaded_at)
ORDER BY ingredient_id;

CREATE TABLE IF NOT EXISTS brewpulse_dw.dim_employee
(
    employee_id UInt32,
    branch_id   UInt16,
    full_name   String,
    role        LowCardinality(String),
    hired_on    Date,
    is_active   UInt8,
    _loaded_at  DateTime64(3, 'UTC')
)
ENGINE = ReplacingMergeTree(_loaded_at)
ORDER BY employee_id;

CREATE TABLE IF NOT EXISTS brewpulse_dw.dim_customer
(
    customer_id    UInt32,
    loyalty_card   String,
    tier           LowCardinality(String),
    joined_on      Date,
    home_branch_id UInt16,
    _loaded_at     DateTime64(3, 'UTC')
)
ENGINE = ReplacingMergeTree(_loaded_at)
ORDER BY customer_id;

-- ---------------------------------------------------------------------
-- FACTS (batch pipeline: cleaned historical exports)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS brewpulse_dw.fact_sales_line
(
    line_key        String,               -- deterministic: branch|receipt|line
    source          LowCardinality(String),
    order_ref       String,
    branch_id       UInt16,
    product_id      UInt32,
    customer_id     UInt32,
    employee_id     UInt32,
    channel         LowCardinality(String),
    payment_method  LowCardinality(String),
    order_status    LowCardinality(String),
    sold_at         DateTime64(3, 'UTC'),
    quantity        Int32,
    unit_price      Decimal(10, 2),
    discount_amount Decimal(10, 2),
    line_total      Decimal(12, 2),
    batch_id        String,
    _loaded_at      DateTime64(3, 'UTC')
)
ENGINE = ReplacingMergeTree(_loaded_at)
PARTITION BY toYYYYMM(sold_at)
ORDER BY (branch_id, sold_at, line_key);

CREATE TABLE IF NOT EXISTS brewpulse_dw.fact_inventory_daily
(
    snapshot_date Date,
    branch_id     UInt16,
    ingredient_id UInt32,
    opening_qty   Decimal(14, 2),
    received_qty  Decimal(14, 2),
    used_qty      Decimal(14, 2),
    wasted_qty    Decimal(14, 2),
    closing_qty   Decimal(14, 2),
    batch_id      String,
    _loaded_at    DateTime64(3, 'UTC')
)
ENGINE = ReplacingMergeTree(_loaded_at)
PARTITION BY toYYYYMM(snapshot_date)
ORDER BY (snapshot_date, branch_id, ingredient_id);

-- ---------------------------------------------------------------------
-- OPERATIONS
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS brewpulse_dw.alerts
(
    alert_id    String,                   -- deterministic, so replays do not duplicate
    detected_at DateTime64(3, 'UTC'),
    event_time  DateTime64(3, 'UTC'),
    rule        LowCardinality(String),
    severity    LowCardinality(String),   -- low | medium | high
    branch_id   UInt16,
    order_id    UInt64,
    employee_id UInt32,
    customer_id UInt32,
    metric      Float64,
    threshold   Float64,
    message     String
)
ENGINE = ReplacingMergeTree(detected_at)
PARTITION BY toYYYYMM(event_time)
ORDER BY alert_id;

CREATE TABLE IF NOT EXISTS brewpulse_dw.dq_issues
(
    batch_id    String,
    source_file String,
    row_number  UInt32,
    issue       LowCardinality(String),
    action      LowCardinality(String),   -- fixed | rejected
    detail      String,
    logged_at   DateTime64(3, 'UTC')
)
ENGINE = MergeTree
ORDER BY (batch_id, source_file, row_number);

CREATE TABLE IF NOT EXISTS brewpulse_dw.etl_file_manifest
(
    source_file String,
    sha256      String,
    rows_in     UInt64,
    rows_loaded UInt64,
    rows_rejected UInt64,
    batch_id    String,
    loaded_at   DateTime64(3, 'UTC')
)
ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY (source_file, sha256);

CREATE TABLE IF NOT EXISTS brewpulse_dw.etl_audit
(
    batch_id     String,
    step         LowCardinality(String),
    started_at   DateTime64(3, 'UTC'),
    finished_at  DateTime64(3, 'UTC'),
    rows_read    UInt64,
    rows_written UInt64,
    status       LowCardinality(String),
    message      String
)
ENGINE = MergeTree
ORDER BY (started_at, step);

CREATE TABLE IF NOT EXISTS brewpulse_dw.recon_daily
(
    run_at        DateTime64(3, 'UTC'),
    business_date Date,
    branch_id     UInt16,
    pg_orders     UInt64,
    ch_orders     UInt64,
    pg_revenue    Decimal(14, 2),
    ch_revenue    Decimal(14, 2),
    status        LowCardinality(String)  -- MATCH | DRIFT
)
ENGINE = ReplacingMergeTree(run_at)
ORDER BY (business_date, branch_id);
