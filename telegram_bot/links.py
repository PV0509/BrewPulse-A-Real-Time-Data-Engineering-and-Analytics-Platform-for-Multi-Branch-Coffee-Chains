"""Which Telegram chat belongs to which BrewPulse account.

A logged-in user asks the website for a one-time code and sends it to the bot. Nobody types a
password in Telegram. The account is looked up again for every message, so switching someone off
stops the bot for them at once.
"""

import hashlib
import secrets

from liveboard.auth import User, audit, db, user_by_id

CODE_MINUTES = 10
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"    # no 0/O or 1/I: people may have to type it
CODE_LENGTH = 10


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def status(user: User):
    with db().cursor() as cur:
        cur.execute("""SELECT (SELECT username FROM telegram_bot WHERE seen_at > now() - interval '2 minutes'),
                              EXISTS (SELECT 1 FROM telegram_links WHERE user_id = %s)""", (user.id,))
        bot, linked = cur.fetchone()
    return {"bot": bot, "linked": linked}


def new_code(user: User) -> str:
    code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
    with db().cursor() as cur:
        cur.execute("""INSERT INTO telegram_codes (user_id, code_hash, expires_at)
                       VALUES (%s, %s, now() + make_interval(mins => %s))
                       ON CONFLICT (user_id) DO UPDATE SET code_hash = excluded.code_hash,
                                                           expires_at = excluded.expires_at""",
                    (user.id, _hash(code), CODE_MINUTES))
    return code


def connect(code: str, chat_id: int) -> User | None:
    """Use up a code. One chat is one account: connecting again replaces the earlier link."""
    with db().transaction(), db().cursor() as cur:
        cur.execute("""DELETE FROM telegram_codes c USING app_users u
                       WHERE c.code_hash = %s AND c.expires_at > now() AND u.user_id = c.user_id AND u.is_active
                       RETURNING c.user_id""", (_hash(code.strip().upper()),))
        row = cur.fetchone()
        if row is None:
            return None
        cur.execute("DELETE FROM telegram_links WHERE chat_id = %s OR user_id = %s", (chat_id, row[0]))
        cur.execute("INSERT INTO telegram_links (user_id, chat_id) VALUES (%s, %s)", (row[0], chat_id))
    audit(row[0], "telegram_connect")
    return user_by_id(row[0])


def user_of(chat_id: int) -> User | None:
    with db().cursor() as cur:
        cur.execute("SELECT user_id FROM telegram_links WHERE chat_id = %s", (chat_id,))
        row = cur.fetchone()
    return user_by_id(row[0]) if row else None


def disconnect(user_id: int):
    with db().cursor() as cur:
        cur.execute("DELETE FROM telegram_codes WHERE user_id = %s", (user_id,))
        cur.execute("DELETE FROM telegram_links WHERE user_id = %s", (user_id,))
        gone = cur.rowcount
    if gone:
        audit(user_id, "telegram_disconnect")


def drop_chat(chat_id: int):
    """The person blocked the bot: stop writing to them."""
    with db().cursor() as cur:
        cur.execute("DELETE FROM telegram_links WHERE chat_id = %s", (chat_id,))


def alerts_on(user_id: int) -> bool:
    with db().cursor() as cur:
        cur.execute("SELECT alerts FROM telegram_links WHERE user_id = %s", (user_id,))
        row = cur.fetchone()
    return bool(row and row[0])


def set_alerts(user_id: int, on: bool):
    with db().cursor() as cur:
        cur.execute("UPDATE telegram_links SET alerts = %s WHERE user_id = %s", (on, user_id))


def alert_chats(branch_id: int) -> list[int]:
    """Who hears about a HIGH alert: that branch's manager and the super admin, unless they muted it."""
    with db().cursor() as cur:
        cur.execute("""SELECT l.chat_id FROM telegram_links l JOIN app_users u ON u.user_id = l.user_id
                       WHERE l.alerts AND u.is_active
                         AND (u.role = 'super_admin' OR (u.role = 'branch_manager' AND u.branch_id = %s))""",
                    (branch_id,))
        return [r[0] for r in cur.fetchall()]


def alert_names(branch_id: int, order_id: int, employee_id: int) -> dict:
    """The names behind the ids in an alert; None where there is no such order or person."""
    with db().cursor() as cur:
        cur.execute("""SELECT (SELECT branch_name FROM branches WHERE branch_id = %s),
                              (SELECT order_number FROM orders WHERE order_id = %s),
                              (SELECT full_name FROM employees WHERE employee_id = %s)""",
                    (branch_id, order_id, employee_id))
        return dict(zip(("branch", "order", "staff"), cur.fetchone()))
