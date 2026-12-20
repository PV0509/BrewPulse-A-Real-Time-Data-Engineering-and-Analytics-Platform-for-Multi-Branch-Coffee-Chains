"""BrewPulse Live Ops Board: a second-by-second view of the chain.

Metabase is the analyst's tool (history, slicing, comparisons). The Live Ops
Board is the shift manager's screen: what is selling right now, which branch
is busy, what is running out, what looks suspicious, and whether the data
pipeline itself is healthy. Updates are pushed with Server-Sent Events.
"""

import asyncio
import json
import os
import threading
import urllib.request
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import FastAPI
from fastapi.responses import FileResponse, StreamingResponse

from common.config import clickhouse_client, env

app = FastAPI(title="BrewPulse Live Ops Board")
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
CONNECT_URL = env("CONNECT_URL", "http://connect:8083")
_local = threading.local()


def ch():
    if not hasattr(_local, "client"):
        _local.client = clickhouse_client()
    return _local.client


def rows(sql):
    result = ch().query(sql)
    return [dict(zip(result.column_names, r)) for r in result.result_rows]


def plain(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def clean(data):
    if isinstance(data, list):
        return [clean(x) for x in data]
    if isinstance(data, dict):
        return {k: clean(v) for k, v in data.items()}
    return plain(data)


LIVE_ORDERS = """
    SELECT * FROM brewpulse_dw.rt_orders FINAL WHERE _deleted = 0
"""


def snapshot():
    today = rows(f"""
        WITH o AS ({LIVE_ORDERS})
        SELECT
            countIf(status = 'completed')                                   AS orders,
            round(sumIf(total_amount, status = 'completed'), 2)             AS revenue,
            round(avgIf(total_amount, status = 'completed'), 2)             AS avg_ticket,
            countIf(status = 'refunded')                                    AS refunds,
            countIf(status = 'voided')                                      AS voids,
            countIf(status = 'completed' AND ordered_at >= now64(3) - INTERVAL 1 MINUTE) AS orders_last_min,
            round(sumIf(total_amount, status = 'completed' AND ordered_at >= now64(3) - INTERVAL 15 MINUTE), 2) AS revenue_15m
        FROM o
        WHERE toDate(toTimeZone(ordered_at, 'Asia/Phnom_Penh')) = toDate(now(), 'Asia/Phnom_Penh')
    """)[0]
    branches = rows(f"""
        WITH o AS ({LIVE_ORDERS})
        SELECT b.branch_code AS code, b.branch_name AS name, b.city AS city,
               countIf(o.status = 'completed') AS orders,
               round(sumIf(o.total_amount, o.status = 'completed'), 2) AS revenue,
               countIf(o.status = 'completed' AND o.ordered_at >= now64(3) - INTERVAL 5 MINUTE) AS last_5m
        FROM (SELECT * FROM brewpulse_dw.dim_branch FINAL) AS b
        LEFT JOIN (SELECT * FROM o WHERE toDate(toTimeZone(ordered_at, 'Asia/Phnom_Penh')) = toDate(now(), 'Asia/Phnom_Penh')) AS o
            ON o.branch_id = b.branch_id
        GROUP BY code, name, city
        ORDER BY revenue DESC
    """)
    per_minute = rows(f"""
        WITH o AS ({LIVE_ORDERS})
        SELECT toStartOfMinute(toTimeZone(ordered_at, 'Asia/Phnom_Penh')) AS minute,
               countIf(status = 'completed') AS orders,
               round(sumIf(total_amount, status = 'completed'), 2) AS revenue
        FROM o
        WHERE ordered_at >= now64(3) - INTERVAL 30 MINUTE
        GROUP BY minute ORDER BY minute
    """)
    top_products = rows("""
        SELECT p.product_name AS product, sum(i.quantity) AS qty
        FROM (SELECT * FROM brewpulse_dw.rt_order_items FINAL WHERE _deleted = 0) AS i
        INNER JOIN (SELECT order_id FROM brewpulse_dw.rt_orders FINAL
                    WHERE status = 'completed' AND ordered_at >= now64(3) - INTERVAL 1 HOUR) AS o
            ON o.order_id = i.order_id
        LEFT JOIN brewpulse_dw.v_product_current AS p ON p.product_id = i.product_id
        GROUP BY product ORDER BY qty DESC LIMIT 6
    """)
    alerts = rows("""
        SELECT rule, severity, message, branch_code,
               formatDateTime(event_time_local, '%H:%i:%S') AS at
        FROM brewpulse_dw.v_alerts
        ORDER BY event_time DESC LIMIT 12
    """)
    alert_counts = rows("""
        SELECT severity, count() AS n FROM brewpulse_dw.alerts FINAL
        WHERE event_time >= now64(3) - INTERVAL 1 HOUR GROUP BY severity
    """)
    stock = rows("""
        SELECT branch_code, ingredient_name, unit, round(on_hand) AS on_hand, round(reorder_point) AS reorder_point,
               stock_status, minutes_to_stockout
        FROM brewpulse_dw.v_inventory_status
        WHERE stock_status != 'OK' OR minutes_to_stockout < 60
        ORDER BY stock_status = 'OUT' DESC, stock_status = 'LOW' DESC, minutes_to_stockout ASC NULLS LAST
        LIMIT 10
    """)
    pipeline = rows("""
        SELECT sum(events) AS events_5m,
               round(sum(lag_ms_sum) / nullIf(sum(events), 0)) AS avg_latency_ms,
               max(lag_ms_max) AS max_latency_ms
        FROM brewpulse_dw.cdc_throughput_minute
        WHERE minute >= now() - INTERVAL 5 MINUTE
    """)[0]
    last_event = rows("SELECT max(ingested_at) AS t FROM brewpulse_dw.cdc_events")[0]["t"]
    batch = rows("""
        SELECT step, status, formatDateTime(toTimeZone(finished_at, 'Asia/Phnom_Penh'), '%H:%i') AS at, message
        FROM brewpulse_dw.etl_audit
        WHERE step IN ('dimensions', 'history', 'reconcile')
        ORDER BY finished_at DESC LIMIT 3
    """)
    recon = rows("""
        SELECT countIf(status = 'MATCH') AS match, countIf(status = 'DRIFT') AS drift
        FROM brewpulse_dw.recon_daily FINAL
        WHERE run_at = (SELECT max(run_at) FROM brewpulse_dw.recon_daily)
    """)[0]
    pipeline["seconds_since_event"] = (
        round((datetime.now(UTC).replace(tzinfo=None) - last_event).total_seconds(), 1) if last_event else None)
    pipeline["connector"] = connector_state()
    return clean({
        "generated_at": datetime.now(UTC).isoformat(),
        "today": today, "branches": branches, "per_minute": per_minute, "top_products": top_products,
        "alerts": alerts, "alert_counts": {a["severity"]: a["n"] for a in alert_counts},
        "stock": stock, "pipeline": pipeline, "batch": batch, "recon": recon,
    })


def connector_state():
    try:
        with urllib.request.urlopen(f"{CONNECT_URL}/connectors/brewpulse-postgres-source/status", timeout=2) as r:
            status = json.loads(r.read())
        tasks = [t["state"] for t in status.get("tasks", [])]
        return tasks[0] if tasks else status["connector"]["state"]
    except Exception:  # noqa: BLE001
        return "UNREACHABLE"


def trends():
    """30-day branch history (batch + live) and the 7-day seasonal-naive forecast."""
    daily = rows("""
        SELECT sale_date AS day, branch_code AS code, revenue, orders, avg_ticket
        FROM brewpulse_dw.v_branch_daily
        WHERE sale_date >= today() - 30
        ORDER BY day, code
    """)
    forecast = rows("""
        SELECT forecast_date AS day, branch_code AS code, forecast_revenue AS revenue, forecast_orders AS orders
        FROM brewpulse_dw.v_forecast_7d ORDER BY day, code
    """)
    hourly = rows("""
        SELECT day_of_week AS dow, sale_hour AS hour, round(sum(net_revenue), 2) AS revenue
        FROM brewpulse_dw.v_sales
        WHERE sale_date >= today() - 28
        GROUP BY dow, hour ORDER BY dow, hour
    """)
    return clean({"daily": daily, "forecast": forecast, "hourly": hourly})


@app.get("/api/trends")
def api_trends():
    return trends()


DIST = os.path.join(STATIC, "dist")


@app.get("/")
def index():
    # The React build (liveboard/web -> static/dist) wins; the plain page is the fallback.
    built = os.path.join(DIST, "index.html")
    return FileResponse(built if os.path.exists(built) else os.path.join(STATIC, "index.html"))


if os.path.isdir(os.path.join(DIST, "assets")):
    from fastapi.staticfiles import StaticFiles

    app.mount("/assets", StaticFiles(directory=os.path.join(DIST, "assets")), name="assets")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/snapshot")
def api_snapshot():
    return snapshot()


@app.get("/api/stream")
async def api_stream():
    async def events():
        while True:
            try:
                data = await asyncio.to_thread(snapshot)
                yield f"data: {json.dumps(data)}\n\n"
            except Exception as exc:  # noqa: BLE001 - keep the stream alive
                yield f"event: problem\ndata: {json.dumps({'error': str(exc)[:300]})}\n\n"
            await asyncio.sleep(2)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
