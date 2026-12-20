"""BrewPulse batch pipeline.

Steps (each one audited in etl_audit):
  dimensions   PostgreSQL -> dim_branch, dim_product (SCD type 2), dim_ingredient,
               dim_employee, dim_customer, dim_date
  history      data/raw/*.csv -> clean -> fact_sales_line, fact_inventory_daily
               (a file is loaded once per checksum; issues go to dq_issues)
  reconcile    PostgreSQL vs the CDC stream tables, per branch and day
               -> recon_daily (MATCH / DRIFT)

    python -m batch.run_batch                 # run every step once
    python -m batch.run_batch --loop          # run every BATCH_INTERVAL_SECONDS
    python -m batch.run_batch --step reconcile
"""

import argparse
import glob
import hashlib
import os
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pandas as pd

from batch.catalog import holidays
from batch.cleaning import Catalog, clean_inventory, clean_sales, detect_format, summarise
from common.config import clickhouse_client, env, pg_connect, pg_dsn, setup_logging

log = setup_logging("batch")
RAW_DIR = env("RAW_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "raw"))
FAR_FUTURE = datetime(2299, 12, 31)
SCD2_START = datetime(2020, 1, 1)
CHUNK = 100_000


def now_utc():
    return datetime.now(UTC).replace(tzinfo=None)


def d2(x):
    return Decimal(str(round(float(x), 2)))


class Batch:
    def __init__(self):
        self.ch = clickhouse_client()
        self.pg = pg_connect(pg_dsn("ETL_READER_USER", "ETL_READER_PASSWORD"), autocommit=True)
        self.batch_id = f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"

    # ------------------------------------------------------------------ audit
    def audit(self, step, started, rows_read, rows_written, status="SUCCESS", message=""):
        self.ch.insert("etl_audit", [(self.batch_id, step, started, now_utc(), rows_read, rows_written, status,
                                      message[:1000])],
                       column_names=["batch_id", "step", "started_at", "finished_at", "rows_read", "rows_written",
                                     "status", "message"])

    def run_step(self, name, fn):
        started = now_utc()
        try:
            read, written, msg = fn()
            self.audit(name, started, read, written, "SUCCESS", msg)
            log.info("%-10s ok   read=%s written=%s %s", name, f"{read:,}", f"{written:,}", msg)
        except Exception as exc:
            log.exception("%s failed", name)
            self.audit(name, started, 0, 0, "FAILED", repr(exc))
            raise

    def pg_rows(self, sql, params=None):
        with self.pg.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()

    # ------------------------------------------------------------------ dimensions
    def dimensions(self):
        loaded = now_utc()
        written = 0
        branches = self.pg_rows("SELECT branch_id, branch_code, branch_name, city, latitude, longitude, opened_on, "
                                "seats, is_active FROM branches")
        self.ch.insert("dim_branch", [(b[0], b[1], b[2], b[3], float(b[4]), float(b[5]), b[6], b[7], int(b[8]),
                                       loaded) for b in branches],
                       column_names=["branch_id", "branch_code", "branch_name", "city", "latitude", "longitude",
                                     "opened_on", "seats", "is_active", "_loaded_at"])
        ingredients = self.pg_rows("SELECT ingredient_id, ingredient_name, unit, unit_cost FROM ingredients")
        self.ch.insert("dim_ingredient", [(*i, loaded) for i in ingredients],
                       column_names=["ingredient_id", "ingredient_name", "unit", "unit_cost", "_loaded_at"])
        employees = self.pg_rows("SELECT employee_id, branch_id, full_name, role, hired_on, is_active FROM employees")
        self.ch.insert("dim_employee", [(*e[:5], int(e[5]), loaded) for e in employees],
                       column_names=["employee_id", "branch_id", "full_name", "role", "hired_on", "is_active",
                                     "_loaded_at"])
        customers = self.pg_rows("SELECT customer_id, loyalty_card, tier, joined_on, home_branch_id FROM customers")
        self.ch.insert("dim_customer", [(*c, loaded) for c in customers],
                       column_names=["customer_id", "loyalty_card", "tier", "joined_on", "home_branch_id",
                                     "_loaded_at"])
        written += len(branches) + len(ingredients) + len(employees) + len(customers)
        scd_new, scd_changed = self.scd2_products()
        written += scd_new + 2 * scd_changed
        written += self.dim_date()
        return (len(branches) + len(ingredients) + len(employees) + len(customers), written,
                f"products: {scd_new} new, {scd_changed} changed (SCD2)")

    def scd2_products(self):
        """Type-2 history: a changed product closes its current row and opens a new one."""
        source = self.pg_rows("SELECT product_id, sku, product_name, category, size, unit_price, unit_cost, "
                              "is_active, updated_at FROM products")
        current = {r[0]: r for r in self.ch.query(
            "SELECT product_id, product_key, row_hash, valid_from, _version, sku, product_name, category, size, "
            "unit_price, unit_cost, is_active FROM dim_product FINAL WHERE is_current = 1").result_rows}
        cols = ["product_key", "product_id", "sku", "product_name", "category", "size", "unit_price", "unit_cost",
                "is_active", "valid_from", "valid_to", "is_current", "row_hash", "_version"]
        rows, new, changed = [], 0, 0
        version = int(time.time() * 1000)
        for pid, sku, name, cat, size, price, cost, active, updated in source:
            h = hashlib.sha1(f"{sku}|{name}|{cat}|{size}|{price}|{cost}|{active}".encode()).hexdigest()
            cur = current.get(pid)
            if cur is None:
                rows.append((self.skey(pid, SCD2_START), pid, sku, name, cat, size, price, cost, int(active),
                             SCD2_START, FAR_FUTURE, 1, h, version))
                new += 1
            elif cur[2] != h:
                change_at = updated.astimezone(UTC).replace(tzinfo=None)
                _, key, old_hash, valid_from, _, o_sku, o_name, o_cat, o_size, o_price, o_cost, o_active = cur
                rows.append((key, pid, o_sku, o_name, o_cat, o_size, o_price, o_cost, o_active,
                             valid_from, change_at, 0, old_hash, version))                       # close old
                rows.append((self.skey(pid, change_at), pid, sku, name, cat, size, price, cost, int(active),
                             change_at, FAR_FUTURE, 1, h, version))                             # open new
                changed += 1
        if rows:
            self.ch.insert("dim_product", rows, column_names=cols)
        return new, changed

    @staticmethod
    def skey(*parts):
        return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:15], 16)

    def dim_date(self):
        if self.ch.command("SELECT count() FROM dim_date") > 0:
            return 0
        rows, d = [], date(2024, 1, 1)
        hol = {}
        for y in range(2024, 2031):
            hol.update(holidays(y))
        while d <= date(2030, 12, 31):
            rows.append((d, d.year, (d.month - 1) // 3 + 1, d.month, d.strftime("%B"), d.day, d.isoweekday(),
                         d.strftime("%A"), int(d.isoweekday() >= 6), int(d.strftime("%V")), hol.get(d, "")))
            d += timedelta(days=1)
        self.ch.insert("dim_date", rows, column_names=["date_key", "year", "quarter", "month", "month_name", "day",
                                                       "day_of_week", "day_name", "is_weekend", "week_of_year",
                                                       "holiday_name"])
        return len(rows)

    # ------------------------------------------------------------------ history
    def catalog(self):
        branches = dict(self.pg_rows("SELECT branch_code, branch_id FROM branches"))
        products = {sku: (pid, price) for pid, sku, price in
                    self.pg_rows("SELECT product_id, sku, unit_price FROM products")}
        ingredients = dict(self.pg_rows("SELECT ingredient_name, ingredient_id FROM ingredients"))
        return Catalog(branches, products, ingredients)

    def history(self):
        files = sorted(glob.glob(os.path.join(RAW_DIR, "sales_*.csv"))) + \
            sorted(glob.glob(os.path.join(RAW_DIR, "inventory_*.csv")))
        if not files:
            return 0, 0, f"no files in {RAW_DIR}"
        seen = {(f, h) for f, h in self.ch.query(
            "SELECT source_file, sha256 FROM etl_file_manifest FINAL").result_rows}
        history_end = date.fromisoformat(env("HISTORY_END", "2026-11-30"))
        catalog = self.catalog()
        total_in = total_out = skipped = 0
        for path in files:
            name = os.path.basename(path)
            digest = sha256_file(path)
            if (name, digest) in seen:
                skipped += 1
                continue
            started = now_utc()
            if name.startswith("sales_"):
                with open(path, encoding="utf-8") as fh:
                    header = fh.readline()
                sep = ";" if detect_format(header.strip().split(";" if ";" in header else ",")) == "B" else ","
                raw = pd.read_csv(path, sep=sep, dtype=str, keep_default_na=False)
                clean, issues = clean_sales(raw, name, catalog, history_end)
                self.load_sales(clean)
            else:
                raw = pd.read_csv(path, dtype=str, keep_default_na=False)
                clean, issues = clean_inventory(raw, name, catalog)
                self.load_inventory(clean)
            self.load_issues(issues)
            rejected = int((issues["action"] == "rejected").sum()) if not issues.empty else 0
            self.ch.insert("etl_file_manifest", [(name, digest, len(raw), len(clean), rejected, self.batch_id,
                                                  now_utc())],
                           column_names=["source_file", "sha256", "rows_in", "rows_loaded", "rows_rejected",
                                         "batch_id", "loaded_at"])
            fixes = summarise(issues)
            self.audit(f"file:{name}"[:60], started, len(raw), len(clean), "SUCCESS",
                       "; ".join(f"{k[0]} {k[1]}={v}" for k, v in sorted(fixes.items())))
            log.info("Loaded %-24s %7s rows in, %7s clean, %5s rejected", name, f"{len(raw):,}",
                     f"{len(clean):,}", rejected)
            total_in += len(raw)
            total_out += len(clean)
        return total_in, total_out, f"{len(files) - skipped} file(s) loaded, {skipped} unchanged and skipped"

    def load_sales(self, df):
        loaded = now_utc()
        cols = ["line_key", "source", "order_ref", "branch_id", "product_id", "customer_id", "employee_id",
                "channel", "payment_method", "order_status", "sold_at", "quantity", "unit_price",
                "discount_amount", "line_total", "batch_id", "_loaded_at"]
        for start in range(0, len(df), CHUNK):
            part = df.iloc[start:start + CHUNK]
            rows = [(r.line_key, "historical", r.order_ref, r.branch_id, r.product_id, r.customer_id, r.employee_id,
                     r.channel, r.payment_method, r.order_status, r.sold_at_utc.to_pydatetime(), r.quantity,
                     d2(r.unit_price), d2(r.discount_amount), d2(r.line_total), self.batch_id, loaded)
                    for r in part.itertuples(index=False)]
            self.ch.insert("fact_sales_line", rows, column_names=cols)

    def load_inventory(self, df):
        loaded = now_utc()
        rows = [(r.snapshot_date, r.branch_id, r.ingredient_id, d2(r.opening_qty), d2(r.received_qty),
                 d2(r.used_qty), d2(r.wasted_qty), d2(r.closing_qty), self.batch_id, loaded)
                for r in df.itertuples(index=False)]
        for start in range(0, len(rows), CHUNK):
            self.ch.insert("fact_inventory_daily", rows[start:start + CHUNK],
                           column_names=["snapshot_date", "branch_id", "ingredient_id", "opening_qty", "received_qty",
                                         "used_qty", "wasted_qty", "closing_qty", "batch_id", "_loaded_at"])

    def load_issues(self, issues):
        if issues.empty:
            return
        logged = now_utc()
        rows = [(self.batch_id, r.source_file, int(r.row_number), r.issue, r.action, r.detail, logged)
                for r in issues.itertuples(index=False)]
        for start in range(0, len(rows), CHUNK):
            self.ch.insert("dq_issues", rows[start:start + CHUNK],
                           column_names=["batch_id", "source_file", "row_number", "issue", "action", "detail",
                                         "logged_at"])

    # ------------------------------------------------------------------ reconciliation
    def reconcile(self):
        """Compare the source of truth (PostgreSQL) with what the stream delivered.

        Orders newer than two minutes are left out: they may still be in flight.
        """
        days = int(env("RECON_DAYS", "3"))
        cutoff_aware = self.pg_rows("SELECT now() - interval '2 minutes'")[0][0]
        cutoff = cutoff_aware.astimezone(UTC).replace(tzinfo=None)
        pg = self.pg_rows("""
            SELECT (ordered_at AT TIME ZONE 'Asia/Phnom_Penh')::date AS d, branch_id,
                   count(*), coalesce(sum(total_amount) FILTER (WHERE status = 'completed'), 0)
            FROM orders
            WHERE ordered_at < %s AND ordered_at >= %s - interval '1 day' * %s
            GROUP BY 1, 2""", (cutoff_aware, cutoff_aware, days))
        ch = {(r[0], r[1]): (r[2], r[3]) for r in self.ch.query(
            """
            SELECT toDate(toTimeZone(ordered_at, 'Asia/Phnom_Penh')) AS d, branch_id,
                   count(), sumIf(total_amount, status = 'completed')
            FROM rt_orders FINAL
            WHERE _deleted = 0 AND ordered_at < {cutoff:DateTime64(3)}
              AND ordered_at >= {cutoff:DateTime64(3)} - INTERVAL {days:UInt32} DAY
            GROUP BY d, branch_id
            """, parameters={"cutoff": cutoff, "days": days}).result_rows}
        run_at = now_utc()
        rows, drift = [], 0
        for d, branch, n, revenue in pg:
            cn, crev = ch.get((d, branch), (0, Decimal("0")))
            status = "MATCH" if (n == cn and Decimal(revenue) == Decimal(crev)) else "DRIFT"
            drift += status == "DRIFT"
            rows.append((run_at, d, branch, n, cn, Decimal(revenue), Decimal(crev), status))
        if rows:
            self.ch.insert("recon_daily", rows, column_names=["run_at", "business_date", "branch_id", "pg_orders",
                                                              "ch_orders", "pg_revenue", "ch_revenue", "status"])
        return len(rows), len(rows), f"{len(rows) - drift} match, {drift} drift"

    def run(self, steps):
        log.info("Batch %s starting: %s", self.batch_id, ", ".join(steps))
        for step in steps:
            self.run_step(step, getattr(self, step))
        log.info("Batch %s finished", self.batch_id)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def ensure_history():
    """First start: create the historical exports if the folder is empty."""
    if glob.glob(os.path.join(RAW_DIR, "sales_*.csv")):
        return
    from batch.generate_history import generate

    log.info("No historical exports found; generating sample exports into %s", RAW_DIR)
    generate(date.fromisoformat(env("HISTORY_START", "2025-06-01")),
             date.fromisoformat(env("HISTORY_END", "2026-11-30")))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--loop", action="store_true")
    parser.add_argument("--step", action="append", choices=["dimensions", "history", "reconcile"])
    args = parser.parse_args()
    steps = args.step or ["dimensions", "history", "reconcile"]
    ensure_history()
    interval = int(env("BATCH_INTERVAL_SECONDS", "600"))
    while True:
        try:
            Batch().run(steps)
        except Exception:  # noqa: BLE001 - in loop mode, try again next interval
            if not args.loop:
                raise
        if not args.loop:
            break
        log.info("Next batch in %d seconds", interval)
        time.sleep(interval)


if __name__ == "__main__":
    main()
