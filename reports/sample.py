"""Write sample reports with made-up numbers, to preview the design without the stack.

    python -m reports.sample [out_dir]
"""

import random
import sys
from datetime import date, timedelta

from reports.daily import save

BRANCHES = [("BKK1", "BKK1 Flagship", 1.6), ("RVF", "Riverside", 1.45), ("TTP", "Toul Tom Poung", 1.1),
            ("SRP", "Siem Reap Old Market", 1.05), ("BTB", "Battambang Centre", 0.6), ("KPT", "Kampot Riverside", 0.55)]
PRODUCTS = ["Iced Latte", "Khmer Iced Coffee", "Cappuccino", "Matcha Latte", "Americano", "Caramel Frappe",
            "Croissant", "Passion Soda"]


def sample(scope="CHAIN", day=None, seed=7):
    rnd = random.Random(seed + hash(scope) % 100)
    day = day or date.today()
    weight = 1.0 if scope == "CHAIN" else next(w for c, _, w in BRANCHES if c == scope) / 6.35
    name = "All branches" if scope == "CHAIN" else next(n for c, n, _ in BRANCHES if c == scope)

    def kpi(f):
        orders = int(2300 * weight * f)
        revenue = round(orders * 4.62, 2)
        return {"orders": orders, "revenue": revenue, "items": int(orders * 1.7), "gross_profit": round(revenue * 0.64, 2),
                "discounts": round(revenue * 0.03, 2), "refunds": int(12 * weight * f), "voids": int(7 * weight * f),
                "avg_ticket": 4.62}

    hourly = []
    for h in range(6, 22):
        base = (2.4 if h in (7, 8) else 1.9 if h in (9, 15, 16) else 1.2 if h in (10, 14, 17) else 0.8) * 160 * weight * 6
        hourly.append({"hour": h, "today": round(base * rnd.uniform(0.85, 1.2), 2), "typical": round(base, 2)})
    branches = []
    if scope == "CHAIN":
        total_w = sum(w for *_, w in BRANCHES)
        for code, bname, w in BRANCHES:
            rev = round(10650 * w / total_w * rnd.uniform(0.92, 1.08), 2)
            branches.append({"code": code, "name": bname, "revenue": rev, "orders": int(rev / 4.6),
                             "last_week": rev * rnd.uniform(0.85, 1.1), "share": w / total_w * 100,
                             "avg_ticket": 4.6})
        branches.sort(key=lambda b: -b["revenue"])
    products = [{"name": p, "qty": int((420 - i * 42) * weight), "revenue": round((420 - i * 42) * weight * 4.4, 2),
                 "qty_label": f"{int((420 - i * 42) * weight):,} sold"} for i, p in enumerate(PRODUCTS)]
    alerts = [
        {"severity": "high", "time": "19:42", "branch": "RVF", "rule": "REFUND_BURST",
         "message": "RVF: employee Dara Sok issued 4 refunds in 10 minutes ($38.50)"},
        {"severity": "high", "time": "14:05", "branch": "SRP", "rule": "IMPOSSIBLE_TRAVEL",
         "message": "Card BP001245 used at BKK1 and SRP 4 minutes apart (314 km)"},
        {"severity": "medium", "time": "11:18", "branch": "BKK1", "rule": "HEAVY_DISCOUNT",
         "message": "BKK1: 55% discount on an order of $24.80"},
        {"severity": "medium", "time": "09:31", "branch": "TTP", "rule": "LOW_STOCK",
         "message": "TTP: Fresh milk below reorder point (1,420 ml left)"},
    ]
    if scope != "CHAIN":
        alerts = [a for a in alerts if a["branch"] == scope][:2] or alerts[2:3]
    return {
        "scope": scope, "scope_name": name, "date": day.isoformat(), "generated_at": f"{day:%d %b %Y}, 21:00",
        "kpis": {"today": kpi(1.0), "yesterday": kpi(0.94), "last_week": kpi(0.91)},
        "hourly": hourly, "branches": branches, "products": products,
        "categories": [{"name": n, "revenue": v * weight * 10} for n, v in
                       (("Coffee", 620), ("Tea", 180), ("Frappe", 120), ("Bakery", 90), ("Soda", 60), ("Food", 40))],
        "payments": [{"name": n, "revenue": v * weight * 10} for n, v in
                     (("ABA QR", 430), ("Cash", 310), ("Card", 160), ("Delivery app", 110), ("Wing", 60))],
        "alerts": {"by_rule": [{"rule": "REFUND_BURST", "high": 1, "medium": 0, "low": 0},
                               {"rule": "IMPOSSIBLE_TRAVEL", "high": 1, "medium": 0, "low": 0},
                               {"rule": "HEAVY_DISCOUNT", "high": 0, "medium": 3, "low": 0},
                               {"rule": "LOW_STOCK", "high": 0, "medium": 5, "low": 0}], "latest": alerts},
        "stock": [{"status": "OUT", "branch": "KPT", "ingredient": "Croissant", "unit": "pcs", "on_hand": 0,
                   "reorder_point": 20, "order_qty": 60},
                  {"status": "LOW", "branch": "TTP", "ingredient": "Fresh milk", "unit": "ml", "on_hand": 1420,
                   "reorder_point": 4000, "order_qty": 12000},
                  {"status": "LOW", "branch": "BKK1", "ingredient": "Coffee beans", "unit": "g", "on_hand": 880,
                   "reorder_point": 1500, "order_qty": 5000}],
        "staff": [{"name": n, "role": r, "branch": b, "orders": o, "revenue": o * 4.6, "refunds": rf, "voids": v}
                  for n, r, b, o, rf, v in (("Sokha Chan", "manager", "BKK1", 182, 1, 0),
                                            ("Dara Sok", "barista", "RVF", 171, 5, 1),
                                            ("Vanna Kim", "shift lead", "TTP", 149, 0, 1),
                                            ("Pisey Ly", "barista", "SRP", 132, 1, 0))],
        "deletions": [{"time": "16:20", "order_number": "RVF-20261220-0412", "branch": "RVF", "total": 9.40,
                       "reason": "Test order entered during staff training", "by": "Rithy Meas"}],
        "quality": {"recon_match": 84, "recon_drift": 0, "dq_issues": 3418, "events": 112_540}
        if scope == "CHAIN" else None,
    }


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "reports_out"
    today = date.today()
    for scope in ["CHAIN"] + [c for c, *_ in BRANCHES]:
        for back in (0, 1):
            print(save(sample(scope, today - timedelta(days=back), seed=back), out))


def write_demo_files(folder):
    """The two sample reports the frontend's demo mode shows (liveboard/web/public/demo-reports)."""
    import os

    from reports.render import render

    os.makedirs(folder, exist_ok=True)
    for scope, name in (("CHAIN", "CHAIN"), ("RVF", "BRANCH")):
        data = sample(scope, date.today())
        data["generated_at"] = "from made-up sample numbers"
        with open(os.path.join(folder, f"{name}.html"), "w", encoding="utf-8") as fh:
            fh.write(render(data))
