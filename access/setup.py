"""Set up logins and permissions. Idempotent: the app-init service runs it on every start.

PostgreSQL
  * app_users        the people who log in (head manager, branch managers, sellers)
  * order_deletions  every deleted order, who deleted it and why (full copy of the order)
  * audit_log        logins, queries and deletions
  * delete_order()   the ONLY way to delete an order; checks role and branch itself
  * app_backend      the role the web app connects as: it can read, log and call
                     delete_order(), but cannot DELETE from orders directly

ClickHouse (query console)
  * bp_query_all       read-only, every row          -> head manager
  * bp_query_<branch>  read-only, row policies keep it to one branch -> branch managers
  Both are readonly=2 with capped run time and result size.
"""

import psycopg
from psycopg import sql

from common.config import clickhouse_client, env, pg_connect, pg_dsn, setup_logging
from common.security import hash_password

log = setup_logging("app-init")

APP_DB_USER = "app_backend"

PG_SCHEMA = """
CREATE TABLE IF NOT EXISTS app_users (
    user_id        SERIAL PRIMARY KEY,
    username       TEXT        NOT NULL UNIQUE CHECK (username = lower(username)),
    full_name      TEXT        NOT NULL,
    role           TEXT        NOT NULL CHECK (role IN ('head_manager', 'branch_manager', 'seller')),
    branch_id      SMALLINT    REFERENCES branches(branch_id),
    employee_id    INT         REFERENCES employees(employee_id),
    password_hash  TEXT        NOT NULL,
    is_active      BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_login_at  TIMESTAMPTZ,
    CHECK (role = 'head_manager' OR branch_id IS NOT NULL)
);
-- Exactly one head manager, and at most one manager per branch.
CREATE UNIQUE INDEX IF NOT EXISTS uq_one_head_manager ON app_users ((role)) WHERE role = 'head_manager';
CREATE UNIQUE INDEX IF NOT EXISTS uq_one_manager_per_branch ON app_users (branch_id) WHERE role = 'branch_manager';

CREATE TABLE IF NOT EXISTS order_deletions (
    deletion_id    BIGSERIAL PRIMARY KEY,
    order_id       BIGINT        NOT NULL,
    order_number   TEXT          NOT NULL,
    branch_id      SMALLINT      NOT NULL,
    status         TEXT          NOT NULL,
    total_amount   NUMERIC(10,2) NOT NULL,
    ordered_at     TIMESTAMPTZ   NOT NULL,
    order_row      JSONB         NOT NULL,
    items          JSONB         NOT NULL,
    reason         TEXT          NOT NULL,
    deleted_by     INT           NOT NULL REFERENCES app_users(user_id),
    deleted_at     TIMESTAMPTZ   NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_order_deletions_time ON order_deletions (deleted_at);

CREATE TABLE IF NOT EXISTS audit_log (
    audit_id   BIGSERIAL PRIMARY KEY,
    user_id    INT         REFERENCES app_users(user_id),
    action     TEXT        NOT NULL,
    detail     JSONB       NOT NULL DEFAULT '{}'::jsonb,
    at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_audit_log_time ON audit_log (at);

-- Delete one order on behalf of a logged-in user. Runs as its owner (SECURITY DEFINER),
-- so the web app never needs DELETE rights on orders. The rules live here, in the database:
--   * only managers may delete; a branch manager only in their own branch
--   * a reason is required
--   * a completed order gives its ingredients back (it is treated as never made);
--     voided orders already did, refunded drinks were made, so neither returns stock
--   * a full copy of the order and its items is kept in order_deletions
-- The DELETE then flows to the warehouse through Debezium like any other change.
CREATE OR REPLACE FUNCTION delete_order(p_order_id BIGINT, p_user_id INT, p_reason TEXT)
RETURNS order_deletions
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    u  app_users;
    o  orders;
    d  order_deletions;
BEGIN
    SELECT * INTO u FROM app_users WHERE user_id = p_user_id AND is_active;
    IF NOT FOUND OR u.role NOT IN ('head_manager', 'branch_manager') THEN
        RAISE EXCEPTION 'Only managers can delete orders' USING ERRCODE = '42501';
    END IF;
    IF length(btrim(coalesce(p_reason, ''))) < 3 THEN
        RAISE EXCEPTION 'A reason is required' USING ERRCODE = '22023';
    END IF;

    SELECT * INTO o FROM orders WHERE order_id = p_order_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Order % does not exist', p_order_id USING ERRCODE = 'P0002';
    END IF;
    IF u.role = 'branch_manager' AND o.branch_id <> u.branch_id THEN
        RAISE EXCEPTION 'You can only delete orders from your own branch' USING ERRCODE = '42501';
    END IF;

    IF o.status = 'completed' THEN
        INSERT INTO inventory_movements (branch_id, ingredient_id, movement_type, quantity_change, reference_order_id)
        SELECT o.branch_id, r.ingredient_id, 'void_return', r.quantity * i.quantity, o.order_id
        FROM order_items i JOIN recipes r ON r.product_id = i.product_id
        WHERE i.order_id = o.order_id;
    END IF;

    INSERT INTO order_deletions (order_id, order_number, branch_id, status, total_amount, ordered_at,
                                 order_row, items, reason, deleted_by)
    SELECT o.order_id, o.order_number, o.branch_id, o.status, o.total_amount, o.ordered_at,
           to_jsonb(o),
           coalesce((SELECT jsonb_agg(to_jsonb(i) ORDER BY i.order_item_id) FROM order_items i
                     WHERE i.order_id = o.order_id), '[]'::jsonb),
           btrim(p_reason), u.user_id
    RETURNING * INTO d;

    DELETE FROM order_items WHERE order_id = o.order_id;
    DELETE FROM orders WHERE order_id = o.order_id;

    INSERT INTO audit_log (user_id, action, detail)
    VALUES (u.user_id, 'delete_order',
            jsonb_build_object('order_id', o.order_id, 'order_number', o.order_number,
                               'branch_id', o.branch_id, 'total', o.total_amount, 'reason', btrim(p_reason)));
    RETURN d;
END $$;
REVOKE ALL ON FUNCTION delete_order(BIGINT, INT, TEXT) FROM PUBLIC;
"""

PG_GRANTS = """
GRANT CONNECT ON DATABASE {db} TO app_backend;
GRANT USAGE ON SCHEMA public TO app_backend;
GRANT SELECT ON branches, employees, products, orders, order_items, order_deletions TO app_backend;
GRANT SELECT, UPDATE ON app_users TO app_backend;
GRANT SELECT, INSERT ON audit_log TO app_backend;
GRANT USAGE ON SEQUENCE audit_log_audit_id_seq TO app_backend;
GRANT EXECUTE ON FUNCTION delete_order(BIGINT, INT, TEXT) TO app_backend;
"""


def setup_postgres():
    password = env("APP_DB_PASSWORD", required=True)
    default_pw = env("DEMO_USER_PASSWORD", required=True)
    conn = pg_connect(pg_dsn(), autocommit=True)
    with conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (APP_DB_USER,))
        verb = "ALTER" if cur.fetchone() else "CREATE"
        cur.execute(sql.SQL("{} ROLE {} WITH LOGIN PASSWORD {}").format(
            sql.SQL(verb), sql.Identifier(APP_DB_USER), sql.Literal(password)))
        cur.execute(PG_SCHEMA)
        cur.execute(sql.SQL(PG_GRANTS).format(db=sql.Identifier(env("POSTGRES_DB", "brewpulse_oltp"))))
        seeded = seed_users(cur, default_pw)
    log.info("PostgreSQL: app role, tables and delete_order() ready; %d new account(s)", seeded)


def seed_users(cur, default_pw):
    """One head manager, then a manager and a seller per branch, linked to real staff rows.

    Accounts that already exist are left alone, so changed passwords survive restarts.
    """
    cur.execute("SELECT branch_id, lower(branch_code), branch_name FROM branches ORDER BY branch_id")
    branches = cur.fetchall()
    main_branch = next((b for b in branches if b[1] == env("MAIN_BRANCH", "bkk1").lower()), branches[0])
    wanted = [("head.manager", "Head Manager", "head_manager", main_branch[0], None)]
    for branch_id, code, _name in branches:
        for app_role, staff_role in (("branch_manager", "manager"), ("seller", "barista")):
            cur.execute("""SELECT employee_id, full_name FROM employees
                           WHERE branch_id = %s AND role = %s AND is_active ORDER BY employee_id LIMIT 1""",
                        (branch_id, staff_role))
            emp = cur.fetchone()
            prefix = "manager" if app_role == "branch_manager" else "seller"
            wanted.append((f"{prefix}.{code}", emp[1] if emp else f"{code.upper()} {prefix}", app_role, branch_id,
                           emp[0] if emp else None))
    created = 0
    for username, name, role, branch_id, employee_id in wanted:
        cur.execute("""INSERT INTO app_users (username, full_name, role, branch_id, employee_id, password_hash)
                       VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (username) DO NOTHING""",
                    (username, name, role, branch_id, employee_id, hash_password(default_pw)))
        created += cur.rowcount
    return created


# ---------------------------------------------------------------------------- ClickHouse
DB = "brewpulse_dw"
# Tables with a branch column: branch query users only see their own rows.
BRANCH_TABLES = {
    "rt_orders": "branch_id", "rt_inventory_levels": "branch_id", "rt_inventory_movements": "branch_id",
    "fact_sales_line": "branch_id", "fact_inventory_daily": "branch_id", "dim_branch": "branch_id",
    "dim_employee": "branch_id", "alerts": "branch_id", "recon_daily": "branch_id",
}
# Reference tables with no branch column that branch users may read in full.
SHARED_TABLES = ["rt_order_items", "dim_product", "dim_ingredient", "dim_date", "dim_customer"]
PROFILE = "bp_query_profile"


def query_user(branch_code=None):
    return f"bp_query_{branch_code.lower()}" if branch_code else "bp_query_all"


def setup_clickhouse():
    password = env("QUERY_USER_PASSWORD", required=True)
    ch = clickhouse_client()
    branches = ch.query(f"SELECT branch_id, branch_code FROM {DB}.dim_branch FINAL ORDER BY branch_id").result_rows
    if not branches:
        # dim_branch is filled by the batch pipeline; fall back to the OLTP list on a first start.
        with pg_connect(pg_dsn()) as conn, conn.cursor() as cur:
            cur.execute("SELECT branch_id, branch_code FROM branches ORDER BY branch_id")
            branches = cur.fetchall()

    # readonly=2: SELECT only, but the client may still pass harmless settings.
    # CONST stops a query from loosening them; MAX caps what a query may ask for.
    ch.command(f"""CREATE SETTINGS PROFILE OR REPLACE {PROFILE} SETTINGS
        readonly = 2 CONST, allow_ddl = 0 CONST, allow_introspection_functions = 0 CONST,
        max_execution_time = 20 MAX 30, max_result_rows = 5000 MAX 5000, result_overflow_mode = 'break',
        max_memory_usage = 2000000000 MAX 2000000000""")

    users = [(query_user(), None)] + [(query_user(code), int(bid)) for bid, code in branches]
    for name, _ in users:
        ch.command(f"CREATE USER IF NOT EXISTS {name} IDENTIFIED WITH sha256_password BY %(pw)s "
                   f"SETTINGS PROFILE '{PROFILE}'", parameters={"pw": password})
        ch.command(f"ALTER USER {name} IDENTIFIED WITH sha256_password BY %(pw)s SETTINGS PROFILE '{PROFILE}'",
                   parameters={"pw": password})

    ch.command(f"GRANT SELECT ON {DB}.* TO {query_user()}")

    # Views run with the caller's rights (SQL SECURITY INVOKER), so row policies on the
    # tables underneath apply to every view as well.
    views = [r[0] for r in ch.query(
        f"SELECT name FROM system.tables WHERE database = '{DB}' AND engine = 'View'").result_rows]
    branch_users = [u for u in users if u[1] is not None]
    for name, _ in branch_users:
        for table in [*BRANCH_TABLES, *SHARED_TABLES, *views]:
            ch.command(f"GRANT SELECT ON {DB}.{table} TO {name}")

    others = ", ".join(n for n, _ in branch_users)
    for table, column in BRANCH_TABLES.items():
        for name, bid in branch_users:
            ch.command(f"CREATE ROW POLICY OR REPLACE bp_{name} ON {DB}.{table} "
                       f"FOR SELECT USING {column} = {bid} TO {name}")
        # Everyone else (pipeline, Metabase, head manager) keeps seeing every row.
        ch.command(f"CREATE ROW POLICY OR REPLACE bp_everyone ON {DB}.{table} "
                   f"FOR SELECT USING 1 TO ALL EXCEPT {others}")
    log.info("ClickHouse: %d read-only query users with branch row policies ready", len(users))


def main():
    setup_postgres()
    setup_clickhouse()
    log.info("Access setup complete")


if __name__ == "__main__":
    try:
        main()
    except psycopg.Error as exc:
        log.error("PostgreSQL setup failed: %s", exc)
        raise
