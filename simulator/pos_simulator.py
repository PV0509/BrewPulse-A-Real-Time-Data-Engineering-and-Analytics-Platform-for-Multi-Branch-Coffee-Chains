"""BrewPulse POS simulator: every branch selling coffee into PostgreSQL, live.

Every order is one PostgreSQL transaction (order + items). Database triggers
consume the recipe's ingredients, so inventory moves too. Debezium picks all
of it up from the WAL; the simulator knows nothing about Kafka.

Besides normal trade it injects anomaly scenarios at SIM_ANOMALY_RATE:
large orders, heavy discounts, price overrides, refund bursts and
"impossible travel" (one loyalty card at two distant branches in minutes).

    python -m simulator.pos_simulator                # run forever
    python -m simulator.pos_simulator --scenario refund_burst   # inject one scenario and exit
"""

import argparse
import math
import random
import signal
import time
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from common.config import BUSINESS_TZ, env, pg_connect, pg_dsn, setup_logging

log = setup_logging("simulator")
TZ = ZoneInfo(BUSINESS_TZ)
CENT = Decimal("0.01")

BRANCH_WEIGHT = {"BKK1": 1.4, "TTP": 1.0, "RVF": 1.3, "SRP": 1.1, "BTB": 0.6, "KPT": 0.5}
PRODUCT_WEIGHT = {
    "COF-ESP": 3, "COF-AMH": 5, "COF-AMI": 9, "COF-LAT": 6, "COF-LTI": 11, "COF-CAP": 5, "COF-MOC": 4,
    "COF-CRM": 6, "COF-KIC": 12, "TEA-MAT": 5, "TEA-LEM": 5, "FRP-CAR": 4, "SOD-PAS": 4,
    "BAK-CRO": 4, "BAK-BAN": 3, "FOO-SAN": 3,
    "FRP-MAT": 3, "FRP-MOC": 3, "FRP-COO": 3, "FRP-STR": 2, "TEA-THA": 5, "TEA-PEA": 3, "TEA-GRN": 2,
    "FOO-HCT": 2, "FOO-RIC": 3, "FOO-FRI": 3,
}
CHANNELS = (["walk_in", "pickup", "delivery"], [0.62, 0.18, 0.20])
PAYMENTS_IN_STORE = (["cash", "card", "aba_qr", "wing"], [0.30, 0.12, 0.50, 0.08])
SCENARIOS = ["large_order", "heavy_discount", "price_override", "refund_burst", "impossible_travel"]

# Relative busyness by local hour: morning rush, lunch, afternoon slump, evening.
HOUR_CURVE = [0.25, 0.2, 0.2, 0.2, 0.25, 0.4, 0.8, 1.4, 1.6, 1.3, 1.1, 1.2,
              1.3, 1.1, 0.9, 1.0, 1.1, 1.0, 0.9, 0.8, 0.6, 0.45, 0.35, 0.3]

running = True


def _stop(_sig, _frame):
    global running
    running = False


signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)


def money(x):
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP)


class Simulator:
    def __init__(self, rate_per_minute, anomaly_rate, seed=None):
        self.rng = random.Random(seed)
        self.rate = rate_per_minute
        self.anomaly_rate = anomaly_rate
        self.conn = pg_connect(pg_dsn())
        self.order_seq = 0
        self.loaded = None
        self.pending_refunds = []   # (due_time, order_id, status)
        self.load_reference()

    def load_reference(self):
        with self.conn.cursor() as cur:
            # A branch opened by the super admin joins in as soon as it has staff.
            cur.execute("SELECT branch_id, branch_code FROM branches b WHERE is_active AND EXISTS "
                        "(SELECT 1 FROM employees e WHERE e.branch_id = b.branch_id AND e.is_active) "
                        "ORDER BY branch_id")
            self.branches = cur.fetchall()
            cur.execute("SELECT product_id, sku, unit_price FROM products WHERE is_active")
            self.products = cur.fetchall()
            cur.execute("SELECT branch_id, employee_id FROM employees WHERE is_active")
            self.staff = {}
            for b, e in cur.fetchall():
                self.staff.setdefault(b, []).append(e)
            cur.execute("SELECT branch_id, city FROM branches")
            self.city = dict(cur.fetchall())
            cur.execute("SELECT customer_id, home_branch_id FROM customers")
            self.customers = {}
            for c, b in cur.fetchall():
                self.customers.setdefault(b, []).append(c)
            cur.execute("SELECT coalesce(max(order_id), 0) FROM orders")
            self.order_seq = max(self.order_seq, cur.fetchone()[0])
        self.conn.commit()
        self.branch_weights = [BRANCH_WEIGHT.get(code, 1.0) for _, code in self.branches]
        self.product_weights = [PRODUCT_WEIGHT.get(sku, 1) for _, sku, _ in self.products]
        loaded = (len(self.branches), len(self.products), sum(len(v) for v in self.staff.values()))
        if loaded != self.loaded:
            self.loaded = loaded
            log.info("Loaded %d branches, %d products, %d staff", *loaded)

    # ------------------------------------------------------------------ building orders
    def pick_branch(self, exclude=None):
        choices = [(b, w) for b, w in zip(self.branches, self.branch_weights) if b[0] != exclude]
        return self.rng.choices([c[0] for c in choices], [c[1] for c in choices])[0]

    def pick_customer(self, branch_id):
        if self.rng.random() > 0.55:
            return None
        pool = self.customers.get(branch_id) if self.rng.random() < 0.8 else None
        # Visitors come from the same city. From anywhere, ordinary customers would seem to cross the
        # country in minutes and raise IMPOSSIBLE_TRAVEL; only the scenario should do that.
        pool = pool or [c for b, cs in self.customers.items() if self.city.get(b) == self.city[branch_id] for c in cs]
        return self.rng.choice(pool) if pool else None

    def basket(self):
        n = self.rng.choices([1, 2, 3, 4], [0.55, 0.28, 0.12, 0.05])[0]
        items = []
        for product in self.rng.choices(self.products, self.product_weights, k=n):
            qty = self.rng.choices([1, 2, 3], [0.85, 0.12, 0.03])[0]
            items.append({"product_id": product[0], "qty": qty, "price": product[2], "discount": Decimal("0")})
        return items

    def happy_hour(self, items, local_hour):
        """14:00-16:00 local: 10% off drinks for some customers (a normal, expected discount)."""
        if 14 <= local_hour < 16 and self.rng.random() < 0.35:
            for it in items:
                it["discount"] = money(it["price"] * it["qty"] * Decimal("0.10"))

    def write_order(self, branch_id, items, customer_id=None, employee_id=None, channel=None, payment=None,
                    ordered_at=None):
        employee_id = employee_id or self.rng.choice(self.staff[branch_id])
        channel = channel or self.rng.choices(*CHANNELS)[0]
        if payment is None:
            payment = "delivery_app" if channel == "delivery" else self.rng.choices(*PAYMENTS_IN_STORE)[0]
        subtotal = sum(money(it["price"] * it["qty"]) for it in items)
        discount = sum(it["discount"] for it in items)
        total = subtotal - discount
        ordered_at = ordered_at or datetime.now(UTC)
        self.order_seq += 1
        code = next(c for b, c in self.branches if b == branch_id)
        number = f"{code}-{ordered_at.astimezone(TZ):%y%m%d}-{self.order_seq:07d}"
        with self.conn.cursor() as cur:
            cur.execute(
                """INSERT INTO orders (order_number, branch_id, employee_id, customer_id, channel, payment_method,
                                       subtotal, discount_amount, total_amount, ordered_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING order_id""",
                (number, branch_id, employee_id, customer_id, channel, payment, subtotal, discount, total,
                 ordered_at),
            )
            order_id = cur.fetchone()[0]
            cur.executemany(
                """INSERT INTO order_items (order_id, product_id, quantity, unit_price, discount_amount, line_total)
                   VALUES (%s,%s,%s,%s,%s,%s)""",
                [(order_id, it["product_id"], it["qty"], it["price"], it["discount"],
                  money(it["price"] * it["qty"]) - it["discount"]) for it in items],
            )
        self.conn.commit()
        return order_id, employee_id

    def set_status(self, order_id, status):
        with self.conn.cursor() as cur:
            cur.execute("UPDATE orders SET status = %s WHERE order_id = %s AND status = 'completed'",
                        (status, order_id))
        self.conn.commit()

    # ------------------------------------------------------------------ normal trade
    def normal_order(self):
        branch_id, _ = self.pick_branch()
        items = self.basket()
        self.happy_hour(items, datetime.now(TZ).hour)
        order_id, _ = self.write_order(branch_id, items, customer_id=self.pick_customer(branch_id))
        roll = self.rng.random()
        if roll < 0.008:      # a genuine refund now and then, a few minutes later
            self.pending_refunds.append((time.time() + self.rng.uniform(30, 240), order_id, "refunded"))
        elif roll < 0.012:    # or a void (wrong order keyed in)
            self.pending_refunds.append((time.time() + self.rng.uniform(5, 40), order_id, "voided"))

    # ------------------------------------------------------------------ anomaly scenarios
    def scenario(self, name):
        branch_id, code = self.pick_branch()
        if name == "large_order":
            product = self.rng.choice([p for p in self.products if p[1].startswith("COF")])
            qty = self.rng.randint(25, 45)
            items = [{"product_id": product[0], "qty": qty, "price": product[2], "discount": Decimal("0")}]
            oid, _ = self.write_order(branch_id, items, channel="pickup")
            log.info("[scenario] large order %s at %s: %d x product %s", oid, code, qty, product[1])
        elif name == "heavy_discount":
            items = self.basket()
            for it in items:
                it["discount"] = money(it["price"] * it["qty"] * Decimal(str(self.rng.choice([0.5, 0.75, 1.0]))))
            oid, emp = self.write_order(branch_id, items, payment="cash")
            log.info("[scenario] heavy discount on order %s at %s by employee %s", oid, code, emp)
        elif name == "price_override":
            product = self.rng.choice(self.products)
            price = money(product[2] * Decimal("0.25"))
            items = [{"product_id": product[0], "qty": 2, "price": price, "discount": Decimal("0")}]
            oid, emp = self.write_order(branch_id, items, payment="cash")
            log.info("[scenario] price override on order %s at %s (%s at %s)", oid, code, product[1], price)
        elif name == "refund_burst":
            emp = self.rng.choice(self.staff[branch_id])
            for _ in range(self.rng.randint(3, 5)):
                oid, _ = self.write_order(branch_id, self.basket(), employee_id=emp, payment="cash")
                self.pending_refunds.append((time.time() + self.rng.uniform(5, 60), oid, "refunded"))
            log.info("[scenario] refund burst queued for employee %s at %s", emp, code)
        elif name == "impossible_travel":
            customer = self.rng.choice([c for cs in self.customers.values() for c in cs])
            phnom_penh = [b for b in self.branches if b[1] in ("BKK1", "TTP", "RVF")]
            far = [b for b in self.branches if b[1] in ("SRP", "BTB", "KPT")]
            a, b = self.rng.choice(phnom_penh), self.rng.choice(far)
            o1, _ = self.write_order(a[0], self.basket(), customer_id=customer)
            time.sleep(self.rng.uniform(2, 6))
            o2, _ = self.write_order(b[0], self.basket(), customer_id=customer)
            log.info("[scenario] impossible travel: card %s at %s (order %s) then %s (order %s)",
                     customer, a[1], o1, b[1], o2)
        else:
            raise ValueError(f"unknown scenario {name}")

    # ------------------------------------------------------------------ inventory upkeep
    def restock(self):
        """Suppliers deliver some time after stock falls below the reorder point."""
        with self.conn.cursor() as cur:
            cur.execute("SELECT branch_id, ingredient_id, reorder_qty FROM inventory_levels "
                        "WHERE quantity_on_hand < reorder_point")
            low = cur.fetchall()
            delivered = 0
            for branch_id, ingredient_id, qty in low:
                if self.rng.random() < 0.25:
                    cur.execute("SELECT receive_delivery(%s::smallint, %s, %s)", (branch_id, ingredient_id, qty))
                    delivered += 1
            if self.rng.random() < 0.3:  # a spilled jug, a dropped cake
                b, _ = self.pick_branch()
                cur.execute("SELECT ingredient_id FROM ingredients ORDER BY random() LIMIT 1")
                ing = cur.fetchone()[0]
                cur.execute("SELECT record_waste(%s::smallint, %s, %s)", (b, ing, self.rng.choice([1, 2, 200, 500])))
        self.conn.commit()
        if delivered:
            log.info("Deliveries received: %d", delivered)

    def process_refunds(self):
        now = time.time()
        due = [r for r in self.pending_refunds if r[0] <= now]
        self.pending_refunds = [r for r in self.pending_refunds if r[0] > now]
        for _, order_id, status in due:
            self.set_status(order_id, status)

    # ------------------------------------------------------------------ main loop
    def current_rate(self):
        hour = datetime.now(TZ).hour
        # Never fully idle, so the demo is lively at any time of day.
        return max(self.rate * HOUR_CURVE[hour], self.rate * 0.5)

    def run(self):
        log.info("Simulating ~%s orders/minute (anomaly rate %.1f%%)", self.rate, self.anomaly_rate * 100)
        last_upkeep, orders = time.time(), 0
        while running:
            try:
                if self.rng.random() < self.anomaly_rate:
                    self.scenario(self.rng.choice(SCENARIOS))
                else:
                    self.normal_order()
                orders += 1
                self.process_refunds()
                if time.time() - last_upkeep > 20:
                    self.restock()
                    self.load_reference()
                    last_upkeep = time.time()
                    log.info("Orders written so far: %d", orders)
            except Exception:  # noqa: BLE001 - keep trading through a hiccup
                log.exception("Simulator step failed; reconnecting")
                self.conn.close()
                time.sleep(3)
                self.conn = pg_connect(pg_dsn())
            gap = self.rng.expovariate(self.current_rate() / 60.0)
            time.sleep(min(gap, 10))
        self.conn.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=SCENARIOS, help="inject one anomaly scenario and exit")
    args = parser.parse_args()
    sim = Simulator(float(env("SIM_ORDERS_PER_MINUTE", "40")), float(env("SIM_ANOMALY_RATE", "0.03")))
    if args.scenario:
        sim.scenario(args.scenario)
        deadline = time.time() + 75
        while sim.pending_refunds and time.time() < deadline:
            time.sleep(2)
            sim.process_refunds()
        return
    sim.run()


if __name__ == "__main__":
    main()
