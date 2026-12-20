"""Read-only SQL console for managers.

Security does not depend on this file: queries run as ClickHouse users that are
read-only (readonly=2, CONST) and, for branch managers, limited by row policies to
their own branch (see access/setup.py). The checks here only give friendlier errors
and keep the console to one plain query at a time.
"""

import re
import threading
import time

from fastapi import HTTPException

from common.config import clickhouse_client, env

MAX_SQL = 10_000
ROW_CAP = 5000
_START = re.compile(r"^\s*(SELECT|WITH|SHOW|DESCRIBE|DESC|EXPLAIN)\b", re.IGNORECASE)
_COMMENTS = re.compile(r"(--[^\n]*)|(/\*.*?\*/)", re.DOTALL)
_FORMAT = re.compile(r"\bFORMAT\s+[A-Za-z]+\s*$", re.IGNORECASE)
_OUTFILE = re.compile(r"\bINTO\s+OUTFILE\b", re.IGNORECASE)
_local = threading.local()


def query_user(branch_code):
    return f"bp_query_{branch_code.lower()}" if branch_code else "bp_query_all"


def validate(sql: str) -> str:
    text = (sql or "").strip()
    if not text:
        raise HTTPException(400, "Write a query first")
    if len(text) > MAX_SQL:
        raise HTTPException(400, f"Query is longer than {MAX_SQL:,} characters")
    body = _COMMENTS.sub(" ", text).strip().rstrip(";").strip()
    if ";" in body:
        raise HTTPException(400, "Run one statement at a time (remove the ';' in the middle)")
    if not _START.match(body):
        raise HTTPException(400, "Only read queries are allowed here: SELECT, WITH, SHOW, DESCRIBE or EXPLAIN")
    if _FORMAT.search(body) or _OUTFILE.search(body):
        raise HTTPException(400, "FORMAT and INTO OUTFILE are not available in the console")
    return body


def _client(user):
    clients = getattr(_local, "clients", None)
    if clients is None:
        clients = _local.clients = {}
    if user not in clients:
        clients[user] = clickhouse_client(retries=2, delay=1, username=user,
                                          password=env("QUERY_USER_PASSWORD", required=True))
    return clients[user]


def short_error(exc):
    """ClickHouse errors carry a stack trace and version info; keep the sentence a person needs."""
    text = str(exc)
    m = re.search(r"DB::Exception:\s*(.+?)(?:\.\s*\(([A-Z_]+)\)|\s*Stack trace|$)", text, re.DOTALL)
    if m:
        msg = " ".join(m.group(1).split())
        return f"{msg} ({m.group(2)})" if m.group(2) else msg
    return " ".join(text.split())[:400]


def run(sql: str, branch_code: str | None):
    body = validate(sql)
    started = time.perf_counter()
    try:
        result = _client(query_user(branch_code)).query(body)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - every database error goes back to the user as text
        raise HTTPException(400, short_error(exc)) from exc
    rows = result.result_rows
    return {
        "columns": list(result.column_names),
        "types": [t.name for t in result.column_types] if result.column_types else [],
        "rows": [list(r) for r in rows],
        "row_count": len(rows),
        "truncated": len(rows) >= ROW_CAP,
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
        "ran_as": query_user(branch_code),
    }
