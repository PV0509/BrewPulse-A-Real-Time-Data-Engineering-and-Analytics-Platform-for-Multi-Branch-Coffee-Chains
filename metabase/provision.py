"""Provision Metabase through its REST API: admin user, ClickHouse connection, dashboards.

Idempotent: re-running archives the previous BrewPulse cards/dashboards and
recreates them from metabase/dashboards.py, so the definitions live in git.
    docker compose run --rm metabase-init
"""

import os
import sys
import time

import requests

from metabase.dashboards import DASHBOARDS

MB = os.getenv("MB_URL", "http://metabase:3000")
EMAIL = os.getenv("MB_ADMIN_EMAIL", "admin@brewpulse.local")
PASSWORD = os.environ["MB_ADMIN_PASSWORD"]
DB_NAME = "BrewPulse Warehouse"
COLLECTION = "BrewPulse"

s = requests.Session()


def call(method, path, **kw):
    r = s.request(method, MB + path, timeout=60, **kw)
    if r.status_code >= 400:
        raise RuntimeError(f"{method} {path} -> {r.status_code}: {r.text[:500]}")
    return r.json() if r.text else None


def wait_ready(timeout=600):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if requests.get(MB + "/api/health", timeout=5).json().get("status") == "ok":
                return
        except Exception:  # noqa: BLE001
            pass
        time.sleep(5)
    sys.exit("Metabase did not become healthy")


def login():
    props = call("GET", "/api/session/properties")
    if not props.get("has-user-setup"):
        print("First start: creating the Metabase admin")
        call("POST", "/api/setup", json={
            "token": props["setup-token"],
            "user": {"email": EMAIL, "password": PASSWORD, "first_name": "BrewPulse", "last_name": "Admin",
                     "site_name": "BrewPulse"},
            "prefs": {"site_name": "BrewPulse", "site_locale": "en", "allow_tracking": False},
        })
    session = call("POST", "/api/session", json={"username": EMAIL, "password": PASSWORD})
    s.headers["X-Metabase-Session"] = session["id"]


def database_id():
    dbs = call("GET", "/api/database")
    dbs = dbs.get("data", dbs) if isinstance(dbs, dict) else dbs
    for db in dbs:
        if db["name"] == DB_NAME:
            return db["id"]
    details = {
        "host": os.getenv("CLICKHOUSE_HOST", "clickhouse"),
        "port": int(os.getenv("CLICKHOUSE_PORT", "8123")),
        "user": os.getenv("CLICKHOUSE_USER", "brewpulse"),
        "password": os.environ["CLICKHOUSE_PASSWORD"],
        "dbname": os.getenv("CLICKHOUSE_DATABASE", "brewpulse_dw"),
        "ssl": False,
    }
    db = call("POST", "/api/database", json={"engine": "clickhouse", "name": DB_NAME, "details": details})
    print(f"Connected Metabase to ClickHouse (database id {db['id']})")
    return db["id"]


def collection_id():
    for c in call("GET", "/api/collection"):
        if c.get("name") == COLLECTION and not c.get("archived"):
            items = call("GET", f"/api/collection/{c['id']}/items").get("data", [])
            for item in items:
                kind = {"card": "card", "dashboard": "dashboard"}.get(item["model"])
                if kind:
                    call("PUT", f"/api/{kind}/{item['id']}", json={"archived": True})
            if items:
                print(f"Archived {len(items)} previous BrewPulse item(s)")
            return c["id"]
    return call("POST", "/api/collection", json={"name": COLLECTION, "color": "#C8763A",
                                                  "description": "BrewPulse dashboards (auto-provisioned)"})["id"]


def build(db_id, coll_id):
    first = None
    for dash in DASHBOARDS:
        d = call("POST", "/api/dashboard", json={"name": dash["name"], "description": dash["description"],
                                                  "collection_id": coll_id})
        first = first or d["id"]
        dashcards = []
        for i, (title, display, sql, viz, (row, col, w, h)) in enumerate(dash["cards"]):
            card = call("POST", "/api/card", json={
                "name": title, "display": display, "collection_id": coll_id, "visualization_settings": viz,
                "dataset_query": {"type": "native", "database": db_id, "native": {"query": sql.strip()}},
            })
            dashcards.append({"id": -(i + 1), "card_id": card["id"], "row": row, "col": col, "size_x": w,
                              "size_y": h, "parameter_mappings": [], "visualization_settings": {}})
        call("PUT", f"/api/dashboard/{d['id']}", json={"dashcards": dashcards})
        print(f"Dashboard '{dash['name']}' with {len(dashcards)} cards")
    return first


def main():
    wait_ready()
    login()
    db_id = database_id()
    coll_id = collection_id()
    first = build(db_id, coll_id)
    print(f"Done. Open http://localhost:3030/dashboard/{first} (login {EMAIL})")


if __name__ == "__main__":
    main()
