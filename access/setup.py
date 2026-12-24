"""Set up logins and permissions. Idempotent: the app-init service runs it on every start.

PostgreSQL
  * menu             items added after the first release (access/menu.py)
  * app_users        the people who log in (super admin, branch managers, sellers)
  * order_deletions  every deleted order, who deleted it and why (full copy of the order)
  * audit_log        logins, queries and deletions
  * delete_order()   the ONLY way to delete an order; checks role and branch itself
  * refund_requests  a seller's request and the manager's decision
  * place_order(), request_refund(), decide_refund(), create_branch(), create_branch_manager(),
    create_seller(), set_seller_active()
                     the same idea for orders, refunds, branches and staff
  * telegram_*       which chat belongs to which account, one-time codes, refund messages sent
  * app_backend      the role the web app and the Telegram bot connect as: it can read, log and call those
                     functions, but cannot write to orders or branches directly

ClickHouse (query console)
  * bp_query_all       read-only, every row          -> super admin
  * bp_query_<branch>  read-only, row policies keep it to one branch -> branch managers
  Both are readonly=2 with capped run time and result size.
"""

import threading

import psycopg
from psycopg import sql

from access.menu import add_menu
from common.config import clickhouse_client, env, pg_connect, pg_dsn, setup_logging
from common.security import hash_password

log = setup_logging("app-init")

APP_DB_USER = "app_backend"

PG_SCHEMA = """
CREATE TABLE IF NOT EXISTS app_users (
    user_id        SERIAL PRIMARY KEY,
    username       TEXT        NOT NULL UNIQUE CHECK (username = lower(username)),
    full_name      TEXT        NOT NULL,
    role           TEXT        NOT NULL CHECK (role IN ('super_admin', 'branch_manager', 'seller')),
    branch_id      SMALLINT    REFERENCES branches(branch_id),
    employee_id    INT         REFERENCES employees(employee_id),
    password_hash  TEXT        NOT NULL,
    is_active      BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_login_at  TIMESTAMPTZ,
    CHECK (role = 'super_admin' OR branch_id IS NOT NULL)
);
-- Databases created with the earlier set of roles still carry the old checks.
ALTER TABLE app_users DROP CONSTRAINT IF EXISTS app_users_role_check, DROP CONSTRAINT IF EXISTS app_users_check;
-- The head manager role is gone: the super admin covers it. The old account stays, switched off and
-- with the lowest role, because the deletion and audit logs still point at it.
UPDATE app_users SET is_active = FALSE, role = 'seller' WHERE role = 'head_manager';
DROP INDEX IF EXISTS uq_one_head_manager;
ALTER TABLE app_users
    ADD CONSTRAINT app_users_role_check CHECK (role IN ('super_admin', 'branch_manager', 'seller')),
    ADD CONSTRAINT app_users_check CHECK (role = 'super_admin' OR branch_id IS NOT NULL);
-- At most one working manager per branch; replaced managers stay, switched off.
DROP INDEX IF EXISTS uq_one_manager_per_branch;
CREATE UNIQUE INDEX uq_one_manager_per_branch ON app_users (branch_id) WHERE role = 'branch_manager' AND is_active;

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

-- No foreign key to orders: a manager may delete the order later, and the request stays on record.
CREATE TABLE IF NOT EXISTS refund_requests (
    request_id     BIGSERIAL PRIMARY KEY,
    order_id       BIGINT        NOT NULL,
    order_number   TEXT          NOT NULL,
    branch_id      SMALLINT      NOT NULL REFERENCES branches(branch_id),
    total_amount   NUMERIC(10,2) NOT NULL,
    reason         TEXT          NOT NULL,
    status         TEXT          NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    requested_by   INT           NOT NULL REFERENCES app_users(user_id),
    requested_at   TIMESTAMPTZ   NOT NULL DEFAULT now(),
    decided_by     INT           REFERENCES app_users(user_id),
    decided_at     TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_one_pending_refund ON refund_requests (order_id) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS idx_refund_requests_branch ON refund_requests (branch_id, requested_at);

-- Telegram bot. One chat per account; codes are stored hashed and work once.
CREATE TABLE IF NOT EXISTS telegram_links (
    user_id    INT         PRIMARY KEY REFERENCES app_users(user_id),
    chat_id    BIGINT      NOT NULL UNIQUE,
    alerts     BOOLEAN     NOT NULL DEFAULT TRUE,
    linked_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS telegram_codes (
    user_id     INT         PRIMARY KEY REFERENCES app_users(user_id),
    code_hash   TEXT        NOT NULL UNIQUE,
    expires_at  TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS telegram_refund_messages (
    request_id  BIGINT  NOT NULL REFERENCES refund_requests(request_id),
    user_id     INT     NOT NULL REFERENCES app_users(user_id),
    chat_id     BIGINT  NOT NULL,
    message_id  BIGINT  NOT NULL,
    closed      BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (chat_id, message_id)
);
CREATE INDEX IF NOT EXISTS idx_telegram_refund_messages ON telegram_refund_messages (request_id);
CREATE TABLE IF NOT EXISTS telegram_bot (
    only_row  BOOLEAN     PRIMARY KEY CHECK (only_row),
    username  TEXT        NOT NULL,
    seen_at   TIMESTAMPTZ NOT NULL
);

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
    IF NOT FOUND OR u.role NOT IN ('super_admin', 'branch_manager') THEN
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

    -- A refund nobody can approve any more should not stay in the manager's list.
    UPDATE refund_requests SET status = 'rejected', decided_by = u.user_id, decided_at = now()
    WHERE order_id = o.order_id AND status = 'pending';

    DELETE FROM order_items WHERE order_id = o.order_id;
    DELETE FROM orders WHERE order_id = o.order_id;

    INSERT INTO audit_log (user_id, action, detail)
    VALUES (u.user_id, 'delete_order',
            jsonb_build_object('order_id', o.order_id, 'order_number', o.order_number,
                               'branch_id', o.branch_id, 'total', o.total_amount, 'reason', btrim(p_reason)));
    RETURN d;
END $$;
REVOKE ALL ON FUNCTION delete_order(BIGINT, INT, TEXT) FROM PUBLIC;

-- Take an order at the counter. The caller only says which products and how many: employee and
-- prices come from the database, and so does the branch, except for the super admin, who picks one.
-- The insert fires the recipe trigger (stock moves) and reaches the warehouse through Debezium.
DROP FUNCTION IF EXISTS place_order(INT, TEXT, JSONB, TEXT);
CREATE OR REPLACE FUNCTION place_order(p_user_id INT, p_payment TEXT, p_items JSONB, p_loyalty_card TEXT,
                                       p_branch_id INT)
RETURNS orders
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    u           app_users;
    o           orders;
    v_customer  INT;
    v_branch    INT;
    v_employee  INT;
    v_code      TEXT;
    v_id        BIGINT;
    v_subtotal  NUMERIC(10,2);
    v_lines     INT;
    v_known     INT;
BEGIN
    SELECT * INTO u FROM app_users WHERE user_id = p_user_id AND is_active;
    IF NOT FOUND OR u.role NOT IN ('super_admin', 'branch_manager', 'seller') THEN
        RAISE EXCEPTION 'Your role cannot take orders' USING ERRCODE = '42501';
    END IF;
    v_branch := CASE WHEN u.role = 'super_admin' THEN p_branch_id ELSE u.branch_id END;
    v_employee := u.employee_id;
    IF v_branch IS NULL THEN
        RAISE EXCEPTION 'Choose a branch first' USING ERRCODE = '22023';
    END IF;
    IF v_employee IS NULL AND u.role <> 'super_admin' THEN
        RAISE EXCEPTION 'This account is not linked to a member of staff' USING ERRCODE = '42501';
    END IF;
    IF p_payment IS NULL OR p_payment NOT IN ('cash', 'aba_qr') THEN
        RAISE EXCEPTION 'Choose Cash or QR' USING ERRCODE = '22023';
    END IF;
    IF jsonb_typeof(p_items) IS DISTINCT FROM 'array' OR jsonb_array_length(p_items) = 0 THEN
        RAISE EXCEPTION 'Add at least one item' USING ERRCODE = '22023';
    END IF;
    IF EXISTS (SELECT 1 FROM jsonb_to_recordset(p_items) AS i(product_id INT, quantity INT)
               WHERE quantity IS NULL OR quantity NOT BETWEEN 1 AND 50) THEN
        RAISE EXCEPTION 'Quantity must be between 1 and 50' USING ERRCODE = '22023';
    END IF;

    SELECT count(*), count(p.product_id), sum(p.unit_price * i.quantity)
      INTO v_lines, v_known, v_subtotal
      FROM jsonb_to_recordset(p_items) AS i(product_id INT, quantity INT)
      LEFT JOIN products p ON p.product_id = i.product_id AND p.is_active;
    IF v_known <> v_lines THEN
        RAISE EXCEPTION 'One of the items is no longer on the menu' USING ERRCODE = '22023';
    END IF;

    IF btrim(coalesce(p_loyalty_card, '')) <> '' THEN
        SELECT customer_id INTO v_customer FROM customers WHERE loyalty_card = upper(btrim(p_loyalty_card));
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Loyalty card % not found', btrim(p_loyalty_card) USING ERRCODE = '22023';
        END IF;
    END IF;

    SELECT branch_code INTO v_code FROM branches WHERE branch_id = v_branch AND is_active FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'This branch is closed' USING ERRCODE = '22023';
    END IF;

    -- Every order names a member of staff. The super admin gets a record per branch, marked
    -- inactive so it is not counted as branch staff or used by the simulator.
    IF u.role = 'super_admin' THEN
        SELECT employee_id INTO v_employee FROM employees
        WHERE branch_id = v_branch AND full_name = u.full_name AND role = 'manager' AND NOT is_active
        ORDER BY employee_id LIMIT 1;
        IF NOT FOUND THEN
            INSERT INTO employees (branch_id, full_name, role, hired_on, is_active)
            VALUES (v_branch, u.full_name, 'manager', (now() AT TIME ZONE 'Asia/Phnom_Penh')::date, FALSE)
            RETURNING employee_id INTO v_employee;
        END IF;
    END IF;

    v_id := nextval('orders_order_id_seq');
    INSERT INTO orders (order_id, order_number, branch_id, employee_id, customer_id, channel, payment_method,
                        subtotal, total_amount)
    -- 'P' marks an order typed in by a person, and keeps clear of the simulator's own numbering.
    VALUES (v_id, v_code || '-' || to_char(now() AT TIME ZONE 'Asia/Phnom_Penh', 'YYMMDD') || '-P' || lpad(v_id::text, 7, '0'),
            v_branch, v_employee, v_customer, 'walk_in', p_payment, v_subtotal, v_subtotal)
    RETURNING * INTO o;

    INSERT INTO order_items (order_id, product_id, quantity, unit_price, line_total)
    SELECT o.order_id, p.product_id, i.quantity, p.unit_price, p.unit_price * i.quantity
    FROM jsonb_to_recordset(p_items) AS i(product_id INT, quantity INT)
    JOIN products p ON p.product_id = i.product_id;

    INSERT INTO audit_log (user_id, action, detail)
    VALUES (u.user_id, 'place_order', jsonb_build_object('order_id', o.order_id, 'order_number', o.order_number,
                                                         'payment', p_payment, 'total', o.total_amount));
    RETURN o;
END $$;
REVOKE ALL ON FUNCTION place_order(INT, TEXT, JSONB, TEXT, INT) FROM PUBLIC;

-- Open a new branch (super admin only), with opening stock so it can sell from the first minute.
CREATE OR REPLACE FUNCTION create_branch(p_user_id INT, p_code TEXT, p_name TEXT, p_city TEXT,
                                         p_latitude NUMERIC, p_longitude NUMERIC, p_seats INT, p_opened_on DATE)
RETURNS branches
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    b       branches;
    v_code  TEXT := upper(btrim(coalesce(p_code, '')));
BEGIN
    IF NOT EXISTS (SELECT 1 FROM app_users WHERE user_id = p_user_id AND is_active AND role = 'super_admin') THEN
        RAISE EXCEPTION 'Only the super admin can add branches' USING ERRCODE = '42501';
    END IF;
    -- The code also names the branch's ClickHouse query user and its report files.
    IF v_code !~ '^[A-Z0-9]{2,8}$' OR v_code IN ('ALL', 'CHAIN') THEN
        RAISE EXCEPTION 'Branch code must be 2 to 8 letters or digits (not ALL or CHAIN)' USING ERRCODE = '22023';
    END IF;
    IF length(btrim(coalesce(p_name, ''))) < 3 OR length(btrim(coalesce(p_city, ''))) < 2 THEN
        RAISE EXCEPTION 'Branch name and city are required' USING ERRCODE = '22023';
    END IF;
    IF p_latitude IS NULL OR p_latitude NOT BETWEEN -90 AND 90
       OR p_longitude IS NULL OR p_longitude NOT BETWEEN -180 AND 180 THEN
        RAISE EXCEPTION 'Latitude or longitude is not valid' USING ERRCODE = '22023';
    END IF;
    IF p_seats IS NULL OR p_seats NOT BETWEEN 1 AND 1000 THEN
        RAISE EXCEPTION 'Seats must be between 1 and 1000' USING ERRCODE = '22023';
    END IF;
    IF EXISTS (SELECT 1 FROM branches WHERE branch_code = v_code) THEN
        RAISE EXCEPTION 'Branch code % is already in use', v_code USING ERRCODE = '23505';
    END IF;

    INSERT INTO branches (branch_code, branch_name, city, latitude, longitude, opened_on, seats)
    VALUES (v_code, btrim(p_name), btrim(p_city), p_latitude, p_longitude,
            coalesce(p_opened_on, (now() AT TIME ZONE 'Asia/Phnom_Penh')::date), p_seats)
    RETURNING * INTO b;

    -- Same reorder rules as an average branch, starting with one full delivery on top of the reorder point.
    INSERT INTO inventory_levels (branch_id, ingredient_id, quantity_on_hand, reorder_point, reorder_qty)
    SELECT b.branch_id, ingredient_id, round(avg(reorder_point) + avg(reorder_qty), 2),
           round(avg(reorder_point), 2), round(avg(reorder_qty), 2)
    FROM inventory_levels GROUP BY ingredient_id;

    INSERT INTO audit_log (user_id, action, detail)
    VALUES (p_user_id, 'create_branch', jsonb_build_object('branch_id', b.branch_id, 'code', b.branch_code));
    RETURN b;
END $$;
REVOKE ALL ON FUNCTION create_branch(INT, TEXT, TEXT, TEXT, NUMERIC, NUMERIC, INT, DATE) FROM PUBLIC;

-- Hire a branch's manager (super admin only): a staff record plus the login linked to it.
-- The password arrives already hashed. A branch has one manager: p_replace switches the old one off.
DROP FUNCTION IF EXISTS create_branch_manager(INT, INT, TEXT, TEXT, TEXT);
CREATE OR REPLACE FUNCTION create_branch_manager(p_user_id INT, p_branch_id INT, p_full_name TEXT,
                                                 p_username TEXT, p_password_hash TEXT, p_replace BOOLEAN)
RETURNS INT
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_username  TEXT := lower(btrim(coalesce(p_username, '')));
    v_name      TEXT := btrim(coalesce(p_full_name, ''));
    v_employee  INT;
    v_new       INT;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM app_users WHERE user_id = p_user_id AND is_active AND role = 'super_admin') THEN
        RAISE EXCEPTION 'Only the super admin can add managers' USING ERRCODE = '42501';
    END IF;
    IF length(v_name) NOT BETWEEN 2 AND 80 THEN
        RAISE EXCEPTION 'The manager''s full name is required' USING ERRCODE = '22023';
    END IF;
    IF v_username !~ '^[a-z0-9][a-z0-9._-]{2,31}$' THEN
        RAISE EXCEPTION 'Username must be 3 to 32 letters, digits, dots, dashes or underscores' USING ERRCODE = '22023';
    END IF;
    -- Locking the branch row makes two simultaneous requests take turns.
    PERFORM 1 FROM branches WHERE branch_id = p_branch_id AND is_active FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Branch does not exist' USING ERRCODE = 'P0002';
    END IF;
    IF NOT coalesce(p_replace, FALSE) AND EXISTS (
        SELECT 1 FROM app_users WHERE branch_id = p_branch_id AND role = 'branch_manager' AND is_active) THEN
        RAISE EXCEPTION 'This branch already has a manager' USING ERRCODE = '23505';
    END IF;
    IF EXISTS (SELECT 1 FROM app_users WHERE username = v_username) THEN
        RAISE EXCEPTION 'Username % is already taken', v_username USING ERRCODE = '23505';
    END IF;

    UPDATE employees SET is_active = FALSE WHERE employee_id IN (
        SELECT employee_id FROM app_users WHERE branch_id = p_branch_id AND role = 'branch_manager' AND is_active);
    UPDATE app_users SET is_active = FALSE
    WHERE branch_id = p_branch_id AND role = 'branch_manager' AND is_active;

    INSERT INTO employees (branch_id, full_name, role, hired_on)
    VALUES (p_branch_id, v_name, 'manager', (now() AT TIME ZONE 'Asia/Phnom_Penh')::date)
    RETURNING employee_id INTO v_employee;
    INSERT INTO app_users (username, full_name, role, branch_id, employee_id, password_hash)
    VALUES (v_username, v_name, 'branch_manager', p_branch_id, v_employee, p_password_hash)
    RETURNING user_id INTO v_new;
    INSERT INTO audit_log (user_id, action, detail)
    VALUES (p_user_id, 'create_manager', jsonb_build_object('user_id', v_new, 'username', v_username,
                                                            'branch_id', p_branch_id));
    RETURN v_new;
END $$;
REVOKE ALL ON FUNCTION create_branch_manager(INT, INT, TEXT, TEXT, TEXT, BOOLEAN) FROM PUBLIC;

-- Add a seller: a staff record plus the login linked to it. A branch manager can only add to
-- their own branch, whatever branch is asked for.
CREATE OR REPLACE FUNCTION create_seller(p_user_id INT, p_branch_id INT, p_full_name TEXT,
                                         p_username TEXT, p_password_hash TEXT)
RETURNS INT
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    u           app_users;
    v_username  TEXT := lower(btrim(coalesce(p_username, '')));
    v_name      TEXT := btrim(coalesce(p_full_name, ''));
    v_branch    INT;
    v_employee  INT;
    v_new       INT;
BEGIN
    SELECT * INTO u FROM app_users WHERE user_id = p_user_id AND is_active;
    IF NOT FOUND OR u.role NOT IN ('super_admin', 'branch_manager') THEN
        RAISE EXCEPTION 'Only managers can add sellers' USING ERRCODE = '42501';
    END IF;
    v_branch := CASE WHEN u.role = 'super_admin' THEN p_branch_id ELSE u.branch_id END;
    IF v_branch IS NULL THEN
        RAISE EXCEPTION 'Choose a branch first' USING ERRCODE = '22023';
    END IF;
    IF length(v_name) NOT BETWEEN 2 AND 80 THEN
        RAISE EXCEPTION 'The seller''s full name is required' USING ERRCODE = '22023';
    END IF;
    IF v_username !~ '^[a-z0-9][a-z0-9._-]{2,31}$' THEN
        RAISE EXCEPTION 'Username must be 3 to 32 letters, digits, dots, dashes or underscores' USING ERRCODE = '22023';
    END IF;
    PERFORM 1 FROM branches WHERE branch_id = v_branch AND is_active FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Branch does not exist' USING ERRCODE = 'P0002';
    END IF;
    IF EXISTS (SELECT 1 FROM app_users WHERE username = v_username) THEN
        RAISE EXCEPTION 'Username % is already taken', v_username USING ERRCODE = '23505';
    END IF;

    INSERT INTO employees (branch_id, full_name, role, hired_on)
    VALUES (v_branch, v_name, 'barista', (now() AT TIME ZONE 'Asia/Phnom_Penh')::date)
    RETURNING employee_id INTO v_employee;
    INSERT INTO app_users (username, full_name, role, branch_id, employee_id, password_hash)
    VALUES (v_username, v_name, 'seller', v_branch, v_employee, p_password_hash)
    RETURNING user_id INTO v_new;
    INSERT INTO audit_log (user_id, action, detail)
    VALUES (p_user_id, 'create_seller', jsonb_build_object('user_id', v_new, 'username', v_username,
                                                           'branch_id', v_branch));
    RETURN v_new;
END $$;
REVOKE ALL ON FUNCTION create_seller(INT, INT, TEXT, TEXT, TEXT) FROM PUBLIC;

-- Switch a seller's login (and staff record) off or on. Accounts are never deleted: orders and
-- logs still point at them.
CREATE OR REPLACE FUNCTION set_seller_active(p_user_id INT, p_seller_id INT, p_active BOOLEAN)
RETURNS TEXT
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    u  app_users;
    s  app_users;
BEGIN
    SELECT * INTO u FROM app_users WHERE user_id = p_user_id AND is_active;
    IF NOT FOUND OR u.role NOT IN ('super_admin', 'branch_manager') THEN
        RAISE EXCEPTION 'Only managers can change sellers' USING ERRCODE = '42501';
    END IF;
    IF p_active IS NULL THEN
        RAISE EXCEPTION 'Say whether the account is on or off' USING ERRCODE = '22023';
    END IF;
    -- No staff record means it is not a real seller (the retired head manager account).
    SELECT * INTO s FROM app_users
    WHERE user_id = p_seller_id AND role = 'seller' AND employee_id IS NOT NULL FOR UPDATE;
    IF NOT FOUND OR (u.role = 'branch_manager' AND s.branch_id <> u.branch_id) THEN
        RAISE EXCEPTION 'No such seller in your branch' USING ERRCODE = 'P0002';
    END IF;
    UPDATE app_users SET is_active = p_active WHERE user_id = s.user_id;
    UPDATE employees SET is_active = p_active WHERE employee_id = s.employee_id;
    INSERT INTO audit_log (user_id, action, detail)
    VALUES (u.user_id, CASE WHEN p_active THEN 'seller_on' ELSE 'seller_off' END,
            jsonb_build_object('user_id', s.user_id, 'username', s.username));
    RETURN s.username;
END $$;
REVOKE ALL ON FUNCTION set_seller_active(INT, INT, BOOLEAN) FROM PUBLIC;

-- A seller asks for a refund. Nothing about the order changes until a manager approves.
CREATE OR REPLACE FUNCTION request_refund(p_user_id INT, p_order_id BIGINT, p_reason TEXT)
RETURNS refund_requests
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    u  app_users;
    o  orders;
    r  refund_requests;
BEGIN
    SELECT * INTO u FROM app_users WHERE user_id = p_user_id AND is_active;
    IF NOT FOUND OR u.role <> 'seller' THEN
        RAISE EXCEPTION 'Only sellers ask for refunds' USING ERRCODE = '42501';
    END IF;
    IF length(btrim(coalesce(p_reason, ''))) < 3 THEN
        RAISE EXCEPTION 'A reason is required' USING ERRCODE = '22023';
    END IF;
    -- Sellers only see their own branch's last 7 days, so that is all they can ask about.
    SELECT * INTO o FROM orders
    WHERE order_id = p_order_id AND branch_id = u.branch_id
      AND (ordered_at AT TIME ZONE 'Asia/Phnom_Penh')::date > (now() AT TIME ZONE 'Asia/Phnom_Penh')::date - 7
    FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Order not found' USING ERRCODE = 'P0002';
    END IF;
    IF o.status <> 'completed' THEN
        RAISE EXCEPTION 'This order is already %', o.status USING ERRCODE = '22023';
    END IF;
    IF EXISTS (SELECT 1 FROM refund_requests WHERE order_id = o.order_id AND status = 'pending') THEN
        RAISE EXCEPTION 'A refund was already requested for this order' USING ERRCODE = '23505';
    END IF;
    INSERT INTO refund_requests (order_id, order_number, branch_id, total_amount, reason, requested_by)
    VALUES (o.order_id, o.order_number, o.branch_id, o.total_amount, btrim(p_reason), u.user_id)
    RETURNING * INTO r;
    INSERT INTO audit_log (user_id, action, detail)
    VALUES (u.user_id, 'request_refund', jsonb_build_object('request_id', r.request_id, 'order_number', o.order_number,
                                                            'reason', r.reason));
    RETURN r;
END $$;
REVOKE ALL ON FUNCTION request_refund(INT, BIGINT, TEXT) FROM PUBLIC;

-- A manager approves or rejects. Approving marks the order refunded; Debezium carries that to the
-- warehouse, where the refund alerts run. Stock is not returned: the drink was made.
CREATE OR REPLACE FUNCTION decide_refund(p_user_id INT, p_request_id BIGINT, p_approve BOOLEAN)
RETURNS refund_requests
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    u  app_users;
    r  refund_requests;
BEGIN
    SELECT * INTO u FROM app_users WHERE user_id = p_user_id AND is_active;
    IF NOT FOUND OR u.role NOT IN ('super_admin', 'branch_manager') THEN
        RAISE EXCEPTION 'Only managers can decide refunds' USING ERRCODE = '42501';
    END IF;
    IF p_approve IS NULL THEN
        RAISE EXCEPTION 'Approve or reject the request' USING ERRCODE = '22023';
    END IF;
    -- Order first, then request: the same locking order as delete_order().
    PERFORM 1 FROM orders WHERE order_id = (SELECT order_id FROM refund_requests WHERE request_id = p_request_id)
    FOR UPDATE;
    SELECT * INTO r FROM refund_requests WHERE request_id = p_request_id FOR UPDATE;
    IF NOT FOUND OR (u.role = 'branch_manager' AND r.branch_id <> u.branch_id) THEN
        RAISE EXCEPTION 'No such request in your branch' USING ERRCODE = 'P0002';
    END IF;
    IF r.status <> 'pending' THEN
        RAISE EXCEPTION 'This request was already %', r.status USING ERRCODE = '23505';
    END IF;
    IF p_approve THEN
        UPDATE orders SET status = 'refunded' WHERE order_id = r.order_id AND status = 'completed';
        IF NOT FOUND THEN
            RAISE EXCEPTION 'The order is no longer open for a refund. Reject the request instead.' USING ERRCODE = '22023';
        END IF;
    END IF;
    UPDATE refund_requests
       SET status = CASE WHEN p_approve THEN 'approved' ELSE 'rejected' END, decided_by = u.user_id, decided_at = now()
     WHERE request_id = r.request_id RETURNING * INTO r;
    INSERT INTO audit_log (user_id, action, detail)
    VALUES (u.user_id, CASE WHEN p_approve THEN 'approve_refund' ELSE 'reject_refund' END,
            jsonb_build_object('request_id', r.request_id, 'order_number', r.order_number, 'total', r.total_amount));
    RETURN r;
END $$;
REVOKE ALL ON FUNCTION decide_refund(INT, BIGINT, BOOLEAN) FROM PUBLIC;
"""

PG_GRANTS = """
GRANT CONNECT ON DATABASE {db} TO app_backend;
GRANT USAGE ON SCHEMA public TO app_backend;
GRANT SELECT ON branches, employees, products, orders, order_items, order_deletions, refund_requests TO app_backend;
-- The app may record a login and store a new password hash, but not change roles or branches.
REVOKE UPDATE ON app_users FROM app_backend;
GRANT SELECT, UPDATE (last_login_at, password_hash) ON app_users TO app_backend;
GRANT SELECT, INSERT ON audit_log TO app_backend;
GRANT SELECT, INSERT, UPDATE, DELETE ON telegram_links, telegram_codes, telegram_refund_messages, telegram_bot TO app_backend;
GRANT USAGE ON SEQUENCE audit_log_audit_id_seq TO app_backend;
GRANT EXECUTE ON FUNCTION delete_order(BIGINT, INT, TEXT) TO app_backend;
GRANT EXECUTE ON FUNCTION place_order(INT, TEXT, JSONB, TEXT, INT) TO app_backend;
GRANT EXECUTE ON FUNCTION create_branch(INT, TEXT, TEXT, TEXT, NUMERIC, NUMERIC, INT, DATE) TO app_backend;
GRANT EXECUTE ON FUNCTION create_branch_manager(INT, INT, TEXT, TEXT, TEXT, BOOLEAN) TO app_backend;
GRANT EXECUTE ON FUNCTION create_seller(INT, INT, TEXT, TEXT, TEXT) TO app_backend;
GRANT EXECUTE ON FUNCTION set_seller_active(INT, INT, BOOLEAN) TO app_backend;
GRANT EXECUTE ON FUNCTION request_refund(INT, BIGINT, TEXT) TO app_backend;
GRANT EXECUTE ON FUNCTION decide_refund(INT, BIGINT, BOOLEAN) TO app_backend;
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
        with conn.transaction():
            seeded = seed_users(cur, default_pw)
            new_items = add_menu(cur)
    log.info("PostgreSQL: app role, tables and delete_order() ready; %d new account(s), %d new menu item(s)",
             seeded, new_items)


def seed_users(cur, default_pw):
    """One super admin, then a manager and a seller per branch, linked to real staff rows.

    Accounts that already exist are left alone, so changed passwords survive restarts. Branch
    accounts are only seeded on the first start: a branch opened later gets its manager from the
    super admin, never a surprise login with the demo password.
    """
    cur.execute("SELECT EXISTS (SELECT 1 FROM app_users WHERE branch_id IS NOT NULL)")
    first_start = not cur.fetchone()[0]
    cur.execute("SELECT branch_id, lower(branch_code), branch_name FROM branches ORDER BY branch_id")
    branches = cur.fetchall()
    wanted = [("super.admin", "Super Admin", "super_admin", None, None)]
    for branch_id, code, _name in branches if first_start else []:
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


def pg_branches(conn):
    """Every branch, from the system of record: dim_branch can lag behind a branch opened just now."""
    with conn.cursor() as cur:
        cur.execute("SELECT branch_id, branch_code FROM branches ORDER BY branch_id")
        return cur.fetchall()


_ch_lock = threading.Lock()


def setup_clickhouse(conn):
    """Create or refresh every query user. Also called by the web app when a branch is added."""
    with _ch_lock:
        _setup_clickhouse(pg_branches(conn))


def _setup_clickhouse(branches):
    password = env("QUERY_USER_PASSWORD", required=True)
    ch = clickhouse_client(retries=30 if __name__ == "__main__" else 3)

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

    # Policies before grants: a new user must not be able to read anything while the
    # "everyone" policy still covers them.
    others = ", ".join(n for n, _ in branch_users)
    for table, column in BRANCH_TABLES.items():
        for name, bid in branch_users:
            ch.command(f"CREATE ROW POLICY OR REPLACE bp_{name} ON {DB}.{table} "
                       f"FOR SELECT USING {column} = {bid} TO {name}")
        # Everyone else (pipeline, Metabase, super admin) keeps seeing every row.
        ch.command(f"CREATE ROW POLICY OR REPLACE bp_everyone ON {DB}.{table} "
                   f"FOR SELECT USING 1 TO ALL EXCEPT {others}")
    for name, _ in branch_users:
        for table in [*BRANCH_TABLES, *SHARED_TABLES, *views]:
            ch.command(f"GRANT SELECT ON {DB}.{table} TO {name}")
    log.info("ClickHouse: %d read-only query users with branch row policies ready", len(users))


def main():
    setup_postgres()
    with pg_connect(pg_dsn(), autocommit=True) as conn:
        setup_clickhouse(conn)
    log.info("Access setup complete")


if __name__ == "__main__":
    try:
        main()
    except psycopg.Error as exc:
        log.error("PostgreSQL setup failed: %s", exc)
        raise
