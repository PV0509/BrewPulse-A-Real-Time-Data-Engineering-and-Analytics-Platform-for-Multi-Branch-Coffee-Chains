"""Branches and their managers (super admin), and each branch's sellers (its manager).

The rules live in create_branch(), create_branch_manager(), create_seller() and
set_seller_active() in PostgreSQL (see access/setup.py). A new branch also needs its own read-only ClickHouse user and row
policies, or its manager's query console would not work.
"""

from datetime import date

import psycopg
from fastapi import HTTPException

from access.setup import setup_clickhouse
from common.config import setup_logging
from common.security import hash_password
from liveboard.auth import User, db, valid_password
from liveboard.orders import http_error

log = setup_logging("branches")


def overview():
    with db().cursor() as cur:
        cur.execute("""
            SELECT b.branch_id, b.branch_code, b.branch_name, b.city, b.seats, b.opened_on,
                   m.full_name, m.username,
                   (SELECT count(*) FROM employees e WHERE e.branch_id = b.branch_id AND e.is_active)
            FROM branches b
            LEFT JOIN app_users m ON m.branch_id = b.branch_id AND m.role = 'branch_manager' AND m.is_active
            WHERE b.is_active ORDER BY b.branch_id""")
        return [{"id": r[0], "code": r[1], "name": r[2], "city": r[3], "seats": r[4],
                 "opened_on": r[5].isoformat(), "manager_name": r[6], "manager_username": r[7], "staff": r[8]}
                for r in cur.fetchall()]


def _query_access():
    """Returns a warning instead of failing: the branch itself is already saved."""
    try:
        setup_clickhouse(db())
        return None
    except Exception:  # noqa: BLE001 - app-init repairs this on the next start
        log.exception("ClickHouse query users not updated")
        return "Saved, but its query console is not ready yet. Restart the app-init service to finish."


def create(user: User, body: dict):
    try:
        opened = date.fromisoformat(body["opened_on"]) if body.get("opened_on") else None
        args = (float(body.get("latitude")), float(body.get("longitude")), int(body.get("seats")), opened)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, "Check the location, seats and opening date") from exc
    try:
        with db().cursor() as cur:
            cur.execute("SELECT branch_id, branch_code, branch_name FROM "
                        "create_branch(%s, %s, %s, %s, %s::numeric, %s::numeric, %s, %s)",
                        (user.id, str(body.get("code", "")), str(body.get("name", "")), str(body.get("city", "")),
                         *args))
            branch_id, code, name = cur.fetchone()
    except psycopg.Error as exc:
        raise http_error(exc, "The branch could not be saved") from exc
    return {"id": branch_id, "code": code, "name": name, "warning": _query_access()}


def create_manager(user: User, branch_id: int, body: dict):
    password = valid_password(body.get("password"))
    username = str(body.get("username", "")).strip().lower()
    try:
        with db().cursor() as cur:
            cur.execute("SELECT create_branch_manager(%s, %s, %s, %s, %s, %s)",
                        (user.id, branch_id, str(body.get("full_name", "")), username, hash_password(password),
                         body.get("replace") is True))
            user_id = cur.fetchone()[0]
    except psycopg.Error as exc:
        raise http_error(exc, "The manager could not be saved") from exc
    return {"user_id": user_id, "username": username}


# ---------------------------------------------------------------- sellers
def sellers(branch):
    with db().cursor() as cur:
        cur.execute("""
            SELECT u.user_id, u.username, u.full_name, b.branch_code, u.is_active, u.last_login_at
            FROM app_users u JOIN branches b ON b.branch_id = u.branch_id
            WHERE u.role = 'seller' AND u.employee_id IS NOT NULL
              AND (%(branch)s::smallint IS NULL OR u.branch_id = %(branch)s::smallint)
            ORDER BY b.branch_id, u.is_active DESC, u.full_name""", {"branch": branch["id"] if branch else None})
        return [{"id": r[0], "username": r[1], "full_name": r[2], "branch_code": r[3], "is_active": r[4],
                 "last_login_at": r[5].isoformat() if r[5] else None} for r in cur.fetchall()]


def create_seller(user: User, branch, body: dict):
    password = valid_password(body.get("password"))
    username = str(body.get("username", "")).strip().lower()
    try:
        with db().cursor() as cur:
            cur.execute("SELECT create_seller(%s, %s, %s, %s, %s)",
                        (user.id, branch["id"] if branch else None, str(body.get("full_name", "")), username,
                         hash_password(password)))
            return {"user_id": cur.fetchone()[0], "username": username}
    except psycopg.Error as exc:
        raise http_error(exc, "The seller could not be saved") from exc


def set_seller_active(user: User, seller_id: int, active):
    if not isinstance(active, bool):
        raise HTTPException(400, "Say whether the account is on or off")
    try:
        with db().cursor() as cur:
            cur.execute("SELECT set_seller_active(%s, %s, %s)", (user.id, seller_id, active))
            return {"username": cur.fetchone()[0], "is_active": active}
    except psycopg.Error as exc:
        raise http_error(exc, "The change could not be saved") from exc
