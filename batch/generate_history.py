"""Generate the historical exports the batch pipeline has to clean.

Before BrewPulse, each branch ran its own POS and exported CSV files in its
own way. This script recreates those files, deterministically (fixed seed),
including the problems real exports have:

  * three layouts: format A (dd/mm/yyyy, "$3.50"), format A12 (12-hour clock),
    format B (semicolon-separated, ISO timestamps, prices in Khmer riel, store
    names instead of codes, no SKU column)
  * misspelt and differently cased product names, payment/status spellings
  * exact duplicate lines, missing SKUs, zero and negative quantities,
    line totals that do not add up, prices missing their decimal point,
    impossible dates and dates in the future, missing staff ids
  * an inventory log with gaps, a branch recording milk in litres, negative
    waste entries and closing balances that do not reconcile

Output: data/raw/sales_<BRANCH>_<YYYY>.csv and data/raw/inventory_daily.csv
    python -m batch.generate_history --start 2025-06-01 --end 2026-11-30
"""

import argparse
import csv
import os
import random
from collections import defaultdict
from datetime import date, datetime, timedelta

from batch.catalog import BRANCHES, INGREDIENTS, KHR_PER_USD, PERISHABLE, PRODUCTS, RECIPES, holidays

RAW_DIR = os.getenv("RAW_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "raw"))

HOUR_CURVE = {6: 0.6, 7: 1.4, 8: 1.6, 9: 1.3, 10: 1.1, 11: 1.2, 12: 1.3, 13: 1.1, 14: 0.9, 15: 1.0,
              16: 1.1, 17: 1.0, 18: 0.9, 19: 0.8, 20: 0.6, 21: 0.4}
PRODUCT_WEIGHT = {
    "COF-ESP": 3, "COF-AMH": 5, "COF-AMI": 9, "COF-LAT": 6, "COF-LTI": 11, "COF-CAP": 5, "COF-MOC": 4,
    "COF-CRM": 6, "COF-KIC": 12, "TEA-MAT": 5, "TEA-LEM": 5, "FRP-CAR": 4, "SOD-PAS": 4,
    "BAK-CRO": 4, "BAK-BAN": 3, "FOO-SAN": 3,
}
NAME_VARIANTS = {
    "COF-AMH": ["Americano", "Americano Hot"], "COF-AMI": ["Ice Americano", "Americano Ice"],
    "COF-LAT": ["Latte", "Late"], "COF-LTI": ["Ice Latte", "Latte Ice"], "COF-CAP": ["Capuccino", "Cappucino"],
    "COF-MOC": ["Mocca"], "COF-CRM": ["Caramel Machiato"], "COF-KIC": ["Kafe Tuk Doh Ko", "Khmer Coffee"],
    "COF-ESP": ["Expresso"], "TEA-MAT": ["Green Tea Latte"], "TEA-LEM": ["Lemon Tea"],
    "FRP-CAR": ["Caramel Frappuccino"], "SOD-PAS": ["Passion Soda"], "BAK-CRO": ["Croissant"],
    "BAK-BAN": ["Num Banana Cake"], "FOO-SAN": ["Sandwich"],
}
PAY_A = (["Cash", "ABA", "ABA Pay", "Card", "Visa", "Wing"], [0.28, 0.30, 0.18, 0.08, 0.06, 0.10])
PAY_B = (["CASH", "ABA QR", "KHQR", "CARD", "WING"], [0.35, 0.30, 0.17, 0.08, 0.10])
DELIVERY_APPS = ["Grab", "FoodPanda", "Nham24"]
ICED = {"COF-AMI", "COF-LTI", "COF-CRM", "COF-KIC", "TEA-LEM", "FRP-CAR", "SOD-PAS", "TEA-MAT"}

HEADER_A = ["receipt_no", "date", "time", "branch", "item", "sku", "qty", "price", "discount", "total",
            "payment", "channel", "staff_id", "member_card", "status"]
HEADER_B = ["TransactionID", "DateTime", "Store", "ProductName", "Quantity", "UnitPriceKHR", "DiscountKHR",
            "LineTotalKHR", "PaymentType", "Cashier", "LoyaltyNo", "Status"]
STORE_LABEL = {"SRP": ["Siem Reap", "Siem Reap", "SiemReap"], "BTB": ["Battambang", "Battambang", "Battambong"]}


def price_on(sku, day):
    """Coffee went up $0.25 on 1 Jan 2026 (the SCD2 story in the warehouse)."""
    base = PRODUCTS[sku][3]
    if sku.startswith("COF") and day < date(2026, 1, 1):
        return round(base - 0.25, 2)
    return base


def demand_factor(code, day, hol):
    f = 1.0
    f *= {5: 1.1, 6: 1.25, 7: 1.2}.get(day.isoweekday(), 1.0)
    months = (day.year - 2025) * 12 + day.month - 6
    f *= 1 + 0.012 * max(months, 0)                      # steady growth
    name = hol.get(day)
    city = BRANCHES[code][1]
    if name == "Khmer New Year":
        f *= 0.45 if city == "Phnom Penh" else 1.5        # the capital empties, provinces fill
    elif name == "Pchum Ben":
        f *= 0.6 if city == "Phnom Penh" else 1.3
    elif name == "Water Festival":
        f *= 1.9 if code == "RVF" else (1.2 if city == "Phnom Penh" else 0.9)
    elif name:
        f *= 1.1
    if code == "SRP" and day.month in (11, 12, 1, 2):     # tourist high season
        f *= 1.2
    return f


class Writer:
    def __init__(self, rng):
        self.rng = rng
        self.files = {}

    def get(self, code, year):
        key = (code, year)
        if key not in self.files:
            fmt = BRANCHES[code][2]
            path = os.path.join(RAW_DIR, f"sales_{code}_{year}.csv")
            fh = open(path, "w", newline="", encoding="utf-8")
            w = csv.writer(fh, delimiter=";" if fmt == "B" else ",")
            w.writerow(HEADER_B if fmt == "B" else HEADER_A)
            self.files[key] = (fh, w)
        return self.files[key][1]

    def close(self):
        for fh, _ in self.files.values():
            fh.close()


def messy_name(rng, sku):
    name = PRODUCTS[sku][1]
    r = rng.random()
    if r < 0.03 and sku in NAME_VARIANTS:
        name = rng.choice(NAME_VARIANTS[sku])
    elif r < 0.08:
        name = name.upper()
    elif r < 0.12:
        name = name.lower() + "  "
    return name


def generate(start, end, seed=2026):
    rng = random.Random(seed)
    os.makedirs(RAW_DIR, exist_ok=True)
    for f in os.listdir(RAW_DIR):
        if f.startswith(("sales_", "inventory_")) and f.endswith(".csv"):
            os.remove(os.path.join(RAW_DIR, f))
    writer = Writer(rng)
    skus = list(PRODUCT_WEIGHT)
    usage = defaultdict(float)          # (day, code, ingredient) -> qty used
    hol = {}
    for y in range(start.year, end.year + 1):
        hol.update(holidays(y))
    receipts = lines = 0
    day = start
    while day <= end:
        rainy = day.month in (6, 7, 8, 9, 10)
        weights = [PRODUCT_WEIGHT[s] * (0.85 if rainy and s in ICED else 1.0) for s in skus]
        for code, (branch_id, _city, fmt, opened, base) in BRANCHES.items():
            if day < opened:
                continue
            n_orders = max(0, int(rng.gauss(base * demand_factor(code, day, hol), base * 0.08)))
            staff = list(range((branch_id - 1) * 5 + 1, branch_id * 5 + 1))
            w = writer.get(code, day.year)
            hours = list(HOUR_CURVE)
            hw = list(HOUR_CURVE.values())
            for k in range(n_orders):
                receipts += 1
                hour = rng.choices(hours, hw)[0]
                ts = datetime(day.year, day.month, day.day, hour, rng.randint(0, 59), rng.randint(0, 59))
                receipt = f"{code}{day:%y%m%d}{k + 1:04d}"
                channel = rng.choices(["Dine-in", "Takeaway", "Delivery"], [0.6, 0.22, 0.18])[0]
                if channel == "Delivery":
                    payment = rng.choice(DELIVERY_APPS) if fmt != "B" else "DELIVERY"
                else:
                    payment = rng.choices(*(PAY_B if fmt == "B" else PAY_A))[0]
                member = rng.randint(1, 3000) if rng.random() < 0.45 else None
                status = rng.choices(["completed", "refunded", "voided"], [0.985, 0.009, 0.006])[0]
                staff_id = rng.choice(staff)
                happy = 14 <= hour < 16 and rng.random() < 0.3
                n_items = rng.choices([1, 2, 3, 4], [0.55, 0.28, 0.12, 0.05])[0]
                for sku in dict.fromkeys(rng.choices(skus, weights, k=n_items)):  # one line per product
                    lines += 1
                    qty = rng.choices([1, 2, 3], [0.86, 0.11, 0.03])[0]
                    price = price_on(sku, day)
                    discount = round(price * qty * 0.10, 2) if happy else 0.0
                    total = round(price * qty - discount, 2)
                    if status != "voided":
                        for ing, q in RECIPES[sku].items():
                            usage[(day, code, ing)] += q * qty
                    row = dict(receipt=receipt, ts=ts, code=code, sku=sku, name=messy_name(rng, sku), qty=qty,
                               price=price, discount=discount, total=total, payment=payment, channel=channel,
                               staff=staff_id, member=member, status=status)
                    inject_problems(rng, row, end)
                    out = format_b(row, rng) if fmt == "B" else format_a(row, fmt, rng)
                    w.writerow(out)
                    if rng.random() < 0.004:          # the POS exported this line twice
                        w.writerow(out)
        day += timedelta(days=1)
    writer.close()
    write_inventory(rng, usage, start, end)
    print(f"Generated {receipts:,} receipts / {lines:,} lines from {start} to {end} in {os.path.abspath(RAW_DIR)}")


def inject_problems(rng, row, end):
    r = rng.random()
    if r < 0.0015:
        row["sku"], row["name"] = "", rng.choice(["???", "Special", "ITEM 99"])     # unknown product
    elif r < 0.0025:
        row["qty"], row["total"] = 0, 0.0                                            # zero quantity
    elif r < 0.0035:
        row["qty"], row["total"] = -row["qty"], -row["total"]                        # return keyed as negative
    elif r < 0.0085:
        row["total"] = round(row["total"] + rng.choice([0.5, 1.0, -0.25, 10.0]), 2)  # total does not add up
    elif r < 0.0095:
        row["price_raw_cents"] = True                                                # "350" instead of 3.50
    elif r < 0.0100:
        row["bad_date"] = rng.choice(["31/02/2025", "N/A", "00/00/0000"])
    elif r < 0.0102:
        row["ts"] = datetime(end.year + 1, rng.randint(1, 12), rng.randint(1, 28), 9, 0)  # future date
    if rng.random() < 0.01:
        row["staff"] = None


def format_a(row, fmt, rng):
    ts = row["ts"]
    date_text = row.get("bad_date") or ts.strftime("%d/%m/%Y")
    time_text = ts.strftime("%I:%M %p") if fmt == "A12" else ts.strftime("%H:%M")
    price = f"{int(round(row['price'] * 100))}" if row.get("price_raw_cents") else f"${row['price']:.2f}"
    member = ""
    if row["member"]:
        member = rng.choice([f"BP{row['member']:06d}", f"bp-{row['member']:06d}", f"{row['member']:06d}"])
    status = {"completed": rng.choice(["Completed", "Completed", "PAID"]), "refunded": "Refunded",
              "voided": rng.choice(["VOID", "Voided"])}[row["status"]]
    return [row["receipt"], date_text, time_text, row["code"], row["name"], row["sku"], row["qty"], price,
            f"{row['discount']:.2f}", f"{row['total']:.2f}", row["payment"], row["channel"],
            row["staff"] or "", member, status]


def format_b(row, rng):
    ts = row["ts"]
    when = row.get("bad_date") or ts.strftime("%Y-%m-%d %H:%M:%S")

    def khr(usd):
        return int(round(usd * KHR_PER_USD / 100.0)) * 100

    price = khr(row["price"]) // (100 if row.get("price_raw_cents") else 1)
    status = {"completed": "OK", "refunded": "REFUND", "voided": "CANCELLED"}[row["status"]]
    return [row["receipt"], when, rng.choice(STORE_LABEL[row["code"]]), row["name"], row["qty"], price,
            khr(row["discount"]), khr(row["total"]), row["payment"], row["staff"] or "",
            row["member"] or "", status]


def write_inventory(rng, usage, start, end):
    """Daily stock log per branch and ingredient, derived from what was sold."""
    path = os.path.join(RAW_DIR, "inventory_daily.csv")
    stock = {}
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["date", "branch", "ingredient", "unit", "opening", "received", "used", "wasted", "closing"])
        day = start
        while day <= end:
            for code, (_bid, _city, _fmt, opened, _base) in BRANCHES.items():
                if day < opened:
                    continue
                if rng.random() < 0.01:          # nobody did the stock count that day
                    for ing in INGREDIENTS:
                        stock[(code, ing)] = stock.get((code, ing), 0) - usage.get((day, code, ing), 0)
                    day_skipped = True
                else:
                    day_skipped = False
                if day_skipped:
                    continue
                for ing, (_iid, unit) in INGREDIENTS.items():
                    used = round(usage.get((day, code, ing), 0.0), 2)
                    key = (code, ing)
                    opening = stock.get(key, used * 4)
                    received = 0.0
                    if opening - used < used * 2:                    # supplier tops up to ~5 days' cover
                        received = round(max(used, 1) * 5, 2)
                    waste_rate = rng.uniform(0.01, 0.05) if ing in PERISHABLE else rng.uniform(0, 0.01)
                    wasted = round(used * waste_rate, 2)
                    closing = round(opening + received - used - wasted, 2)
                    stock[key] = closing
                    out_unit, factor = unit, 1.0
                    if code == "BTB" and ing == "Fresh milk":       # Battambang logs milk in litres
                        out_unit, factor = "L", 0.001
                    rec = [day.isoformat(), code, ing, out_unit] + [round(v * factor, 3) for v in
                                                                    (opening, received, used, wasted, closing)]
                    r = rng.random()
                    if r < 0.002:
                        rec[7] = -rec[7]                             # waste keyed as negative
                    elif r < 0.004:
                        rec[8] = round(rec[8] + rng.choice([5, -5, 50]), 3)   # closing does not reconcile
                    w.writerow(rec)
                    if rng.random() < 0.002:
                        w.writerow(rec)                              # duplicate line
            day += timedelta(days=1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default=os.getenv("HISTORY_START", "2025-06-01"))
    parser.add_argument("--end", default=os.getenv("HISTORY_END", "2026-11-30"))
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()
    generate(date.fromisoformat(args.start), date.fromisoformat(args.end), args.seed)


if __name__ == "__main__":
    main()
