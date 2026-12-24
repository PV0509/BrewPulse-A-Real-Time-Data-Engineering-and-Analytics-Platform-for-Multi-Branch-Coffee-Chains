"""BrewPulse Live Ops Board: a second-by-second view of the chain.

Metabase is the analyst's tool (history, slicing, comparisons). The Live Ops
Board is the shift manager's screen: what is selling right now, which branch
is busy, what is running out, what looks suspicious, and whether the data
pipeline itself is healthy. Updates are pushed with Server-Sent Events.
"""

import asyncio
import json
import math
import mimetypes
import os
import re
import threading
import urllib.request
from datetime import UTC, date, datetime
from decimal import Decimal

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse

from common.config import clickhouse_client, env
from liveboard import auth, branches, console, consumers, orders
from liveboard.auth import COOKIE, TTL_SECONDS, User, current_user, require, scope_branch
from telegram_bot import links as telegram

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
    if isinstance(value, float) and not math.isfinite(value):
        return None  # e.g. the average ticket before the first sale; NaN is not valid JSON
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


def snapshot(branch=None):
    """branch: None for the whole chain, or {"id", "code", "name"} to see one branch only."""
    bid = int(branch["id"]) if branch else None
    only = f"AND branch_id = {bid}" if bid else ""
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
        WHERE toDate(toTimeZone(ordered_at, 'Asia/Phnom_Penh')) = toDate(now(), 'Asia/Phnom_Penh') {only}
    """)[0]
    branch_rows = rows(f"""
        WITH o AS ({LIVE_ORDERS})
        SELECT b.branch_code AS code, b.branch_name AS name, b.city AS city,
               countIf(o.status = 'completed') AS orders,
               round(sumIf(o.total_amount, o.status = 'completed'), 2) AS revenue,
               countIf(o.status = 'completed' AND o.ordered_at >= now64(3) - INTERVAL 5 MINUTE) AS last_5m
        FROM (SELECT * FROM brewpulse_dw.dim_branch FINAL) AS b
        LEFT JOIN (SELECT * FROM o WHERE toDate(toTimeZone(ordered_at, 'Asia/Phnom_Penh')) = toDate(now(), 'Asia/Phnom_Penh')) AS o
            ON o.branch_id = b.branch_id
        WHERE 1 {only.replace("branch_id", "b.branch_id")}
        GROUP BY code, name, city
        ORDER BY revenue DESC
    """)
    payments = rows(f"""
        WITH o AS ({LIVE_ORDERS})
        SELECT multiIf(payment_method = 'cash', 'cash', payment_method IN ('aba_qr', 'wing'), 'qr', 'other') AS method,
               count() AS orders, round(sum(total_amount), 2) AS revenue,
               countIf(customer_id > 0) AS members, countIf(customer_id = 0) AS walk_ins
        FROM o
        WHERE status = 'completed'
          AND toDate(toTimeZone(ordered_at, 'Asia/Phnom_Penh')) = toDate(now(), 'Asia/Phnom_Penh') {only}
        GROUP BY method ORDER BY method
    """)
    per_minute = rows(f"""
        WITH o AS ({LIVE_ORDERS})
        SELECT toStartOfMinute(toTimeZone(ordered_at, 'Asia/Phnom_Penh')) AS minute,
               countIf(status = 'completed') AS orders,
               round(sumIf(total_amount, status = 'completed'), 2) AS revenue
        FROM o
        WHERE ordered_at >= now64(3) - INTERVAL 30 MINUTE {only}
        GROUP BY minute ORDER BY minute
    """)
    top_products = rows(f"""
        SELECT p.product_name AS product, sum(i.quantity) AS qty
        FROM (SELECT * FROM brewpulse_dw.rt_order_items FINAL WHERE _deleted = 0) AS i
        INNER JOIN (SELECT order_id FROM brewpulse_dw.rt_orders FINAL
                    WHERE status = 'completed' AND ordered_at >= now64(3) - INTERVAL 1 HOUR {only}) AS o
            ON o.order_id = i.order_id
        LEFT JOIN brewpulse_dw.v_product_current AS p ON p.product_id = i.product_id
        GROUP BY product ORDER BY qty DESC LIMIT 6
    """)
    alerts = rows(f"""
        SELECT rule, severity, message, branch_code,
               formatDateTime(event_time_local, '%H:%i:%S') AS at
        FROM brewpulse_dw.v_alerts
        WHERE 1 {only}
        ORDER BY event_time DESC LIMIT 12
    """)
    alert_counts = rows(f"""
        SELECT severity, count() AS n FROM brewpulse_dw.alerts FINAL
        WHERE event_time >= now64(3) - INTERVAL 1 HOUR {only} GROUP BY severity
    """)
    stock = rows(f"""
        SELECT branch_code, ingredient_name, unit, round(on_hand) AS on_hand, round(reorder_point) AS reorder_point,
               stock_status, minutes_to_stockout
        FROM brewpulse_dw.v_inventory_status
        WHERE (stock_status != 'OK' OR minutes_to_stockout < 60) {only}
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
    pipeline["consumers"] = consumers.status()
    return clean({
        "generated_at": datetime.now(UTC).isoformat(),
        "today": today, "branches": branch_rows, "payments": payments, "per_minute": per_minute, "top_products": top_products,
        "alerts": alerts, "alert_counts": {a["severity"]: a["n"] for a in alert_counts},
        "stock": stock, "pipeline": pipeline, "batch": batch, "recon": recon,
        "scope": branch["code"] if branch else "ALL",
    })


def connector_state():
    try:
        with urllib.request.urlopen(f"{CONNECT_URL}/connectors/brewpulse-postgres-source/status", timeout=2) as r:
            status = json.loads(r.read())
        tasks = [t["state"] for t in status.get("tasks", [])]
        return tasks[0] if tasks else status["connector"]["state"]
    except Exception:  # noqa: BLE001
        return "UNREACHABLE"


def trends(branch=None, days=None):
    """30-day branch history (batch + live) and the 7-day seasonal-naive forecast.

    days limits a role to its last few days; the forecast is built from 4 weeks, so it is left out then.
    """
    since = (lambda back: f"toDate(now(), 'Asia/Phnom_Penh') - {int(days) - 1}" if days else f"today() - {back}")
    only = f"AND branch_id = {int(branch['id'])}" if branch else ""
    code = f"WHERE branch_code = '{branch['code']}'" if branch else ""
    daily = rows(f"""
        SELECT sale_date AS day, branch_code AS code, revenue, orders, avg_ticket
        FROM brewpulse_dw.v_branch_daily
        WHERE sale_date >= {since(30)} {only}
        ORDER BY day, code
    """)
    forecast = [] if days else rows(f"""
        SELECT forecast_date AS day, branch_code AS code, forecast_revenue AS revenue, forecast_orders AS orders
        FROM brewpulse_dw.v_forecast_7d {code} ORDER BY day, code
    """)
    hourly = rows(f"""
        SELECT day_of_week AS dow, sale_hour AS hour, round(sum(net_revenue), 2) AS revenue
        FROM brewpulse_dw.v_sales
        WHERE sale_date >= {since(28)} {only}
        GROUP BY dow, hour ORDER BY dow, hour
    """)
    return clean({"daily": daily, "forecast": forecast, "hourly": hourly})




# ============================================================================ API
# Every data endpoint needs a login. Branch managers and sellers only ever get their own
# branch (scope_branch ignores what they ask for); the super admin can pick any or all.

@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/login")
def api_login(response: Response, body: dict = Body(...)):
    user = auth.login(body.get("username", ""), body.get("password", ""))
    set_session(response, user)
    return me_payload(user)


@app.post("/api/me/password")
def api_change_password(response: Response, body: dict = Body(...), user: User = Depends(current_user)):
    auth.change_password(user, str(body.get("current", "")), str(body.get("new", "")))
    set_session(response, user)  # the old cookie stops working, here and on every other device
    return {"ok": True}


@app.get("/api/me/telegram")
def api_telegram(user: User = Depends(current_user)):
    return telegram.status(user)


@app.post("/api/me/telegram/code")
def api_telegram_code(user: User = Depends(current_user)):
    return {"code": telegram.new_code(user), "minutes": telegram.CODE_MINUTES}


@app.post("/api/me/telegram/disconnect")
def api_telegram_disconnect(user: User = Depends(current_user)):
    telegram.disconnect(user.id)
    return {"ok": True}


def set_session(response: Response, user: User):
    response.set_cookie(COOKIE, auth.session_token(user), max_age=TTL_SECONDS, httponly=True, samesite="lax",
                        secure=env("COOKIE_SECURE", "false").lower() == "true", path="/")


@app.post("/api/logout")
def api_logout(response: Response):
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


def me_payload(user: User):
    out = user.public()
    out["branches"] = auth.branches() if user.can("all_branches") else []
    return out


@app.get("/api/me")
def api_me(user: User = Depends(current_user)):
    return me_payload(user)


@app.get("/api/snapshot")
def api_snapshot(branch: str | None = None, user: User = Depends(require("view_board"))):
    return snapshot(scope_branch(user, branch))


@app.get("/api/stream")
async def api_stream(branch: str | None = None, user: User = Depends(require("view_board"))):
    scope = scope_branch(user, branch)

    async def events():
        while True:
            try:
                data = await asyncio.to_thread(snapshot, scope)
                yield f"data: {json.dumps(data)}\n\n"
            except Exception as exc:  # noqa: BLE001 - keep the stream alive
                yield f"event: problem\ndata: {json.dumps({'error': str(exc)[:300]})}\n\n"
            await asyncio.sleep(2)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/trends")
def api_trends(branch: str | None = None, user: User = Depends(require("view_board"))):
    return trends(scope_branch(user, branch), user.history_days)


# ---------------------------------------------------------------- query console (managers)
@app.post("/api/query")
def api_query(body: dict = Body(...), user: User = Depends(require("run_query"))):
    # The super admin queries as bp_query_all; a branch manager as their branch's user,
    # whose row policies hide every other branch inside ClickHouse itself.
    code = None if user.can("all_branches") else user.branch_code
    sql = body.get("sql", "")
    try:
        result = console.run(sql, code)
    except HTTPException as exc:
        auth.audit(user.id, "query_failed", {"sql": sql[:2000], "error": exc.detail})
        raise
    auth.audit(user.id, "query", {"sql": sql[:2000], "rows": result["row_count"], "ms": result["elapsed_ms"]})
    result["rows"] = clean(result["rows"])
    return result


# ---------------------------------------------------------------- taking orders
@app.get("/api/menu")
def api_menu(_user: User = Depends(require("take_orders"))):
    return orders.menu()


@app.post("/api/orders")
def api_place_order(body: dict = Body(...), user: User = Depends(require("take_orders"))):
    # Branch staff always sell in their own branch; the super admin says which one.
    branch = scope_branch(user, str(body.get("branch") or ""))
    return orders.place(user, str(body.get("payment", "")), body.get("items"), str(body.get("loyalty_card") or ""),
                        branch["id"] if branch else None)


@app.get("/api/me/sales")
def api_my_sales(day: date | None = Query(None, ge=date(2020, 1, 1), le=date(2100, 1, 1)),
                 user: User = Depends(require("take_orders"))):
    return orders.my_sales(user, day)


@app.get("/api/best-sellers")
def api_best_sellers(branch: str | None = None, user: User = Depends(require("take_orders"))):
    return orders.best_sellers(scope_branch(user, branch))


# ---------------------------------------------------------------- branches (super admin)
@app.get("/api/branches")
def api_branches(_user: User = Depends(require("manage_branches"))):
    return branches.overview()


@app.post("/api/branches")
def api_create_branch(body: dict = Body(...), user: User = Depends(require("manage_branches"))):
    return branches.create(user, body)


@app.post("/api/branches/{branch_id}/manager")
def api_create_manager(branch_id: int, body: dict = Body(...), user: User = Depends(require("manage_branches"))):
    return branches.create_manager(user, branch_id, body)


# ---------------------------------------------------------------- sellers (managers)
@app.get("/api/staff")
def api_staff(branch: str | None = None, user: User = Depends(require("manage_staff"))):
    return branches.sellers(scope_branch(user, branch))


@app.post("/api/staff")
def api_create_seller(body: dict = Body(...), user: User = Depends(require("manage_staff"))):
    return branches.create_seller(user, scope_branch(user, str(body.get("branch") or "")), body)


@app.post("/api/staff/{seller_id}/active")
def api_seller_active(seller_id: int, body: dict = Body(...), user: User = Depends(require("manage_staff"))):
    return branches.set_seller_active(user, seller_id, body.get("active"))


# ---------------------------------------------------------------- refunds (sellers ask, managers decide)
@app.get("/api/refunds")
def api_refunds(branch: str | None = None, user: User = Depends(require("view_orders"))):
    return orders.refunds(scope_branch(user, branch), user.history_days)


@app.post("/api/orders/{order_id}/refund")
def api_request_refund(order_id: int, body: dict = Body(...), user: User = Depends(require("request_refund"))):
    return orders.request_refund(user, order_id, str(body.get("reason", "")))


@app.post("/api/refunds/{request_id}/decide")
def api_decide_refund(request_id: int, body: dict = Body(...), user: User = Depends(require("decide_refund"))):
    if not isinstance(body.get("approve"), bool):
        raise HTTPException(400, "Approve or reject the request")
    return orders.decide_refund(user, request_id, body["approve"])


# ---------------------------------------------------------------- orders (everyone views, managers delete)
@app.get("/api/orders")
def api_orders(branch: str | None = None, status: str = "", q: str = "", payment: str = "",
               before: int | None = None, user: User = Depends(require("view_orders"))):
    return orders.recent(scope_branch(user, branch), status, q, payment, user.history_days, before)


@app.post("/api/orders/{order_id}/delete")
def api_delete_order(order_id: int, body: dict = Body(...), user: User = Depends(require("delete_orders"))):
    return orders.delete(user, order_id, str(body.get("reason", "")))


@app.get("/api/orders/deleted")
def api_deleted_orders(branch: str | None = None, user: User = Depends(require("delete_orders"))):
    return orders.deleted(scope_branch(user, branch))


# ---------------------------------------------------------------- daily reports (managers)
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SCOPE = re.compile(r"^[A-Z0-9]{2,8}$")


def report_scopes(user: User):
    """Report scopes a user may open: the super admin every one, a branch manager their branch's."""
    return None if user.can("all_branches") else {user.branch_code}


def reports_dir():
    from reports.daily import REPORTS_DIR
    return REPORTS_DIR


@app.get("/api/reports")
def api_reports(user: User = Depends(require("view_reports"))):
    allowed, root, out = report_scopes(user), reports_dir(), []
    if not os.path.isdir(root):
        return out
    for day in sorted((d for d in os.listdir(root) if _DATE.match(d)), reverse=True)[:45]:
        for name in sorted(os.listdir(os.path.join(root, day))):
            scope, ext = os.path.splitext(name)
            if ext != ".json" or (allowed is not None and scope not in allowed):
                continue
            try:
                with open(os.path.join(root, day, name), encoding="utf-8") as fh:
                    out.append(json.load(fh))
            except (OSError, ValueError):
                continue
    # Newest day first; within a day the chain report first, then branches A-Z.
    out.sort(key=lambda r: (r["scope"] != "CHAIN", r["scope"]))
    out.sort(key=lambda r: r["date"], reverse=True)
    return out


@app.post("/api/reports/run")
async def api_reports_run(user: User = Depends(require("view_reports"))):
    from reports.daily import generate, local_today
    allowed = report_scopes(user)
    paths = await asyncio.to_thread(generate, local_today(), sorted(allowed) if allowed else None, False)
    auth.audit(user.id, "report_run", {"scopes": sorted(allowed) if allowed else "all"})
    return {"generated": [os.path.basename(p) for p in paths], "date": local_today().isoformat()}


@app.get("/reports/{day}/{scope}.html")
def report_file(day: str, scope: str, user: User = Depends(require("view_reports"))):
    allowed = report_scopes(user)
    if not _DATE.match(day) or not _SCOPE.match(scope) or (allowed is not None and scope not in allowed):
        raise HTTPException(404, "Report not found")
    date.fromisoformat(day)
    path = os.path.join(reports_dir(), day, f"{scope}.html")
    if not os.path.isfile(path):
        raise HTTPException(404, "Report not found")
    # Reports are static HTML with inline CSS and SVG: no script may run in them.
    return FileResponse(path, media_type="text/html", headers={
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:",
        "Cache-Control": "private, max-age=60"})


# ---------------------------------------------------------------- the React app
DIST = os.path.join(STATIC, "dist")


@app.get("/")
def index():
    # The React build (liveboard/web -> static/dist) wins; the plain page is the fallback.
    built = os.path.join(DIST, "index.html")
    return FileResponse(built if os.path.exists(built) else os.path.join(STATIC, "index.html"))


if os.path.isdir(os.path.join(DIST, "assets")):
    from fastapi.staticfiles import StaticFiles
    mimetypes.add_type("image/webp", ".webp")  # the slim Python image does not know it

    app.mount("/assets", StaticFiles(directory=os.path.join(DIST, "assets")), name="assets")


@app.exception_handler(HTTPException)
async def http_error(_request: Request, exc: HTTPException):
    from fastapi.responses import JSONResponse
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code, headers=exc.headers)
