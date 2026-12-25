"""BrewPulse real-time anomaly engine.

Runs inside the anomaly detector (stream/detector.py), on every change as it streams past. It keeps
small in-memory state (rolling order statistics per branch, recent refunds
per employee, last seen branch per loyalty card) and emits alerts.

Rules
  LARGE_ORDER        order total far above the branch's normal (rolling z-score)
  HEAVY_DISCOUNT     discount is a large share of the subtotal
  PRICE_OVERRIDE     an item sold well under its menu price
  REFUND_OR_VOID     an order was refunded or voided after the sale
  REFUND_BURST       one employee refunds/voids several orders in a short time
  IMPOSSIBLE_TRAVEL  one loyalty card used at two branches too far apart, too fast
  LOW_STOCK          an ingredient fell below its reorder point
  STOCK_OUT          an ingredient reached zero or below

Alert ids are deterministic, so a replay after a crash rewrites the same
alerts instead of duplicating them (ClickHouse ReplacingMergeTree).
"""

import hashlib
import math
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from stream.debezium import Change, dec, ts


@dataclass
class Settings:
    zscore_threshold: float = 4.0
    min_history: int = 30
    large_order_floor: float = 25.0       # never flag orders below this total
    large_order_absolute: float = 120.0   # always flag orders at or above this total
    discount_ratio: float = 0.40
    price_override_ratio: float = 0.70    # unit price below 70% of menu price
    refund_burst_count: int = 3
    refund_burst_window_min: int = 30
    travel_window_min: int = 120
    travel_min_km: float = 5.0
    travel_max_kmh: float = 80.0
    rolling_window: int = 300


@dataclass
class Alert:
    rule: str
    severity: str
    event_time: datetime
    message: str
    branch_id: int = 0
    order_id: int = 0
    employee_id: int = 0
    customer_id: int = 0
    metric: float = 0.0
    threshold: float = 0.0
    key: str = ""
    plain: str = ""       # the same thing in everyday words, for Telegram (HIGH alerts only)
    detected_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def alert_id(self):
        raw = f"{self.rule}|{self.key or self.order_id}"
        return hashlib.sha1(raw.encode()).hexdigest()[:20]

    def as_event(self):
        """The message published to the brewpulse.alerts topic."""
        return {
            "alert_id": self.alert_id, "detected_at": self.detected_at.isoformat(),
            "event_time": self.event_time.isoformat(), "rule": self.rule, "severity": self.severity,
            "branch_id": self.branch_id, "order_id": self.order_id, "employee_id": self.employee_id,
            "customer_id": self.customer_id, "metric": float(self.metric), "threshold": float(self.threshold),
            "message": self.message, "plain": self.plain,
        }


ALERT_COLUMNS = ["alert_id", "detected_at", "event_time", "rule", "severity", "branch_id", "order_id",
                 "employee_id", "customer_id", "metric", "threshold", "message"]


def alert_row(event):
    """A brewpulse.alerts message -> a row for the alerts table, or None if it is incomplete.

    Messages from before the detector was split off lack some fields, and are already stored.
    """
    if not isinstance(event, dict) or any(c not in event for c in ALERT_COLUMNS):
        return None
    times = {k: datetime.fromisoformat(event[k]).astimezone(UTC).replace(tzinfo=None)
             for k in ("detected_at", "event_time")}
    return tuple(times.get(c, event[c]) for c in ALERT_COLUMNS)


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


class RollingStats:
    """Mean and standard deviation over the last N values."""

    def __init__(self, size):
        self.values = deque(maxlen=size)

    def add(self, x):
        self.values.append(x)

    def __len__(self):
        return len(self.values)

    def mean_std(self):
        n = len(self.values)
        if n == 0:
            return 0.0, 0.0
        mean = sum(self.values) / n
        var = sum((v - mean) ** 2 for v in self.values) / max(n - 1, 1)
        return mean, math.sqrt(var)


class AnomalyEngine:
    def __init__(self, settings=None):
        self.s = settings or Settings()
        self.branches = {}                    # branch_id -> dict(code, name, lat, lon)
        self.menu_price = {}                  # product_id -> Decimal
        self.product_name = {}
        self.ingredient_name = {}
        self.order_stats = defaultdict(lambda: RollingStats(self.s.rolling_window))
        self.refunds = defaultdict(deque)     # employee_id -> deque[datetime]
        self.last_visit = {}                  # customer_id -> (branch_id, time, order_id)
        self.order_branch = {}                # order_id -> branch_id (recent orders, for item rules)
        self.order_meta = deque(maxlen=5000)

    # ----------------------------------------------------------------- helpers
    def _branch_label(self, branch_id):
        b = self.branches.get(branch_id)
        return b["code"] if b else f"branch {branch_id}"

    def _remember_order(self, order_id, branch_id, employee_id):
        if len(self.order_meta) == self.order_meta.maxlen:
            old = self.order_meta[0]
            self.order_branch.pop(old, None)
        self.order_meta.append(order_id)
        self.order_branch[order_id] = (branch_id, employee_id)

    # ----------------------------------------------------------------- entry point
    def process(self, change: Change):
        """Return the alerts this change raises (possibly none)."""
        handler = getattr(self, f"_on_{change.table}", None)
        if handler is None:
            return []
        return handler(change) or []

    # ----------------------------------------------------------------- reference data
    def _on_branches(self, c):
        r = c.row
        if r:
            self.branches[int(r["branch_id"])] = {
                "code": r.get("branch_code"), "name": r.get("branch_name"),
                "lat": float(dec(r.get("latitude"))), "lon": float(dec(r.get("longitude"))),
            }

    def _on_products(self, c):
        r = c.row
        if r:
            self.menu_price[int(r["product_id"])] = dec(r.get("unit_price"))
            self.product_name[int(r["product_id"])] = r.get("product_name")

    def _on_ingredients(self, c):
        r = c.row
        if r:
            self.ingredient_name[int(r["ingredient_id"])] = r.get("ingredient_name")

    # ----------------------------------------------------------------- orders
    def _on_orders(self, c):
        r = c.after
        if r is None or c.op == "d":
            return []
        order_id = int(r["order_id"])
        branch_id = int(r.get("branch_id") or 0)
        employee_id = int(r.get("employee_id") or 0)
        customer_id = int(r.get("customer_id") or 0)
        when = ts(r.get("ordered_at"))
        total = float(dec(r.get("total_amount")))
        subtotal = float(dec(r.get("subtotal")))
        discount = float(dec(r.get("discount_amount")))
        status = r.get("status")
        self._remember_order(order_id, branch_id, employee_id)
        alerts = []

        # The POS writes totals with the order; if a client ever inserts zero totals and
        # fills them in afterwards, the order is judged on that first update instead.
        before_status = (c.before or {}).get("status")
        totals_now_set = subtotal > 0 and (c.op == "u" and float(dec((c.before or {}).get("subtotal"))) == 0)
        fresh = c.op == "c" and subtotal > 0

        if (fresh or totals_now_set) and not c.is_snapshot:
            alerts += self._check_order_value(order_id, branch_id, employee_id, customer_id, when,
                                              total, subtotal, discount)
            alerts += self._check_travel(order_id, branch_id, employee_id, customer_id, when)

        if (c.op == "u" and status in ("refunded", "voided") and before_status not in ("refunded", "voided")
                and not c.is_snapshot):
            alerts += self._check_refund(order_id, branch_id, employee_id, customer_id, status, total,
                                         ts(r.get("updated_at")))
        return alerts

    def _check_order_value(self, order_id, branch_id, employee_id, customer_id, when, total, subtotal, discount):
        alerts = []
        stats = self.order_stats[branch_id]
        mean, std = stats.mean_std()
        label = self._branch_label(branch_id)
        plain = f"One order came to ${total:,.2f}."
        if len(stats) >= self.s.min_history:
            plain += f" A normal order here is about ${mean:,.2f}."
        if total >= self.s.large_order_absolute:
            alerts.append(Alert("LARGE_ORDER", "high", when,
                                f"{label}: order of ${total:,.2f} is above the ${self.s.large_order_absolute:,.0f} hard limit",
                                branch_id, order_id, employee_id, customer_id, total, self.s.large_order_absolute,
                                plain=plain))
        elif len(stats) >= self.s.min_history and std > 0 and total >= self.s.large_order_floor:
            z = (total - mean) / std
            if z >= self.s.zscore_threshold:
                sev = "high" if z >= self.s.zscore_threshold * 1.5 else "medium"
                alerts.append(Alert("LARGE_ORDER", sev, when,
                                    f"{label}: order of ${total:,.2f} is {z:.1f} standard deviations above "
                                    f"the branch average of ${mean:,.2f}",
                                    branch_id, order_id, employee_id, customer_id, round(z, 2),
                                    self.s.zscore_threshold, plain=plain))
        stats.add(total)

        if subtotal > 0 and discount / subtotal >= self.s.discount_ratio:
            ratio = discount / subtotal
            sev = "high" if ratio >= 0.7 else "medium"
            alerts.append(Alert("HEAVY_DISCOUNT", sev, when,
                                f"{label}: {ratio:.0%} discount (${discount:,.2f} off ${subtotal:,.2f})",
                                branch_id, order_id, employee_id, customer_id, round(ratio, 3),
                                self.s.discount_ratio,
                                plain=f"A ${subtotal:,.2f} order got ${discount:,.2f} off ({ratio:.0%} discount)."))
        return alerts

    def _check_travel(self, order_id, branch_id, employee_id, customer_id, when):
        if not customer_id:
            return []
        alerts = []
        prev = self.last_visit.get(customer_id)
        self.last_visit[customer_id] = (branch_id, when, order_id)
        if not prev or prev[0] == branch_id:
            return alerts
        prev_branch, prev_time, prev_order = prev
        a, b = self.branches.get(prev_branch), self.branches.get(branch_id)
        if not a or not b:
            return alerts
        minutes = abs((when - prev_time).total_seconds()) / 60
        if minutes > self.s.travel_window_min:
            return alerts
        km = haversine_km(a["lat"], a["lon"], b["lat"], b["lon"])
        if km < self.s.travel_min_km:
            return alerts
        speed = km / max(minutes / 60, 1 / 60)  # at least one minute apart
        if speed > self.s.travel_max_kmh:
            gap = "less than a minute" if minutes < 1 else f"about {minutes:.0f} min"
            alerts.append(Alert("IMPOSSIBLE_TRAVEL", "high", when,
                                f"Loyalty card #{customer_id} used at {a['code']} then {b['code']} "
                                f"{minutes:.0f} min later ({km:,.0f} km, would need {speed:,.0f} km/h)",
                                branch_id, order_id, employee_id, customer_id, round(speed), self.s.travel_max_kmh,
                                key=f"{prev_order}>{order_id}",
                                plain=f"The same loyalty card was used at {a['name']} and at {b['name']}, "
                                      f"{gap} apart. These branches are {km:,.0f} km from each other."))
        return alerts

    def _check_refund(self, order_id, branch_id, employee_id, customer_id, status, total, when):
        label = self._branch_label(branch_id)
        alerts = [Alert("REFUND_OR_VOID", "low", when,
                        f"{label}: order {order_id} {status} (${total:,.2f}) by employee {employee_id}",
                        branch_id, order_id, employee_id, customer_id, total, 0)]
        window = timedelta(minutes=self.s.refund_burst_window_min)
        q = self.refunds[employee_id]
        q.append(when)
        while q and when - q[0] > window:
            q.popleft()
        if len(q) >= self.s.refund_burst_count:
            bucket = int(q[0].timestamp() // window.total_seconds())
            alerts.append(Alert("REFUND_BURST", "high", when,
                                f"{label}: employee {employee_id} refunded/voided {len(q)} orders "
                                f"within {self.s.refund_burst_window_min} minutes",
                                branch_id, order_id, employee_id, customer_id, len(q), self.s.refund_burst_count,
                                key=f"{employee_id}|{bucket}",
                                plain=f"{len(q)} orders by the same staff member were refunded or cancelled "
                                      f"within {self.s.refund_burst_window_min} minutes."))
        return alerts

    # ----------------------------------------------------------------- items
    def _on_order_items(self, c):
        r = c.after
        if r is None or c.op != "c" or c.is_snapshot:
            return []
        product_id = int(r.get("product_id") or 0)
        menu = self.menu_price.get(product_id)
        price = dec(r.get("unit_price"))
        if not menu or menu <= 0 or price >= menu * dec(self.s.price_override_ratio):
            return []
        order_id = int(r.get("order_id") or 0)
        branch_id, employee_id = self.order_branch.get(order_id, (0, 0))
        name = self.product_name.get(product_id, f"product {product_id}")
        ratio = float(price / menu)
        return [Alert("PRICE_OVERRIDE", "medium", c.source_ts,
                      f"{self._branch_label(branch_id)}: {name} sold at ${price} instead of ${menu} "
                      f"({ratio:.0%} of menu price)",
                      branch_id, order_id, employee_id, 0, round(ratio, 3), self.s.price_override_ratio,
                      key=f"item{r['order_item_id']}")]

    # ----------------------------------------------------------------- inventory
    def _on_inventory_levels(self, c):
        if c.op != "u" or c.is_snapshot or not c.after or not c.before:
            return []
        after, before = c.after, c.before
        qty_now, qty_before = dec(after.get("quantity_on_hand")), dec(before.get("quantity_on_hand"))
        rop = dec(after.get("reorder_point"))
        branch_id, ingredient_id = int(after["branch_id"]), int(after["ingredient_id"])
        label = self._branch_label(branch_id)
        name = self.ingredient_name.get(ingredient_id, f"ingredient {ingredient_id}")
        when = ts(after.get("updated_at"))
        # One alert per crossing; the crossing time keeps the id unique per episode.
        if qty_now <= 0 < qty_before:
            return [Alert("STOCK_OUT", "high", when,
                          f"{label}: {name} is out of stock ({qty_now})",
                          branch_id, 0, 0, 0, float(qty_now), 0,
                          key=f"{branch_id}|{ingredient_id}|{when.isoformat()}",
                          plain=f"{name} has run out.")]
        if qty_now < rop <= qty_before:
            return [Alert("LOW_STOCK", "medium", when,
                          f"{label}: {name} fell below its reorder point "
                          f"({qty_now} < {rop})",
                          branch_id, 0, 0, 0, float(qty_now), float(rop),
                          key=f"{branch_id}|{ingredient_id}|{when.isoformat()}")]
        return []
