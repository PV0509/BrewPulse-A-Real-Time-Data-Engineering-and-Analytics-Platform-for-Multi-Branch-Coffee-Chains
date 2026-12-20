"""Dashboard definitions: every card is a native ClickHouse query on the semantic views.

Layout uses Metabase's 24-column grid: (row, col, width, height).
The "last 30 days" windows are anchored on the latest sale date in the warehouse,
so the dashboards look right whether or not the live stream is running.
"""

ANCHOR = "(SELECT max(sale_date) FROM brewpulse_dw.v_sales)"

DASHBOARDS = [
    {
        "name": "1 · Executive overview",
        "description": "Chain-wide sales performance: history from the batch pipeline plus today's live sales.",
        "cards": [
            ("Revenue · last 30 days", "scalar", f"""
SELECT round(sum(net_revenue), 2) AS revenue
FROM brewpulse_dw.v_sales WHERE sale_date > {ANCHOR} - 30""", {"column_settings": {'["name","revenue"]': {"prefix": "$"}}},
             (0, 0, 6, 3)),
            ("Orders · last 30 days", "scalar", f"""
SELECT uniqExactIf(order_ref, is_revenue) AS orders
FROM brewpulse_dw.v_sales WHERE sale_date > {ANCHOR} - 30""", {}, (0, 6, 6, 3)),
            ("Average ticket · last 30 days", "scalar", f"""
SELECT round(sum(net_revenue) / uniqExactIf(order_ref, is_revenue), 2) AS avg_ticket
FROM brewpulse_dw.v_sales WHERE sale_date > {ANCHOR} - 30""",
             {"column_settings": {'["name","avg_ticket"]': {"prefix": "$"}}}, (0, 12, 6, 3)),
            ("Gross margin % · last 30 days", "scalar", f"""
SELECT round(sum(gross_profit) / sum(net_revenue) * 100, 1) AS gross_margin_pct
FROM brewpulse_dw.v_sales WHERE sale_date > {ANCHOR} - 30""",
             {"column_settings": {'["name","gross_margin_pct"]': {"suffix": "%"}}}, (0, 18, 6, 3)),
            ("Monthly revenue by branch", "line", """
SELECT toStartOfMonth(sale_date) AS month, branch_code, round(sum(net_revenue), 2) AS revenue
FROM brewpulse_dw.v_sales
GROUP BY month, branch_code ORDER BY month""",
             {"graph.dimensions": ["month", "branch_code"], "graph.metrics": ["revenue"]}, (3, 0, 16, 7)),
            ("Revenue by category", "pie", f"""
SELECT category, round(sum(net_revenue), 2) AS revenue
FROM brewpulse_dw.v_sales WHERE sale_date > {ANCHOR} - 90
GROUP BY category ORDER BY revenue DESC""",
             {"pie.dimension": "category", "pie.metric": "revenue"}, (3, 16, 8, 7)),
            ("Top 10 products · last 90 days", "row", f"""
SELECT product_name, round(sum(net_revenue), 2) AS revenue
FROM brewpulse_dw.v_sales WHERE sale_date > {ANCHOR} - 90
GROUP BY product_name ORDER BY revenue DESC LIMIT 10""",
             {"graph.dimensions": ["product_name"], "graph.metrics": ["revenue"]}, (10, 0, 8, 7)),
            ("When do customers come? Orders by hour (weekday vs weekend)", "bar", f"""
SELECT sale_hour, if(day_of_week >= 6, 'Weekend', 'Weekday') AS day_type,
       round(uniqExactIf(order_ref, is_revenue) / uniqExact(sale_date), 1) AS orders_per_day
FROM brewpulse_dw.v_sales WHERE sale_date > {ANCHOR} - 90
GROUP BY sale_hour, day_type ORDER BY sale_hour""",
             {"graph.dimensions": ["sale_hour", "day_type"], "graph.metrics": ["orders_per_day"]}, (10, 8, 16, 7)),
            ("Revenue forecast · next 7 days (seasonal naive)", "bar", """
SELECT forecast_date, branch_code, forecast_revenue
FROM brewpulse_dw.v_forecast_7d ORDER BY forecast_date""",
             {"graph.dimensions": ["forecast_date", "branch_code"], "graph.metrics": ["forecast_revenue"],
              "stackable.stack_type": "stacked"}, (17, 0, 12, 7)),
            ("Payment mix · last 90 days", "pie", f"""
SELECT payment_method, uniqExact(order_ref) AS orders
FROM brewpulse_dw.v_sales WHERE is_revenue AND sale_date > {ANCHOR} - 90
GROUP BY payment_method ORDER BY orders DESC""",
             {"pie.dimension": "payment_method", "pie.metric": "orders"}, (17, 12, 6, 7)),
            ("Channel mix · last 90 days", "pie", f"""
SELECT channel, uniqExact(order_ref) AS orders
FROM brewpulse_dw.v_sales WHERE is_revenue AND sale_date > {ANCHOR} - 90
GROUP BY channel ORDER BY orders DESC""",
             {"pie.dimension": "channel", "pie.metric": "orders"}, (17, 18, 6, 7)),
            ("Frequently bought together", "table", """
SELECT product_a, product_b, times_together FROM brewpulse_dw.v_product_pairs LIMIT 12""", {}, (24, 0, 12, 7)),
            ("Loyalty members vs walk-ins · last 90 days", "bar", f"""
SELECT branch_code, if(customer_id > 0, 'Loyalty member', 'Walk-in') AS customer_type,
       round(sum(net_revenue) / uniqExactIf(order_ref, is_revenue), 2) AS avg_ticket
FROM brewpulse_dw.v_sales WHERE sale_date > {ANCHOR} - 90
GROUP BY branch_code, customer_type ORDER BY branch_code""",
             {"graph.dimensions": ["branch_code", "customer_type"], "graph.metrics": ["avg_ticket"]}, (24, 12, 12, 7)),
        ],
    },
    {
        "name": "2 · Branch comparison",
        "description": "How the six branches compare: scorecard, trends, holidays and product mix.",
        "cards": [
            ("Branch scorecard · last 30 days", "table", f"""
SELECT d.branch_code AS branch, d.branch_name AS name, d.city,
       sum(d.revenue) AS revenue, sum(d.orders) AS orders,
       round(sum(d.revenue) / sum(d.orders), 2) AS avg_ticket,
       round(sum(d.gross_profit) / sum(d.revenue) * 100, 1) AS margin_pct,
       round(sum(d.refunds + d.voids) / sum(d.orders) * 100, 2) AS refund_void_pct,
       round(sum(d.revenue) / any(b.seats) / 30, 2) AS revenue_per_seat_day
FROM brewpulse_dw.v_branch_daily AS d
LEFT JOIN (SELECT * FROM brewpulse_dw.dim_branch FINAL) AS b ON b.branch_id = d.branch_id
WHERE d.sale_date > {ANCHOR} - 30
GROUP BY branch, name, d.city ORDER BY revenue DESC""", {}, (0, 0, 24, 6)),
            ("Daily revenue by branch · last 60 days", "line", f"""
SELECT sale_date, branch_code, revenue FROM brewpulse_dw.v_branch_daily
WHERE sale_date > {ANCHOR} - 60 ORDER BY sale_date""",
             {"graph.dimensions": ["sale_date", "branch_code"], "graph.metrics": ["revenue"]}, (6, 0, 16, 7)),
            ("Where the branches are", "map", f"""
SELECT b.branch_code, b.branch_name, b.latitude, b.longitude, round(sum(s.revenue), 2) AS revenue_30d
FROM (SELECT * FROM brewpulse_dw.dim_branch FINAL) AS b
LEFT JOIN (SELECT branch_id, revenue FROM brewpulse_dw.v_branch_daily WHERE sale_date > {ANCHOR} - 30) AS s
    ON s.branch_id = b.branch_id
GROUP BY b.branch_code, b.branch_name, b.latitude, b.longitude""",
             {"map.type": "pin", "map.latitude_column": "latitude", "map.longitude_column": "longitude"},
             (6, 16, 8, 7)),
            ("Holiday effect: revenue vs a normal day", "bar", """
SELECT d.branch_code, if(dd.holiday_name = '', 'Normal day', dd.holiday_name) AS day_type,
       round(avg(d.revenue), 2) AS avg_daily_revenue
FROM brewpulse_dw.v_branch_daily AS d
INNER JOIN brewpulse_dw.dim_date AS dd ON dd.date_key = d.sale_date
WHERE dd.holiday_name IN ('', 'Khmer New Year', 'Pchum Ben', 'Water Festival')
GROUP BY d.branch_code, day_type ORDER BY d.branch_code""",
             {"graph.dimensions": ["branch_code", "day_type"], "graph.metrics": ["avg_daily_revenue"]}, (13, 0, 12, 7)),
            ("Product mix by branch · last 90 days", "bar", f"""
SELECT branch_code, category, round(sum(net_revenue), 2) AS revenue
FROM brewpulse_dw.v_sales WHERE sale_date > {ANCHOR} - 90
GROUP BY branch_code, category ORDER BY branch_code""",
             {"graph.dimensions": ["branch_code", "category"], "graph.metrics": ["revenue"],
              "stackable.stack_type": "normalized"}, (13, 12, 12, 7)),
            ("Average ticket by branch · monthly", "line", """
SELECT toStartOfMonth(sale_date) AS month, branch_code, round(sum(revenue) / sum(orders), 2) AS avg_ticket
FROM brewpulse_dw.v_branch_daily GROUP BY month, branch_code ORDER BY month""",
             {"graph.dimensions": ["month", "branch_code"], "graph.metrics": ["avg_ticket"]}, (20, 0, 12, 7)),
            ("Price change impact (SCD2): coffee before vs after 1 Jan 2026", "bar", """
SELECT branch_code, if(sale_date < '2026-01-01', 'Before price rise', 'After price rise') AS period,
       round(sumIf(quantity, category = 'Coffee' AND is_revenue) / uniqExact(sale_date), 1) AS coffee_cups_per_day
FROM brewpulse_dw.v_sales
WHERE sale_date BETWEEN '2025-10-01' AND '2026-03-31' AND source = 'historical'
GROUP BY branch_code, period ORDER BY branch_code, period DESC""",
             {"graph.dimensions": ["branch_code", "period"], "graph.metrics": ["coffee_cups_per_day"]},
             (20, 12, 12, 7)),
        ],
    },
    {
        "name": "3 · Inventory & waste",
        "description": "Live stock with stock-out ETA and reorder suggestions; historical usage and waste.",
        "cards": [
            ("Ingredients below reorder point (live)", "scalar", """
SELECT countIf(stock_status != 'OK') AS below_reorder FROM brewpulse_dw.v_inventory_status""", {}, (0, 0, 6, 3)),
            ("Out of stock right now", "scalar", """
SELECT countIf(stock_status = 'OUT') AS out_of_stock FROM brewpulse_dw.v_inventory_status""", {}, (0, 6, 6, 3)),
            ("Suggested purchase order value", "scalar", """
SELECT round(sum(suggested_order_cost), 2) AS po_value FROM brewpulse_dw.v_inventory_status""",
             {"column_settings": {'["name","po_value"]': {"prefix": "$"}}}, (0, 12, 6, 3)),
            ("Waste cost · last 30 days of history", "scalar", """
SELECT round(sum(waste_cost), 2) AS waste_cost FROM brewpulse_dw.v_inventory_history
WHERE snapshot_date > (SELECT max(snapshot_date) FROM brewpulse_dw.v_inventory_history) - 30""",
             {"column_settings": {'["name","waste_cost"]': {"prefix": "$"}}}, (0, 18, 6, 3)),
            ("Live stock watch & reorder suggestions", "table", """
SELECT branch_code, ingredient_name, unit, round(on_hand) AS on_hand, round(reorder_point) AS reorder_point,
       stock_status, round(used_last_hour) AS used_last_hour, minutes_to_stockout,
       suggested_order_qty, suggested_order_cost
FROM brewpulse_dw.v_inventory_status
ORDER BY stock_status = 'OUT' DESC, stock_status = 'LOW' DESC, minutes_to_stockout ASC NULLS LAST""", {},
             (3, 0, 24, 8)),
            ("Waste cost by ingredient · last 90 days", "row", """
SELECT ingredient_name, round(sum(waste_cost), 2) AS waste_cost FROM brewpulse_dw.v_inventory_history
WHERE snapshot_date > (SELECT max(snapshot_date) FROM brewpulse_dw.v_inventory_history) - 90
GROUP BY ingredient_name ORDER BY waste_cost DESC""",
             {"graph.dimensions": ["ingredient_name"], "graph.metrics": ["waste_cost"]}, (11, 0, 10, 8)),
            ("Waste % by branch (perishables)", "bar", """
SELECT branch_code, ingredient_name, round(sum(wasted_qty) / (sum(used_qty) + sum(wasted_qty)) * 100, 2) AS waste_pct
FROM brewpulse_dw.v_inventory_history
WHERE ingredient_name IN ('Fresh milk', 'Croissant', 'Banana cake', 'Chicken sandwich', 'Lemon')
GROUP BY branch_code, ingredient_name ORDER BY branch_code""",
             {"graph.dimensions": ["branch_code", "ingredient_name"], "graph.metrics": ["waste_pct"]}, (11, 10, 14, 8)),
            ("Coffee beans used per day (kg) · last 90 days", "line", """
SELECT snapshot_date, branch_code, round(sum(used_qty) / 1000, 2) AS beans_kg
FROM brewpulse_dw.v_inventory_history
WHERE ingredient_name = 'Coffee beans'
  AND snapshot_date > (SELECT max(snapshot_date) FROM brewpulse_dw.v_inventory_history) - 90
GROUP BY snapshot_date, branch_code ORDER BY snapshot_date""",
             {"graph.dimensions": ["snapshot_date", "branch_code"], "graph.metrics": ["beans_kg"]}, (19, 0, 24, 7)),
        ],
    },
    {
        "name": "4 · Anomalies & risk",
        "description": "Unusual transactions detected in real time by the stream processor.",
        "cards": [
            ("High-severity alerts · 24h", "scalar", """
SELECT countIf(severity = 'high') AS high_alerts FROM brewpulse_dw.alerts FINAL
WHERE event_time >= now() - INTERVAL 24 HOUR""", {}, (0, 0, 6, 3)),
            ("All alerts · 24h", "scalar", """
SELECT count() AS alerts FROM brewpulse_dw.alerts FINAL WHERE event_time >= now() - INTERVAL 24 HOUR""", {},
             (0, 6, 6, 3)),
            ("Money at risk · 24h (large, discounted, refunded orders)", "scalar", """
SELECT round(sumIf(o.total_amount, a.rule IN ('LARGE_ORDER', 'REFUND_OR_VOID'))
           + sumIf(o.discount_amount, a.rule = 'HEAVY_DISCOUNT'), 2) AS at_risk
FROM brewpulse_dw.alerts AS a FINAL
INNER JOIN (SELECT order_id, total_amount, discount_amount FROM brewpulse_dw.rt_orders FINAL) AS o
    ON o.order_id = a.order_id
WHERE a.event_time >= now() - INTERVAL 24 HOUR""",
             {"column_settings": {'["name","at_risk"]': {"prefix": "$"}}}, (0, 12, 12, 3)),
            ("Alerts by rule and severity", "bar", """
SELECT rule, severity, count() AS alerts FROM brewpulse_dw.alerts FINAL
GROUP BY rule, severity ORDER BY alerts DESC""",
             {"graph.dimensions": ["rule", "severity"], "graph.metrics": ["alerts"], "stackable.stack_type": "stacked"},
             (3, 0, 12, 7)),
            ("Alerts by branch", "bar", """
SELECT branch_code, rule, count() AS alerts FROM brewpulse_dw.v_alerts
WHERE branch_code != '' GROUP BY branch_code, rule ORDER BY branch_code""",
             {"graph.dimensions": ["branch_code", "rule"], "graph.metrics": ["alerts"], "stackable.stack_type": "stacked"},
             (3, 12, 12, 7)),
            ("Latest alerts", "table", """
SELECT event_time_local AS at, severity, rule, branch_code, employee_name, order_id, message
FROM brewpulse_dw.v_alerts ORDER BY event_time DESC LIMIT 100""", {}, (10, 0, 24, 8)),
            ("Employees with the most refunds and voids (live)", "table", """
SELECT b.branch_code, e.full_name AS employee, e.role,
       countIf(o.status = 'refunded') AS refunds, countIf(o.status = 'voided') AS voids,
       round(sumIf(o.total_amount, o.status IN ('refunded', 'voided')), 2) AS value
FROM (SELECT * FROM brewpulse_dw.rt_orders FINAL) AS o
LEFT JOIN (SELECT * FROM brewpulse_dw.dim_employee FINAL) AS e ON e.employee_id = o.employee_id
LEFT JOIN (SELECT * FROM brewpulse_dw.dim_branch FINAL) AS b ON b.branch_id = o.branch_id
GROUP BY b.branch_code, employee, e.role HAVING refunds + voids > 0
ORDER BY refunds + voids DESC LIMIT 15""", {}, (18, 0, 12, 7)),
            ("Historical refund rate by branch (monthly %)", "line", """
SELECT toStartOfMonth(sale_date) AS month, branch_code, round(sum(refunds) / sum(orders) * 100, 2) AS refund_pct
FROM brewpulse_dw.v_branch_daily GROUP BY month, branch_code ORDER BY month""",
             {"graph.dimensions": ["month", "branch_code"], "graph.metrics": ["refund_pct"]}, (18, 12, 12, 7)),
        ],
    },
    {
        "name": "5 · Data pipeline & quality",
        "description": "Is the data trustworthy? Stream throughput and latency, batch data quality, reconciliation.",
        "cards": [
            ("Data quality score (rows kept)", "scalar", """
SELECT round(sum(rows_loaded) / sum(rows_in) * 100, 2) AS dq_score
FROM brewpulse_dw.etl_file_manifest FINAL""",
             {"column_settings": {'["name","dq_score"]': {"suffix": "%"}}}, (0, 0, 6, 3)),
            ("Rows repaired by the batch cleaner", "scalar", """
SELECT countIf(action = 'fixed') AS rows_fixed FROM brewpulse_dw.dq_issues""", {}, (0, 6, 6, 3)),
            ("Average stream latency · last 15 min (ms)", "scalar", """
SELECT round(sum(lag_ms_sum) / sum(events)) AS avg_latency_ms
FROM brewpulse_dw.cdc_throughput_minute WHERE minute >= now() - INTERVAL 15 MINUTE""", {}, (0, 12, 6, 3)),
            ("Reconciliation status (latest run)", "scalar", """
SELECT concat(toString(countIf(status = 'MATCH')), ' match / ', toString(countIf(status = 'DRIFT')), ' drift') AS recon
FROM brewpulse_dw.recon_daily FINAL WHERE run_at = (SELECT max(run_at) FROM brewpulse_dw.recon_daily)""", {},
             (0, 18, 6, 3)),
            ("CDC events per minute · last 2 hours", "line", """
SELECT minute_local, events FROM brewpulse_dw.v_pipeline_minute
WHERE minute >= now() - INTERVAL 2 HOUR ORDER BY minute_local""",
             {"graph.dimensions": ["minute_local"], "graph.metrics": ["events"]}, (3, 0, 12, 7)),
            ("End-to-end latency per minute (ms)", "line", """
SELECT minute_local, avg_latency_ms, max_latency_ms FROM brewpulse_dw.v_pipeline_minute
WHERE minute >= now() - INTERVAL 2 HOUR ORDER BY minute_local""",
             {"graph.dimensions": ["minute_local"], "graph.metrics": ["avg_latency_ms", "max_latency_ms"]},
             (3, 12, 12, 7)),
            ("Data quality issues found in the historical exports", "bar", """
SELECT issue, action, count() AS rows FROM brewpulse_dw.dq_issues
GROUP BY issue, action ORDER BY rows DESC""",
             {"graph.dimensions": ["issue", "action"], "graph.metrics": ["rows"], "stackable.stack_type": "stacked"},
             (10, 0, 12, 7)),
            ("Files loaded by the batch pipeline", "table", """
SELECT source_file, rows_in, rows_loaded, rows_rejected,
       round(rows_loaded / rows_in * 100, 2) AS kept_pct, batch_id, loaded_at
FROM brewpulse_dw.etl_file_manifest FINAL ORDER BY source_file""", {}, (10, 12, 12, 7)),
            ("Reconciliation: PostgreSQL vs ClickHouse stream", "table", """
SELECT business_date, b.branch_code, pg_orders, ch_orders, pg_revenue, ch_revenue, status, run_at
FROM brewpulse_dw.recon_daily AS r FINAL
LEFT JOIN (SELECT * FROM brewpulse_dw.dim_branch FINAL) AS b ON b.branch_id = r.branch_id
ORDER BY business_date DESC, b.branch_code""", {}, (17, 0, 12, 7)),
            ("Batch run log", "table", """
SELECT started_at, step, status, rows_read, rows_written, message
FROM brewpulse_dw.etl_audit ORDER BY started_at DESC LIMIT 50""", {}, (17, 12, 12, 7)),
        ],
    },
]
