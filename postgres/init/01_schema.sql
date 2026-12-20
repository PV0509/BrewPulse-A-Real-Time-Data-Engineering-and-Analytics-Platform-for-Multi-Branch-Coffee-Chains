-- =====================================================================
-- BrewPulse OLTP schema (PostgreSQL 17)
-- The operational database every branch POS writes to.
-- Sales flow out of here in real time through Debezium (logical decoding).
-- =====================================================================

SET TIME ZONE 'UTC';

-- ---------------------------------------------------------------------
-- Reference data
-- ---------------------------------------------------------------------
CREATE TABLE branches (
    branch_id     SMALLSERIAL PRIMARY KEY,
    branch_code   TEXT        NOT NULL UNIQUE,
    branch_name   TEXT        NOT NULL,
    city          TEXT        NOT NULL,
    latitude      NUMERIC(9,6) NOT NULL,
    longitude     NUMERIC(9,6) NOT NULL,
    opened_on     DATE        NOT NULL,
    seats         INT         NOT NULL CHECK (seats > 0),
    is_active     BOOLEAN     NOT NULL DEFAULT TRUE,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE products (
    product_id    SERIAL PRIMARY KEY,
    sku           TEXT          NOT NULL UNIQUE,
    product_name  TEXT          NOT NULL,
    category      TEXT          NOT NULL CHECK (category IN ('Coffee','Tea','Frappe','Soda','Bakery','Food')),
    size          TEXT          NOT NULL DEFAULT 'Regular',
    unit_price    NUMERIC(8,2)  NOT NULL CHECK (unit_price >= 0),
    unit_cost     NUMERIC(8,2)  NOT NULL CHECK (unit_cost >= 0),
    is_active     BOOLEAN       NOT NULL DEFAULT TRUE,
    updated_at    TIMESTAMPTZ   NOT NULL DEFAULT now()
);

CREATE TABLE ingredients (
    ingredient_id   SERIAL PRIMARY KEY,
    ingredient_name TEXT          NOT NULL UNIQUE,
    unit            TEXT          NOT NULL CHECK (unit IN ('g','ml','pcs')),
    unit_cost       NUMERIC(10,4) NOT NULL,
    updated_at      TIMESTAMPTZ   NOT NULL DEFAULT now()
);

-- Bill of materials: how much of each ingredient one product uses.
CREATE TABLE recipes (
    product_id    INT           NOT NULL REFERENCES products(product_id),
    ingredient_id INT           NOT NULL REFERENCES ingredients(ingredient_id),
    quantity      NUMERIC(10,2) NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (product_id, ingredient_id)
);

CREATE TABLE employees (
    employee_id   SERIAL PRIMARY KEY,
    branch_id     SMALLINT    NOT NULL REFERENCES branches(branch_id),
    full_name     TEXT        NOT NULL,
    role          TEXT        NOT NULL CHECK (role IN ('barista','shift_lead','manager')),
    hired_on      DATE        NOT NULL,
    is_active     BOOLEAN     NOT NULL DEFAULT TRUE,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Loyalty members. No names or phone numbers: analytics never needs them.
CREATE TABLE customers (
    customer_id    SERIAL PRIMARY KEY,
    loyalty_card   TEXT        NOT NULL UNIQUE,
    tier           TEXT        NOT NULL CHECK (tier IN ('bronze','silver','gold')),
    joined_on      DATE        NOT NULL,
    home_branch_id SMALLINT    NOT NULL REFERENCES branches(branch_id),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------
-- Transactions
-- ---------------------------------------------------------------------
CREATE TABLE orders (
    order_id        BIGSERIAL PRIMARY KEY,
    order_number    TEXT          NOT NULL UNIQUE,
    branch_id       SMALLINT      NOT NULL REFERENCES branches(branch_id),
    employee_id     INT           NOT NULL REFERENCES employees(employee_id),
    customer_id     INT           REFERENCES customers(customer_id),
    channel         TEXT          NOT NULL CHECK (channel IN ('walk_in','pickup','delivery')),
    payment_method  TEXT          NOT NULL CHECK (payment_method IN ('cash','card','aba_qr','wing','delivery_app')),
    status          TEXT          NOT NULL DEFAULT 'completed' CHECK (status IN ('completed','refunded','voided')),
    subtotal        NUMERIC(10,2) NOT NULL DEFAULT 0,
    discount_amount NUMERIC(10,2) NOT NULL DEFAULT 0,
    total_amount    NUMERIC(10,2) NOT NULL DEFAULT 0,
    ordered_at      TIMESTAMPTZ   NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ   NOT NULL DEFAULT now()
);
CREATE INDEX idx_orders_branch_time ON orders (branch_id, ordered_at);
CREATE INDEX idx_orders_ordered_at  ON orders (ordered_at);

CREATE TABLE order_items (
    order_item_id   BIGSERIAL PRIMARY KEY,
    order_id        BIGINT        NOT NULL REFERENCES orders(order_id),
    product_id      INT           NOT NULL REFERENCES products(product_id),
    quantity        INT           NOT NULL CHECK (quantity > 0),
    unit_price      NUMERIC(8,2)  NOT NULL CHECK (unit_price >= 0),
    discount_amount NUMERIC(8,2)  NOT NULL DEFAULT 0,
    line_total      NUMERIC(10,2) NOT NULL
);
CREATE INDEX idx_order_items_order ON order_items (order_id);

-- ---------------------------------------------------------------------
-- Inventory
-- ---------------------------------------------------------------------
CREATE TABLE inventory_levels (
    branch_id        SMALLINT      NOT NULL REFERENCES branches(branch_id),
    ingredient_id    INT           NOT NULL REFERENCES ingredients(ingredient_id),
    quantity_on_hand NUMERIC(12,2) NOT NULL,
    reorder_point    NUMERIC(12,2) NOT NULL,
    reorder_qty      NUMERIC(12,2) NOT NULL,
    updated_at       TIMESTAMPTZ   NOT NULL DEFAULT now(),
    PRIMARY KEY (branch_id, ingredient_id)
);

-- Every stock change is an immutable movement; levels are derived from them.
CREATE TABLE inventory_movements (
    movement_id        BIGSERIAL PRIMARY KEY,
    branch_id          SMALLINT      NOT NULL REFERENCES branches(branch_id),
    ingredient_id      INT           NOT NULL REFERENCES ingredients(ingredient_id),
    movement_type      TEXT          NOT NULL CHECK (movement_type IN ('sale','delivery','waste','void_return','adjustment')),
    quantity_change    NUMERIC(12,2) NOT NULL,
    reference_order_id BIGINT,
    moved_at           TIMESTAMPTZ   NOT NULL DEFAULT now()
);
CREATE INDEX idx_movements_branch_time ON inventory_movements (branch_id, moved_at);

-- ---------------------------------------------------------------------
-- Triggers
-- ---------------------------------------------------------------------

-- Keep updated_at honest on every UPDATE (the batch ETL reads it).
CREATE FUNCTION touch_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END $$;

CREATE TRIGGER trg_branches_touch  BEFORE UPDATE ON branches  FOR EACH ROW EXECUTE FUNCTION touch_updated_at();
CREATE TRIGGER trg_products_touch  BEFORE UPDATE ON products  FOR EACH ROW EXECUTE FUNCTION touch_updated_at();
CREATE TRIGGER trg_employees_touch BEFORE UPDATE ON employees FOR EACH ROW EXECUTE FUNCTION touch_updated_at();
CREATE TRIGGER trg_customers_touch BEFORE UPDATE ON customers FOR EACH ROW EXECUTE FUNCTION touch_updated_at();
CREATE TRIGGER trg_orders_touch    BEFORE UPDATE ON orders    FOR EACH ROW EXECUTE FUNCTION touch_updated_at();

-- A sold item consumes its recipe's ingredients at the order's branch.
CREATE FUNCTION consume_recipe() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO inventory_movements (branch_id, ingredient_id, movement_type, quantity_change, reference_order_id)
    SELECT o.branch_id, r.ingredient_id, 'sale', -(r.quantity * NEW.quantity), NEW.order_id
    FROM recipes r
    JOIN orders o ON o.order_id = NEW.order_id
    WHERE r.product_id = NEW.product_id;
    RETURN NEW;
END $$;
CREATE TRIGGER trg_order_items_consume AFTER INSERT ON order_items FOR EACH ROW EXECUTE FUNCTION consume_recipe();

-- A voided order was never made: give the ingredients back.
-- (A refund is different: the drink was made, so stock is not returned.)
CREATE FUNCTION return_voided_stock() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status = 'voided' AND OLD.status <> 'voided' THEN
        INSERT INTO inventory_movements (branch_id, ingredient_id, movement_type, quantity_change, reference_order_id)
        SELECT NEW.branch_id, r.ingredient_id, 'void_return', r.quantity * i.quantity, NEW.order_id
        FROM order_items i
        JOIN recipes r ON r.product_id = i.product_id
        WHERE i.order_id = NEW.order_id;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER trg_orders_void AFTER UPDATE OF status ON orders FOR EACH ROW EXECUTE FUNCTION return_voided_stock();

-- Levels follow movements.
CREATE FUNCTION apply_movement() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE inventory_levels
       SET quantity_on_hand = quantity_on_hand + NEW.quantity_change,
           updated_at       = now()
     WHERE branch_id = NEW.branch_id AND ingredient_id = NEW.ingredient_id;
    RETURN NEW;
END $$;
CREATE TRIGGER trg_movements_apply AFTER INSERT ON inventory_movements FOR EACH ROW EXECUTE FUNCTION apply_movement();

-- Convenience procedures used by the simulator (and by humans in the demo).
CREATE FUNCTION receive_delivery(p_branch SMALLINT, p_ingredient INT, p_qty NUMERIC) RETURNS void LANGUAGE sql AS $$
    INSERT INTO inventory_movements (branch_id, ingredient_id, movement_type, quantity_change)
    VALUES (p_branch, p_ingredient, 'delivery', p_qty);
$$;

CREATE FUNCTION record_waste(p_branch SMALLINT, p_ingredient INT, p_qty NUMERIC) RETURNS void LANGUAGE sql AS $$
    INSERT INTO inventory_movements (branch_id, ingredient_id, movement_type, quantity_change)
    VALUES (p_branch, p_ingredient, 'waste', -abs(p_qty));
$$;
