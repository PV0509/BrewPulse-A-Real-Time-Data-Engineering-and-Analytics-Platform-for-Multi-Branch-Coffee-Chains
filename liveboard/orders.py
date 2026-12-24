"""Taking orders, recent orders, refund requests and manager deletions (PostgreSQL, the system of record).

Deleting goes through the delete_order() database function, which re-checks the
role and branch, returns stock, and keeps a full copy in order_deletions. Taking
an order goes through place_order(), which looks up the prices itself. The web app's
role has no INSERT or DELETE right on orders at all.
"""

import psycopg
from fastapi import HTTPException
from psycopg.types.json import Jsonb

from liveboard.auth import User, db

# What a manager means by "cash" and "QR". Both ABA and Wing payments are made by scanning a QR code.
PAYMENT_GROUPS = {"cash": ["cash"], "qr": ["aba_qr", "wing"], "other": ["card", "delivery_app"]}

LIST_SQL = """
    SELECT o.order_id, o.order_number, b.branch_code, e.full_name AS employee, o.channel, o.payment_method,
           CASE WHEN o.customer_id IS NULL THEN 'walk_in' ELSE 'member' END AS customer_type,
           o.status, o.total_amount, o.discount_amount, o.ordered_at,
           coalesce(items.summary, '') AS items, coalesce(items.n, 0) AS item_count,
           EXISTS (SELECT 1 FROM refund_requests r WHERE r.order_id = o.order_id AND r.status = 'pending') AS refund_pending
    FROM orders o
    JOIN branches b ON b.branch_id = o.branch_id
    LEFT JOIN employees e ON e.employee_id = o.employee_id
    LEFT JOIN LATERAL (
        SELECT string_agg(p.product_name || ' ×' || i.quantity, ', ' ORDER BY i.order_item_id) AS summary,
               sum(i.quantity) AS n
        FROM order_items i JOIN products p ON p.product_id = i.product_id
        WHERE i.order_id = o.order_id
    ) items ON TRUE
    WHERE (%(days)s::int IS NULL OR o.ordered_at >=
           ((now() AT TIME ZONE 'Asia/Phnom_Penh')::date - (%(days)s::int - 1))::timestamp AT TIME ZONE 'Asia/Phnom_Penh')
      AND (%(before)s::bigint IS NULL OR o.order_id < %(before)s::bigint)
      AND (%(branch)s::smallint IS NULL OR o.branch_id = %(branch)s::smallint)
      AND (%(status)s = '' OR o.status = %(status)s)
      AND (%(payment)s = '' OR o.payment_method = ANY(%(methods)s::text[]))
      AND (%(q)s = '' OR o.order_number ILIKE %(like)s)
    ORDER BY o.order_id DESC
    LIMIT %(limit)s
"""


def _row(cols, r):
    out = dict(zip(cols, r))
    for k in ("total_amount", "discount_amount"):
        out[k] = float(out[k])
    out["ordered_at"] = out["ordered_at"].isoformat()
    out["item_count"] = int(out["item_count"])
    return out


def recent(branch, status="", q="", payment="", days=None, before=None, limit=80):
    """Newest first. days limits how far back to look; before (an order id) fetches the next page."""
    if payment and payment not in PAYMENT_GROUPS:
        raise HTTPException(400, f"Unknown payment type {payment}")
    params = {"branch": branch["id"] if branch else None, "status": status or "",
              "days": days, "before": before, "payment": payment or "", "methods": PAYMENT_GROUPS.get(payment, []), "q": (q or "").strip(),
              "like": f"%{(q or '').strip()}%", "limit": max(1, min(int(limit), 200))}
    with db().cursor() as cur:
        cur.execute(LIST_SQL, params)
        cols = [c.name for c in cur.description]
        return [_row(cols, r) for r in cur.fetchall()]


def http_error(exc: psycopg.Error, fallback: str):
    """The database functions raise with these SQLSTATEs; turn them into HTTP answers."""
    code = getattr(exc, "sqlstate", None)
    status = {"42501": 403, "P0002": 404, "22023": 400, "23505": 409}.get(code)
    if status is None:
        # Bad casts and out-of-range numbers (class 22) are the caller's input; the rest is ours.
        return HTTPException(400 if (code or "").startswith("22") else 500, fallback)
    return HTTPException(status, exc.diag.message_primary or fallback)


def menu():
    with db().cursor() as cur:
        cur.execute("""SELECT product_id, sku, product_name, category, size, unit_price
                       FROM products WHERE is_active
                       ORDER BY array_position(ARRAY['Coffee','Tea','Frappe','Soda','Bakery','Food'], category), product_id""")
        return [{"id": r[0], "sku": r[1], "name": r[2], "category": r[3], "size": r[4], "price": float(r[5])}
                for r in cur.fetchall()]


def place(user: User, payment: str, items, loyalty_card: str = "", branch_id=None):
    try:
        with db().cursor() as cur:
            cur.execute("SELECT order_id, order_number, total_amount, payment_method FROM place_order(%s, %s, %s, %s, %s)",
                        (user.id, payment, Jsonb(items), loyalty_card, branch_id))
            order_id, number, total, method = cur.fetchone()
    except psycopg.Error as exc:
        raise http_error(exc, "The order could not be saved") from exc
    return {"order_id": order_id, "order_number": number, "total_amount": float(total), "payment_method": method}


MY_SALES_SQL = """
    WITH d AS (SELECT coalesce(%(day)s::date, (now() AT TIME ZONE 'Asia/Phnom_Penh')::date) AS day),
    mine AS (
        SELECT o.order_id, o.payment_method, o.total_amount
        FROM d CROSS JOIN orders o JOIN app_users u ON u.employee_id = o.employee_id
        WHERE u.user_id = %(user)s AND o.status = 'completed'
          AND o.ordered_at >= d.day::timestamp AT TIME ZONE 'Asia/Phnom_Penh'
          AND o.ordered_at < (d.day + 1)::timestamp AT TIME ZONE 'Asia/Phnom_Penh'
    )
    SELECT (SELECT count(*) FROM mine),
           (SELECT coalesce(json_object_agg(payment_method, total), '{}')
            FROM (SELECT payment_method, sum(total_amount) AS total FROM mine GROUP BY 1) t),
           (SELECT coalesce(json_agg(json_build_object('name', product_name, 'qty', qty) ORDER BY qty DESC, product_name), '[]')
            FROM (SELECT p.product_name, sum(i.quantity) AS qty
                  FROM mine JOIN order_items i USING (order_id) JOIN products p USING (product_id) GROUP BY 1) t)
"""


def my_sales(user: User, day=None):
    """What this person sold on one day (today if not given), for checking the cash drawer. Refunded and voided orders do not count."""
    with db().cursor() as cur:
        cur.execute(MY_SALES_SQL, {"user": user.id, "day": day})
        count, paid, items = cur.fetchone()
    out = {k: round(sum(float(paid.get(m, 0)) for m in methods), 2) for k, methods in PAYMENT_GROUPS.items()}
    return {"orders": count, "items": items, **out, "total": round(sum(out.values()), 2)}


def best_sellers(branch, limit=5):
    """The most sold drinks this calendar month, and how many of each were sold today.
    Cups only: sellers may see this, but not revenue."""
    with db().cursor() as cur:
        cur.execute("""
            SELECT p.product_name, sum(i.quantity) AS qty,
                   coalesce(sum(i.quantity) FILTER (WHERE o.ordered_at >=
                       (now() AT TIME ZONE 'Asia/Phnom_Penh')::date::timestamp AT TIME ZONE 'Asia/Phnom_Penh'), 0) AS today
            FROM orders o JOIN order_items i USING (order_id) JOIN products p USING (product_id)
            WHERE o.status = 'completed' AND p.category NOT IN ('Bakery', 'Food')
              AND o.ordered_at >= date_trunc('month', now() AT TIME ZONE 'Asia/Phnom_Penh') AT TIME ZONE 'Asia/Phnom_Penh'
              AND (%(branch)s::smallint IS NULL OR o.branch_id = %(branch)s::smallint)
            GROUP BY 1 ORDER BY qty DESC, 1 LIMIT %(limit)s""", {"branch": branch["id"] if branch else None, "limit": limit})
        return [{"name": name, "qty": int(qty), "today": int(today)} for name, qty, today in cur.fetchall()]


def refunds(branch, days=None, limit=50):
    """Refund requests, the ones waiting for a decision first."""
    with db().cursor() as cur:
        cur.execute("""
            SELECT r.request_id, r.order_number, b.branch_code, r.total_amount, r.reason, r.status,
                   a.full_name AS requested_by, r.requested_at, d.full_name AS decided_by, r.decided_at
            FROM refund_requests r
            JOIN branches b ON b.branch_id = r.branch_id
            JOIN app_users a ON a.user_id = r.requested_by
            LEFT JOIN app_users d ON d.user_id = r.decided_by
            WHERE (%(branch)s::smallint IS NULL OR r.branch_id = %(branch)s::smallint)
              AND (%(days)s::int IS NULL OR (r.requested_at AT TIME ZONE 'Asia/Phnom_Penh')::date
                                            > (now() AT TIME ZONE 'Asia/Phnom_Penh')::date - %(days)s::int)
            ORDER BY r.status = 'pending' DESC, r.requested_at DESC LIMIT %(limit)s""",
                    {"branch": branch["id"] if branch else None, "days": days, "limit": limit})
        cols = [c.name for c in cur.description]
        out = [dict(zip(cols, r)) for r in cur.fetchall()]
    for row in out:
        row["total_amount"] = float(row["total_amount"])
        row["requested_at"] = row["requested_at"].isoformat()
        row["decided_at"] = row["decided_at"].isoformat() if row["decided_at"] else None
    return out


def _refund_call(sql, args, fallback):
    try:
        with db().cursor() as cur:
            cur.execute(f"SELECT request_id, order_number, status FROM {sql}", args)
            return dict(zip(("request_id", "order_number", "status"), cur.fetchone()))
    except psycopg.Error as exc:
        raise http_error(exc, fallback) from exc


def request_refund(user: User, order_id: int, reason: str):
    return _refund_call("request_refund(%s, %s, %s)", (user.id, order_id, reason), "The request could not be saved")


def decide_refund(user: User, request_id: int, approve: bool):
    return _refund_call("decide_refund(%s, %s, %s)", (user.id, request_id, approve), "The decision could not be saved")


def delete(user: User, order_id: int, reason: str):
    try:
        with db().cursor() as cur:
            cur.execute("SELECT deletion_id, order_number, total_amount FROM delete_order(%s, %s, %s)",
                        (order_id, user.id, reason))
            deletion_id, number, total = cur.fetchone()
    except psycopg.Error as exc:
        raise http_error(exc, "Delete failed") from exc
    return {"deletion_id": deletion_id, "order_number": number, "total_amount": float(total)}


def deleted(branch, limit=50):
    with db().cursor() as cur:
        cur.execute("""
            SELECT d.deletion_id, d.order_number, b.branch_code, d.status, d.total_amount, d.ordered_at,
                   d.reason, u.full_name AS deleted_by, d.deleted_at
            FROM order_deletions d
            JOIN branches b ON b.branch_id = d.branch_id
            JOIN app_users u ON u.user_id = d.deleted_by
            WHERE (%(branch)s::smallint IS NULL OR d.branch_id = %(branch)s::smallint)
            ORDER BY d.deleted_at DESC LIMIT %(limit)s""", {"branch": branch["id"] if branch else None, "limit": limit})
        cols = [c.name for c in cur.description]
        out = []
        for r in cur.fetchall():
            row = dict(zip(cols, r))
            row["total_amount"] = float(row["total_amount"])
            row["ordered_at"] = row["ordered_at"].isoformat()
            row["deleted_at"] = row["deleted_at"].isoformat()
            out.append(row)
        return out
