-- =====================================================================
-- BrewPulse semantic layer: the views Metabase and the Live Ops Board read.
-- Business time zone: Asia/Phnom_Penh (UTC+7). Storage is UTC.
-- =====================================================================

-- Current version of each product (SCD2 -> "now").
CREATE OR REPLACE VIEW brewpulse_dw.v_product_current AS
SELECT product_key, product_id, sku, product_name, category, size, unit_price, unit_cost, valid_from
FROM brewpulse_dw.dim_product FINAL
WHERE is_current = 1;

-- Live sales lines, rebuilt from the CDC speed layer (orders x items).
CREATE OR REPLACE VIEW brewpulse_dw.v_sales_line_live AS
SELECT
    concat('live|', toString(i.order_item_id))        AS line_key,
    'live'                                             AS source,
    o.order_number                                     AS order_ref,
    o.branch_id                                        AS branch_id,
    i.product_id                                       AS product_id,
    o.customer_id                                      AS customer_id,
    o.employee_id                                      AS employee_id,
    CAST(o.channel AS String)                                AS channel,
    CAST(o.payment_method AS String)                         AS payment_method,
    CAST(o.status AS String)                                 AS order_status,
    o.ordered_at                                       AS sold_at,
    i.quantity                                         AS quantity,
    CAST(i.unit_price      AS Decimal(10, 2))          AS unit_price,
    CAST(i.discount_amount AS Decimal(10, 2))          AS discount_amount,
    CAST(i.line_total      AS Decimal(12, 2))          AS line_total
FROM (SELECT * FROM brewpulse_dw.rt_order_items FINAL WHERE _deleted = 0) AS i
INNER JOIN (SELECT * FROM brewpulse_dw.rt_orders FINAL WHERE _deleted = 0) AS o
    ON o.order_id = i.order_id;

-- One sales table for everything: cleaned history (batch) + live (stream).
CREATE OR REPLACE VIEW brewpulse_dw.v_sales AS
SELECT
    s.line_key, s.source, s.order_ref, s.branch_id AS branch_id, s.product_id AS product_id, s.customer_id, s.employee_id,
    s.channel, s.payment_method, s.order_status, s.sold_at,
    toTimeZone(s.sold_at, 'Asia/Phnom_Penh')                 AS sold_at_local,
    toDate(toTimeZone(s.sold_at, 'Asia/Phnom_Penh'))         AS sale_date,
    toHour(toTimeZone(s.sold_at, 'Asia/Phnom_Penh'))         AS sale_hour,
    toDayOfWeek(toTimeZone(s.sold_at, 'Asia/Phnom_Penh'))    AS day_of_week,
    dateName('weekday', toTimeZone(s.sold_at, 'Asia/Phnom_Penh')) AS day_name,
    s.quantity, s.unit_price AS unit_price, s.discount_amount, s.line_total,
    b.branch_code, b.branch_name, b.city,
    p.sku, p.product_name, p.category,
    p.unit_cost,
    s.order_status = 'completed'                                       AS is_revenue,
    if(s.order_status = 'completed', s.line_total, 0)                  AS net_revenue,
    if(s.order_status = 'completed', toFloat64(s.line_total) - s.quantity * toFloat64(p.unit_cost), 0) AS gross_profit
FROM
(
    SELECT line_key, CAST(source AS String) AS source, order_ref, branch_id, product_id, customer_id, employee_id,
           CAST(channel AS String) AS channel, CAST(payment_method AS String) AS payment_method,
           CAST(order_status AS String) AS order_status, sold_at, quantity, unit_price, discount_amount, line_total
    FROM brewpulse_dw.fact_sales_line FINAL
    UNION ALL
    SELECT line_key, source, order_ref, branch_id, product_id, customer_id, employee_id,
           channel, payment_method, order_status, sold_at, quantity, unit_price, discount_amount, line_total
    FROM brewpulse_dw.v_sales_line_live
) AS s
LEFT JOIN (SELECT * FROM brewpulse_dw.dim_branch FINAL) AS b ON b.branch_id = s.branch_id
LEFT JOIN brewpulse_dw.v_product_current AS p ON p.product_id = s.product_id;

-- Daily branch scorecard.
CREATE OR REPLACE VIEW brewpulse_dw.v_branch_daily AS
SELECT
    sale_date, branch_id, branch_code, branch_name, city,
    uniqExactIf(order_ref, is_revenue)                       AS orders,
    sumIf(quantity, is_revenue)                              AS items_sold,
    round(sum(net_revenue), 2)                               AS revenue,
    round(sum(gross_profit), 2)                              AS gross_profit,
    round(sum(net_revenue) / nullIf(uniqExactIf(order_ref, is_revenue), 0), 2) AS avg_ticket,
    uniqExactIf(order_ref, order_status = 'refunded')        AS refunds,
    uniqExactIf(order_ref, order_status = 'voided')          AS voids,
    round(sumIf(discount_amount, is_revenue), 2)             AS discounts
FROM brewpulse_dw.v_sales
GROUP BY sale_date, branch_id, branch_code, branch_name, city;

-- Seasonal-naive forecast: next 7 days per branch = average of the same
-- weekday over the last 4 weeks. Simple, explainable, and a fair baseline.
CREATE OR REPLACE VIEW brewpulse_dw.v_forecast_7d AS
WITH
    today() AS d0,
    hist AS (
        SELECT branch_code, toDayOfWeek(sale_date) AS dow, avg(revenue) AS avg_rev, avg(orders) AS avg_orders
        FROM brewpulse_dw.v_branch_daily
        WHERE sale_date >= (SELECT max(sale_date) FROM brewpulse_dw.v_branch_daily) - 28
        GROUP BY branch_code, dow
    )
SELECT
    d0 + n.number                         AS forecast_date,
    h.branch_code                         AS branch_code,
    round(h.avg_rev, 2)                   AS forecast_revenue,
    round(h.avg_orders)                   AS forecast_orders
FROM numbers(1, 7) AS n
INNER JOIN hist AS h ON h.dow = toDayOfWeek(d0 + n.number);

-- Live inventory with stock-out ETA from the last hour's burn rate.
CREATE OR REPLACE VIEW brewpulse_dw.v_inventory_status AS
SELECT
    l.branch_id                                   AS branch_id,
    b.branch_code                                 AS branch_code,
    b.branch_name                                 AS branch_name,
    l.ingredient_id                               AS ingredient_id,
    i.ingredient_name                             AS ingredient_name,
    i.unit                                        AS unit,
    toFloat64(l.quantity_on_hand)                 AS on_hand,
    toFloat64(l.reorder_point)                    AS reorder_point,
    toFloat64(l.reorder_qty)                      AS reorder_qty,
    multiIf(l.quantity_on_hand <= 0, 'OUT',
            l.quantity_on_hand < l.reorder_point, 'LOW', 'OK') AS stock_status,
    coalesce(u.used_last_hour, 0)                 AS used_last_hour,
    if(coalesce(u.used_last_hour, 0) > 0,
       round(greatest(toFloat64(l.quantity_on_hand), 0) / u.used_last_hour * 60), NULL) AS minutes_to_stockout,
    if(l.quantity_on_hand < l.reorder_point, toFloat64(l.reorder_qty), 0) AS suggested_order_qty,
    round(if(l.quantity_on_hand < l.reorder_point, toFloat64(l.reorder_qty), 0) * toFloat64(i.unit_cost), 2) AS suggested_order_cost,
    l.updated_at                                  AS updated_at
FROM (SELECT * FROM brewpulse_dw.rt_inventory_levels FINAL WHERE _deleted = 0) AS l
LEFT JOIN (SELECT * FROM brewpulse_dw.dim_branch FINAL) AS b ON b.branch_id = l.branch_id
LEFT JOIN (SELECT * FROM brewpulse_dw.dim_ingredient FINAL) AS i ON i.ingredient_id = l.ingredient_id
LEFT JOIN
(
    SELECT branch_id, ingredient_id, -toFloat64(sum(quantity_change)) AS used_last_hour
    FROM brewpulse_dw.rt_inventory_movements FINAL
    WHERE movement_type = 'sale' AND moved_at >= now64(3) - INTERVAL 1 HOUR
    GROUP BY branch_id, ingredient_id
) AS u ON u.branch_id = l.branch_id AND u.ingredient_id = l.ingredient_id;

-- Waste and usage history from the cleaned inventory exports.
CREATE OR REPLACE VIEW brewpulse_dw.v_inventory_history AS
SELECT
    f.snapshot_date, b.branch_code, b.branch_name, i.ingredient_name, i.unit,
    toFloat64(f.used_qty)    AS used_qty,
    toFloat64(f.wasted_qty)  AS wasted_qty,
    toFloat64(f.received_qty) AS received_qty,
    toFloat64(f.closing_qty) AS closing_qty,
    round(toFloat64(f.wasted_qty) * toFloat64(i.unit_cost), 2) AS waste_cost,
    round(toFloat64(f.wasted_qty) / nullIf(toFloat64(f.used_qty) + toFloat64(f.wasted_qty), 0) * 100, 2) AS waste_pct
FROM brewpulse_dw.fact_inventory_daily AS f FINAL
LEFT JOIN (SELECT * FROM brewpulse_dw.dim_branch FINAL) AS b ON b.branch_id = f.branch_id
LEFT JOIN (SELECT * FROM brewpulse_dw.dim_ingredient FINAL) AS i ON i.ingredient_id = f.ingredient_id;

-- Alerts with names and local time.
CREATE OR REPLACE VIEW brewpulse_dw.v_alerts AS
SELECT
    a.alert_id, a.rule, a.severity, a.message,
    toTimeZone(a.event_time, 'Asia/Phnom_Penh')  AS event_time_local,
    toTimeZone(a.detected_at, 'Asia/Phnom_Penh') AS detected_at_local,
    a.event_time, a.detected_at,
    a.branch_id AS branch_id, b.branch_code, b.branch_name,
    a.order_id, a.employee_id AS employee_id, e.full_name AS employee_name, a.customer_id,
    a.metric, a.threshold
FROM brewpulse_dw.alerts AS a FINAL
LEFT JOIN (SELECT * FROM brewpulse_dw.dim_branch FINAL) AS b ON b.branch_id = a.branch_id
LEFT JOIN (SELECT * FROM brewpulse_dw.dim_employee FINAL) AS e ON e.employee_id = a.employee_id;

-- Market basket: which products are bought together (last 90 days of history + live).
CREATE OR REPLACE VIEW brewpulse_dw.v_product_pairs AS
WITH baskets AS (
    SELECT order_ref, groupUniqArray(product_name) AS items
    FROM brewpulse_dw.v_sales
    WHERE is_revenue AND sale_date >= (SELECT max(sale_date) FROM brewpulse_dw.v_sales) - 90
    GROUP BY order_ref
    HAVING length(items) BETWEEN 2 AND 6
)
SELECT
    pair.1 AS product_a,
    pair.2 AS product_b,
    count() AS times_together
FROM baskets
ARRAY JOIN arrayFilter(x -> x.1 < x.2, arrayFlatten(arrayMap(a -> arrayMap(b -> (a, b), items), items))) AS pair
GROUP BY product_a, product_b
ORDER BY times_together DESC;

-- Pipeline health per minute: events and end-to-end latency
-- (PostgreSQL commit -> row queryable in ClickHouse).
CREATE OR REPLACE VIEW brewpulse_dw.v_pipeline_minute AS
SELECT
    minute,
    toTimeZone(minute, 'Asia/Phnom_Penh') AS minute_local,
    sum(t.events)                          AS events,
    round(sum(t.lag_ms_sum) / nullIf(sum(t.events), 0)) AS avg_latency_ms,
    max(t.lag_ms_max)                      AS max_latency_ms
FROM brewpulse_dw.cdc_throughput_minute AS t
GROUP BY minute;
