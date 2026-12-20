"""Build the end-of-day reports: one for the whole chain and one per branch.

    python -m reports.daily                 # today's reports (Phnom Penh business date)
    python -m reports.daily --date 2026-12-19
    python -m reports.daily --scope BKK1    # one branch only

Reports are written to REPORTS_DIR/<date>/<SCOPE>.html, with a small <SCOPE>.json
summary next to each one for the report list in the Live Ops Board.
"""

import argparse
import json
import os
import urllib.request
import uuid
from datetime import date, datetime, timedelta, timezone

from common.config import clickhouse_client, env, pg_connect, setup_logging
from reports.render import render

log = setup_logging("reports")

LOCAL_TZ = timezone(timedelta(hours=7))  # Asia/Phnom_Penh: UTC+7 all year, no daylight saving
REPORTS_DIR = env("REPORTS_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "reports_out"))
DB = "brewpulse_dw"
LABELS = {"aba_qr": "ABA QR", "cash": "Cash", "card": "Card", "wing": "Wing", "delivery_app": "Delivery app"}


def local_today():
    return datetime.now(LOCAL_TZ).date()


class Collector:
    """Runs the report queries. ClickHouse for sales and alerts, PostgreSQL for manager deletions."""

    def __init__(self, ch=None, pg=None):
        self.ch = ch or clickhouse_client()
        self.pg = pg

    def q(self, sql, **params):
        result = self.ch.query(sql, parameters=params)
        return [dict(zip(result.column_names, r)) for r in result.result_rows]

    def branches(self):
        return self.q(f"SELECT branch_id AS id, branch_code AS code, branch_name AS name "
                      f"FROM {DB}.dim_branch FINAL WHERE is_active ORDER BY branch_id")

    def collect(self, day: date, branch=None):
        """branch: None for the chain, or {"id", "code", "name"}."""
        bf = "AND branch_id = {b:UInt16}" if branch else ""
        p = {"d": day, "b": branch["id"] if branch else 0}

        totals = {r["sale_date"]: r for r in self.q(f"""
            SELECT sale_date,
                   uniqExactIf((branch_id, order_ref), is_revenue)                   AS orders,
                   toFloat64(round(sum(net_revenue), 2))                             AS revenue,
                   toUInt64(sumIf(quantity, is_revenue))                             AS items,
                   round(sum(gross_profit), 2)                                       AS gross_profit,
                   toFloat64(round(sumIf(discount_amount, is_revenue), 2))           AS discounts,
                   uniqExactIf((branch_id, order_ref), order_status = 'refunded')    AS refunds,
                   uniqExactIf((branch_id, order_ref), order_status = 'voided')      AS voids
            FROM {DB}.v_sales
            WHERE sale_date IN ({{d:Date}}, {{d:Date}} - 1, {{d:Date}} - 7) {bf}
            GROUP BY sale_date""", **p)}

        def kpis(d):
            r = totals.get(d) or {}
            orders = int(r.get("orders", 0))
            revenue = float(r.get("revenue", 0))
            return {"orders": orders, "revenue": revenue, "items": int(r.get("items", 0)),
                    "gross_profit": float(r.get("gross_profit", 0)), "discounts": float(r.get("discounts", 0)),
                    "refunds": int(r.get("refunds", 0)), "voids": int(r.get("voids", 0)),
                    "avg_ticket": round(revenue / orders, 2) if orders else 0.0}

        hourly = [{"hour": int(r["hour"]), "today": float(r["today"]), "typical": float(r["typical"])} for r in self.q(f"""
            SELECT sale_hour AS hour,
                   sumIf(toFloat64(net_revenue), sale_date = {{d:Date}})       AS today,
                   sumIf(toFloat64(net_revenue), sale_date < {{d:Date}}) / 4    AS typical
            FROM {DB}.v_sales
            WHERE sale_date IN ({{d:Date}}, {{d:Date}} - 7, {{d:Date}} - 14, {{d:Date}} - 21, {{d:Date}} - 28) {bf}
            GROUP BY hour ORDER BY hour""", **p)]

        branches = []
        if not branch:
            rows = self.q(f"""
                SELECT branch_code AS code, any(branch_name) AS name,
                       toFloat64(sumIf(v.revenue, v.sale_date = {{d:Date}}))    AS revenue,
                       toUInt64(sumIf(v.orders, v.sale_date = {{d:Date}}))      AS orders,
                       toFloat64(sumIf(v.revenue, v.sale_date = {{d:Date}} - 7)) AS last_week
                FROM {DB}.v_branch_daily AS v
                WHERE v.sale_date IN ({{d:Date}}, {{d:Date}} - 7)
                GROUP BY code ORDER BY revenue DESC""", **p)
            total = sum(r["revenue"] for r in rows) or 1
            branches = [{**r, "share": r["revenue"] / total * 100,
                         "avg_ticket": r["revenue"] / r["orders"] if r["orders"] else 0} for r in rows]

        products = [{"name": r["name"], "qty": int(r["qty"]), "revenue": float(r["revenue"]),
                     "qty_label": f"{int(r['qty']):,} sold"} for r in self.q(f"""
            SELECT product_name AS name, sumIf(quantity, is_revenue) AS qty, round(sum(net_revenue), 2) AS revenue
            FROM {DB}.v_sales WHERE sale_date = {{d:Date}} {bf}
            GROUP BY name HAVING revenue > 0 ORDER BY revenue DESC LIMIT 8""", **p)]

        def mix(column):
            return [{"name": LABELS.get(str(r["name"]), str(r["name"])), "revenue": float(r["revenue"])} for r in self.q(f"""
                SELECT {column} AS name, round(sum(net_revenue), 2) AS revenue
                FROM {DB}.v_sales WHERE sale_date = {{d:Date}} {bf}
                GROUP BY name HAVING revenue > 0 ORDER BY revenue DESC""", **p)]

        by_rule = self.q(f"""
            SELECT rule, countIf(severity = 'high') AS high, countIf(severity = 'medium') AS medium,
                   countIf(severity = 'low') AS low
            FROM {DB}.v_alerts WHERE toDate(event_time_local) = {{d:Date}} {bf}
            GROUP BY rule ORDER BY high DESC, medium DESC""", **p)
        latest = [{"severity": r["severity"], "time": r["t"], "branch": r["branch_code"] or "–",
                   "rule": r["rule"], "message": r["message"]} for r in self.q(f"""
            SELECT severity, formatDateTime(event_time_local, '%H:%i') AS t, branch_code, rule, message
            FROM {DB}.v_alerts WHERE toDate(event_time_local) = {{d:Date}} {bf}
            ORDER BY severity = 'high' DESC, event_time DESC LIMIT 10""", **p)]

        stock = []
        if day == local_today():  # stock is a "right now" picture, only meaningful for today's report
            stock = [{"status": r["stock_status"], "branch": r["branch_code"], "ingredient": r["ingredient_name"],
                      "unit": r["unit"], "on_hand": float(r["on_hand"]), "reorder_point": float(r["reorder_point"]),
                      "order_qty": float(r["reorder_qty"])} for r in self.q(f"""
                SELECT stock_status, branch_code, ingredient_name, unit, on_hand, reorder_point, reorder_qty
                FROM {DB}.v_inventory_status WHERE stock_status != 'OK' {bf}
                ORDER BY stock_status = 'OUT' DESC, on_hand / nullIf(reorder_point, 0) LIMIT 12""", **p)]

        staff = [{"name": r["name"] or f"Employee {r['employee_id']}", "role": str(r["role"] or "").replace("_", " "),
                  "branch": r["branch_code"], "orders": int(r["orders"]), "revenue": float(r["revenue"]),
                  "refunds": int(r["refunds"]), "voids": int(r["voids"])} for r in self.q(f"""
            SELECT s.employee_id AS employee_id, any(e.full_name) AS name, any(e.role) AS role,
                   any(s.branch_code) AS branch_code,
                   uniqExactIf(s.order_ref, s.is_revenue) AS orders, round(sum(s.net_revenue), 2) AS revenue,
                   uniqExactIf(s.order_ref, s.order_status = 'refunded') AS refunds,
                   uniqExactIf(s.order_ref, s.order_status = 'voided') AS voids
            FROM {DB}.v_sales AS s
            LEFT JOIN (SELECT employee_id, full_name, role FROM {DB}.dim_employee FINAL) AS e
                ON e.employee_id = s.employee_id
            WHERE s.sale_date = {{d:Date}} {bf.replace('branch_id', 's.branch_id')}
            GROUP BY s.employee_id ORDER BY revenue DESC LIMIT {10 if branch else 12}""", **p)]

        quality = None
        if not branch:
            recon = self.q(f"""
                SELECT countIf(status = 'MATCH') AS m, countIf(status = 'DRIFT') AS dr FROM {DB}.recon_daily FINAL
                WHERE run_at = (SELECT max(run_at) FROM {DB}.recon_daily)""")[0]
            dq = self.q(f"SELECT count() AS n FROM {DB}.dq_issues "
                        f"WHERE toDate(toTimeZone(logged_at, 'Asia/Phnom_Penh')) = {{d:Date}}", **p)[0]["n"]
            events = self.q(f"SELECT count() AS n FROM {DB}.cdc_events "
                            f"WHERE toDate(toTimeZone(ingested_at, 'Asia/Phnom_Penh')) = {{d:Date}}", **p)[0]["n"]
            quality = {"recon_match": int(recon["m"]), "recon_drift": int(recon["dr"]), "dq_issues": int(dq),
                       "events": int(events)}

        return {
            "scope": branch["code"] if branch else "CHAIN",
            "scope_name": branch["name"] if branch else "All branches",
            "date": day.isoformat(),
            "generated_at": datetime.now(LOCAL_TZ).strftime("%d %b %Y, %H:%M"),
            "kpis": {"today": kpis(day), "yesterday": kpis(day - timedelta(days=1)),
                     "last_week": kpis(day - timedelta(days=7))},
            "hourly": hourly, "branches": branches, "products": products,
            "categories": mix("category"), "payments": mix("payment_method"),
            "alerts": {"by_rule": [{k: (int(v) if k != "rule" else v) for k, v in r.items()} for r in by_rule],
                       "latest": latest},
            "stock": stock, "staff": staff, "deletions": self.deletions(day, branch), "quality": quality,
        }

    def deletions(self, day, branch):
        if self.pg is None:
            return []
        sql = """
            SELECT to_char(d.deleted_at AT TIME ZONE 'Asia/Phnom_Penh', 'HH24:MI') AS t, d.order_number,
                   b.branch_code, d.total_amount, d.reason, u.full_name
            FROM order_deletions d
            JOIN branches b ON b.branch_id = d.branch_id
            JOIN app_users u ON u.user_id = d.deleted_by
            WHERE (d.deleted_at AT TIME ZONE 'Asia/Phnom_Penh')::date = %s
        """ + (" AND d.branch_id = %s" if branch else "") + " ORDER BY d.deleted_at"
        with self.pg.cursor() as cur:
            cur.execute(sql, (day, branch["id"]) if branch else (day,))
            return [{"time": r[0], "order_number": r[1], "branch": r[2], "total": float(r[3]), "reason": r[4],
                     "by": r[5]} for r in cur.fetchall()]


def summary(data):
    k = data["kpis"]["today"]
    week = data["kpis"]["last_week"]["revenue"]
    return {
        "date": data["date"], "scope": data["scope"], "scope_name": data["scope_name"],
        "generated_at": data["generated_at"], "revenue": k["revenue"], "orders": k["orders"],
        "change_vs_last_week": round((k["revenue"] - week) / week * 100, 1) if week else None,
        "high_alerts": sum(r["high"] for r in data["alerts"]["by_rule"]),
        "stock_issues": len(data["stock"]), "deletions": len(data["deletions"]),
    }


def save(data, out_dir=REPORTS_DIR):
    folder = os.path.join(out_dir, data["date"])
    os.makedirs(folder, exist_ok=True)
    html_path = os.path.join(folder, f"{data['scope']}.html")
    # Write to a temp file and rename, so a half-written report is never served.
    for path, content in ((html_path, render(data)),
                          (os.path.join(folder, f"{data['scope']}.json"), json.dumps(summary(data), indent=2))):
        tmp = f"{path}.{uuid.uuid4().hex}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp, path)
    return html_path


def app_db():
    """PostgreSQL as the web app's least-privilege role (read access to deletions is all we need)."""
    try:
        return pg_connect(f"host={env('POSTGRES_HOST', 'postgres')} port={env('POSTGRES_PORT', '5432')} "
                          f"dbname={env('POSTGRES_DB', 'brewpulse_oltp')} user=app_backend "
                          f"password={env('APP_DB_PASSWORD', required=True)}", retries=3, autocommit=True)
    except Exception as exc:  # noqa: BLE001 - the report still works without the deletions section
        log.warning("PostgreSQL not reachable, deletions left out: %s", exc)
        return None


def generate(day=None, scopes=None, notify=True):
    """Build reports for `day` (default: today). scopes: None = chain + every branch, or a list of codes/'CHAIN'."""
    day = day or local_today()
    collector = Collector(pg=app_db())
    branches = collector.branches()
    targets = [None] + branches
    if scopes:
        wanted = {s.upper() for s in scopes}
        targets = [b for b in targets if (b["code"] if b else "CHAIN") in wanted]
    paths = []
    for branch in targets:
        data = collector.collect(day, branch)
        paths.append(save(data))
        log.info("Report %s %s: revenue $%.2f, %d orders", day, data["scope"], data["kpis"]["today"]["revenue"],
                 data["kpis"]["today"]["orders"])
        if notify and branch is None:
            send_telegram(data, paths[-1])
    if collector.pg is not None:
        collector.pg.close()
    return paths


def send_telegram(data, path):
    """Send the chain report to the managers' Telegram chat, if one is configured."""
    token, chat = env("TELEGRAM_BOT_TOKEN", ""), env("TELEGRAM_CHAT_ID", "")
    if not (token and chat):
        return
    s = summary(data)
    change = f" ({s['change_vs_last_week']:+.1f}% vs last week)" if s["change_vs_last_week"] is not None else ""
    caption = (f"☕ BrewPulse daily report · {data['date']}\nRevenue ${s['revenue']:,.2f}{change}\n"
               f"{s['orders']:,} orders · {s['high_alerts']} high alerts · {s['stock_issues']} stock issues")
    boundary = uuid.uuid4().hex
    with open(path, "rb") as fh:
        file_bytes = fh.read()
    parts = []
    for name, value in (("chat_id", chat), ("caption", caption)):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="document"; '
                 f'filename="brewpulse-{data["date"]}.html"\r\nContent-Type: text/html\r\n\r\n'.encode())
    body = b"".join(parts) + file_bytes + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendDocument", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        urllib.request.urlopen(req, timeout=15)
        log.info("Chain report sent to Telegram")
    except Exception as exc:  # noqa: BLE001
        log.warning("Telegram delivery failed: %s", exc)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--date", type=date.fromisoformat, help="business date, default today (Phnom Penh)")
    parser.add_argument("--scope", action="append", help="CHAIN or a branch code; repeat for several")
    parser.add_argument("--no-notify", action="store_true", help="do not send to Telegram")
    args = parser.parse_args()
    for path in generate(args.date, args.scope, notify=not args.no_notify):
        print(path)


if __name__ == "__main__":
    main()
