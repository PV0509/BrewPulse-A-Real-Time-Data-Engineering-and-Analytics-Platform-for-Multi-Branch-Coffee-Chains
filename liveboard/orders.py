"""Recent orders and manager deletions (PostgreSQL, the system of record).

Deleting goes through the delete_order() database function, which re-checks the
role and branch, returns stock, and keeps a full copy in order_deletions. The web
app's role has no DELETE right on orders at all.
"""

import psycopg
from fastapi import HTTPException

from liveboard.auth import User, db

LIST_SQL = """
    SELECT o.order_id, o.order_number, b.branch_code, e.full_name AS employee, o.channel, o.payment_method,
           o.status, o.total_amount, o.discount_amount, o.ordered_at,
           coalesce(items.summary, '') AS items, coalesce(items.n, 0) AS item_count
    FROM orders o
    JOIN branches b ON b.branch_id = o.branch_id
    LEFT JOIN employees e ON e.employee_id = o.employee_id
    LEFT JOIN LATERAL (
        SELECT string_agg(p.product_name || ' ×' || i.quantity, ', ' ORDER BY i.order_item_id) AS summary,
               sum(i.quantity) AS n
        FROM order_items i JOIN products p ON p.product_id = i.product_id
        WHERE i.order_id = o.order_id
    ) items ON TRUE
    WHERE o.ordered_at >= now() - interval '2 days'
      AND (%(branch)s::smallint IS NULL OR o.branch_id = %(branch)s::smallint)
      AND (%(status)s = '' OR o.status = %(status)s)
      AND (%(q)s = '' OR o.order_number ILIKE %(like)s)
    ORDER BY o.ordered_at DESC
    LIMIT %(limit)s
"""


def _row(cols, r):
    out = dict(zip(cols, r))
    for k in ("total_amount", "discount_amount"):
        out[k] = float(out[k])
    out["ordered_at"] = out["ordered_at"].isoformat()
    out["item_count"] = int(out["item_count"])
    return out


def recent(branch, status="", q="", limit=80):
    params = {"branch": branch["id"] if branch else None, "status": status or "", "q": (q or "").strip(),
              "like": f"%{(q or '').strip()}%", "limit": max(1, min(int(limit), 200))}
    with db().cursor() as cur:
        cur.execute(LIST_SQL, params)
        cols = [c.name for c in cur.description]
        return [_row(cols, r) for r in cur.fetchall()]


def delete(user: User, order_id: int, reason: str):
    try:
        with db().cursor() as cur:
            cur.execute("SELECT deletion_id, order_number, total_amount FROM delete_order(%s, %s, %s)",
                        (order_id, user.id, reason))
            deletion_id, number, total = cur.fetchone()
    except psycopg.Error as exc:
        code = getattr(exc, "sqlstate", None)
        message = exc.diag.message_primary if getattr(exc, "diag", None) else str(exc)
        status = {"42501": 403, "P0002": 404, "22023": 400}.get(code, 500)
        raise HTTPException(status, message or "Delete failed") from exc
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
