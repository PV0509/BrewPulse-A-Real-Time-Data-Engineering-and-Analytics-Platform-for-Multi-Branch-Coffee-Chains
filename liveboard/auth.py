"""Logins, sessions and permission checks for the Live Ops Board API.

The session is a signed cookie (HttpOnly, SameSite=Lax) holding the user id
and a fingerprint of the password hash, so changing a password ends every other session.
Every request reloads the user, so a deactivated account or a changed role takes
effect at once. Requests that change something must also carry the X-BrewPulse
header, which a page on another site cannot add without CORS approval (CSRF guard).
"""

import hashlib
import json
import secrets
import threading
import time
from dataclasses import asdict, dataclass

from fastapi import Depends, HTTPException, Request

from common.config import env, pg_connect, setup_logging
from common.roles import HISTORY_DAYS, ROLES, can, permissions_of
from common.security import hash_password, read_token, sign_token, verify_password

log = setup_logging("auth")

COOKIE = "bp_session"
TTL_SECONDS = int(env("SESSION_HOURS", "12")) * 3600
SECRET = env("APP_SECRET", "")
if not SECRET:
    SECRET = secrets.token_urlsafe(32)
    log.warning("APP_SECRET is not set: using a random one, so everyone is logged out on restart")

_local = threading.local()
_DUMMY_HASH = hash_password("timing-equaliser")
_failures: dict[str, tuple[int, float]] = {}
MAX_FAILURES, LOCK_SECONDS = 5, 300
MIN_PASSWORD = 8


def db():
    """A per-thread PostgreSQL connection as the least-privilege app_backend role."""
    conn = getattr(_local, "pg", None)
    if conn is None or conn.closed or conn.broken:
        dsn = (f"host={env('POSTGRES_HOST', 'postgres')} port={env('POSTGRES_PORT', '5432')} "
               f"dbname={env('POSTGRES_DB', 'brewpulse_oltp')} user=app_backend "
               f"password={env('APP_DB_PASSWORD', required=True)}")
        conn = _local.pg = pg_connect(dsn, retries=3, delay=1, autocommit=True)
    return conn


@dataclass
class User:
    id: int
    username: str
    full_name: str
    role: str
    branch_id: int | None
    branch_code: str | None
    branch_name: str | None

    def can(self, permission):
        return can(self.role, permission)

    @property
    def history_days(self):
        """Days this user may look back, counting today; None means no limit."""
        return HISTORY_DAYS.get(self.role)

    def public(self):
        out = asdict(self)
        out["role_label"] = ROLES[self.role]
        out["history_days"] = self.history_days
        out["permissions"] = permissions_of(self.role)
        return out


USER_SQL = """
    SELECT u.user_id, u.username, u.full_name, u.role, u.branch_id, b.branch_code, b.branch_name, u.password_hash
    FROM app_users u LEFT JOIN branches b ON b.branch_id = u.branch_id
    WHERE {where} AND u.is_active
"""


def _load(where, value):
    with db().cursor() as cur:
        cur.execute(USER_SQL.format(where=where), (value,))
        row = cur.fetchone()
    return (User(*row[:7]), row[7]) if row else (None, None)


def user_by_id(user_id) -> User | None:
    return _load("u.user_id = %s", user_id)[0]


def audit(user_id, action, detail=None):
    try:
        with db().cursor() as cur:
            cur.execute("INSERT INTO audit_log (user_id, action, detail) VALUES (%s, %s, %s)",
                        (user_id, action, json.dumps(detail or {}, default=str)))
    except Exception as exc:  # noqa: BLE001 - never fail a request because the audit insert did
        log.warning("audit_log insert failed: %s", exc)


def check_password(key: str, password: str):
    """Return the User, or raise 401/429. Locks a username for 5 minutes after 5 bad passwords."""
    fails, until = _failures.get(key, (0, 0.0))
    if until > time.time():
        raise HTTPException(429, f"Too many attempts. Try again in {int(until - time.time()) // 60 + 1} min.")
    user, stored = _load("u.username = %s", key)
    ok = verify_password(password or "", stored or _DUMMY_HASH) and user is not None
    if not ok:
        fails += 1
        _failures[key] = (fails, time.time() + LOCK_SECONDS if fails >= MAX_FAILURES else 0.0)
        audit(user.id if user else None, "login_failed", {"username": key})
        raise HTTPException(401, "Wrong username or password")
    _failures.pop(key, None)
    return user


def login(username: str, password: str):
    user = check_password((username or "").strip().lower(), password)
    with db().cursor() as cur:
        cur.execute("UPDATE app_users SET last_login_at = now() WHERE user_id = %s", (user.id,))
    audit(user.id, "login")
    return user


def valid_password(password) -> str:
    password = str(password or "")
    if len(password) < MIN_PASSWORD:
        raise HTTPException(400, f"Password must be at least {MIN_PASSWORD} characters")
    return password


def change_password(user: User, current: str, new: str):
    new = valid_password(new)
    try:
        check_password(user.username, current)
    except HTTPException as exc:
        # 401 would tell the page that the session ended.
        raise HTTPException(400, "Current password is wrong") if exc.status_code == 401 else exc
    if new == current:
        raise HTTPException(400, "The new password must be different from the current one")
    with db().cursor() as cur:
        cur.execute("UPDATE app_users SET password_hash = %s WHERE user_id = %s", (hash_password(new), user.id))
        # A chat someone else connected must not outlive the old password.
        cur.execute("DELETE FROM telegram_links WHERE user_id = %s", (user.id,))
        cur.execute("DELETE FROM telegram_codes WHERE user_id = %s", (user.id,))
    audit(user.id, "change_password")


def _fingerprint(stored_hash: str) -> str:
    return hashlib.sha256(stored_hash.encode()).hexdigest()[:16]


def session_token(user: User):
    _, stored = _load("u.user_id = %s", user.id)
    return sign_token({"uid": user.id, "pw": _fingerprint(stored)}, SECRET, TTL_SECONDS)


def current_user(request: Request) -> User:
    payload = read_token(request.cookies.get(COOKIE, ""), SECRET)
    if not payload:
        raise HTTPException(401, "Please log in")
    user, stored = _load("u.user_id = %s", int(payload["uid"]))
    if user is None:
        raise HTTPException(401, "This account is no longer active")
    if payload.get("pw") != _fingerprint(stored):
        raise HTTPException(401, "Please log in again")
    if request.method not in ("GET", "HEAD") and request.headers.get("X-BrewPulse") != "1":
        raise HTTPException(403, "Missing X-BrewPulse header")
    return user


def require(permission):
    def check(user: User = Depends(current_user)) -> User:
        if not user.can(permission):
            raise HTTPException(403, f"Your role ({ROLES[user.role]}) cannot do this")
        return user
    return check


def branches():
    with db().cursor() as cur:
        cur.execute("SELECT branch_id, branch_code, branch_name, city FROM branches WHERE is_active ORDER BY branch_id")
        return [{"id": r[0], "code": r[1], "name": r[2], "city": r[3]} for r in cur.fetchall()]


def scope_branch(user: User, requested_code: str | None):
    """The branch a request is about: forced to the user's own branch unless they may see all.

    Returns None for "whole chain", else {"id", "code", "name"}.
    """
    if not user.can("all_branches"):
        return {"id": user.branch_id, "code": user.branch_code, "name": user.branch_name}
    if not requested_code or requested_code.upper() == "ALL":
        return None
    match = next((b for b in branches() if b["code"].upper() == requested_code.upper()), None)
    if match is None:
        raise HTTPException(404, f"Unknown branch {requested_code}")
    return match
