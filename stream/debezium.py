"""Turn Debezium change events into typed rows for the ClickHouse stream tables.

Debezium settings this relies on (cdc/brewpulse-postgres-source.json):
  decimal.handling.mode = string   NUMERIC arrives as "3.50"
  TIMESTAMPTZ                      arrives as ISO-8601 text, e.g. "2026-12-20T03:04:05.123456Z"
  DATE                             arrives as days since 1970-01-01
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

EPOCH = date(1970, 1, 1)
TOPIC_PREFIX = "brewpulse.public."


@dataclass
class Change:
    table: str
    op: str                 # c=create, u=update, d=delete, r=snapshot read, t=truncate
    before: dict | None
    after: dict | None
    source_ts: datetime     # commit time in PostgreSQL
    is_snapshot: bool

    @property
    def row(self):
        """The row as it is now (or as it was, for a delete)."""
        return self.after if self.after is not None else self.before


def table_of(topic):
    return topic[len(TOPIC_PREFIX):] if topic.startswith(TOPIC_PREFIX) else topic.rsplit(".", 1)[-1]


def parse(topic, value):
    """Parse one Kafka message value. Returns None for tombstones and non-change messages."""
    if not isinstance(value, dict) or "op" not in value:
        return None
    source = value.get("source") or {}
    ts_ms = source.get("ts_ms") or value.get("ts_ms")
    source_ts = datetime.fromtimestamp(ts_ms / 1000, tz=UTC) if ts_ms else datetime.now(UTC)
    snapshot = str(source.get("snapshot", "false")).lower()
    return Change(
        table=table_of(topic),
        op=value["op"],
        before=value.get("before"),
        after=value.get("after"),
        source_ts=source_ts,
        is_snapshot=value["op"] == "r" or snapshot in ("true", "last", "first", "first_in_data_collection", "last_in_data_collection"),
    )


# ---------------------------------------------------------------------------
# Value converters
# ---------------------------------------------------------------------------
def dec(value, default="0"):
    if value is None or value == "":
        return Decimal(default)
    return Decimal(str(value))


def ts(value):
    """ISO-8601 / epoch micro- or milliseconds -> aware UTC datetime (ms precision)."""
    if value is None:
        return datetime(1970, 1, 1, tzinfo=UTC)
    if isinstance(value, (int, float)):
        # ZonedTimestamp is text; plain TIMESTAMP may arrive as epoch micros.
        seconds = value / 1_000_000 if abs(value) > 10**14 else value / 1000
        out = datetime.fromtimestamp(seconds, tz=UTC)
    else:
        text = str(value).replace("Z", "+00:00")
        out = datetime.fromisoformat(text)
        out = out.replace(tzinfo=UTC) if out.tzinfo is None else out.astimezone(UTC)
    return out.replace(microsecond=(out.microsecond // 1000) * 1000)


def day(value):
    if value is None:
        return EPOCH
    if isinstance(value, int):
        return EPOCH + timedelta(days=value)
    return date.fromisoformat(str(value)[:10])


def ch_dt(value):
    """ClickHouse DateTime64 columns take naive UTC datetimes from clickhouse-connect."""
    return value.astimezone(UTC).replace(tzinfo=None)


# ---------------------------------------------------------------------------
# Row mappers: Change -> tuple in the column order of the rt_* table
# ---------------------------------------------------------------------------
STREAM_TABLES = {
    # A new branch shows up on the board within seconds instead of at the next batch run.
    # _loaded_at is the PostgreSQL commit time, so a replay never beats a newer batch load.
    "branches": (
        "dim_branch",
        ["branch_id", "branch_code", "branch_name", "city", "latitude", "longitude", "opened_on", "seats",
         "is_active", "_loaded_at"],
    ),
    "orders": (
        "rt_orders",
        ["order_id", "order_number", "branch_id", "employee_id", "customer_id", "channel", "payment_method",
         "status", "subtotal", "discount_amount", "total_amount", "ordered_at", "updated_at",
         "_version", "_deleted", "_ingested_at"],
    ),
    "order_items": (
        "rt_order_items",
        ["order_item_id", "order_id", "product_id", "quantity", "unit_price", "discount_amount", "line_total",
         "_version", "_deleted", "_ingested_at"],
    ),
    "inventory_levels": (
        "rt_inventory_levels",
        ["branch_id", "ingredient_id", "quantity_on_hand", "reorder_point", "reorder_qty", "updated_at",
         "_version", "_deleted", "_ingested_at"],
    ),
    "inventory_movements": (
        "rt_inventory_movements",
        ["movement_id", "branch_id", "ingredient_id", "movement_type", "quantity_change", "reference_order_id",
         "moved_at", "_version", "_deleted", "_ingested_at"],
    ),
}


def to_stream_row(change, version, ingested_at):
    """Map a change to (target_table, row tuple), or None if the table is not streamed."""
    if change.table not in STREAM_TABLES:
        return None
    r = change.row or {}
    deleted = 1 if change.op == "d" else 0
    meta = (version, deleted, ch_dt(ingested_at))
    t = change.table
    if t == "branches":
        if deleted or change.op == "t":
            return None
        return STREAM_TABLES[t][0], (
            int(r["branch_id"]), r.get("branch_code") or "", r.get("branch_name") or "", r.get("city") or "",
            float(dec(r.get("latitude"))), float(dec(r.get("longitude"))), day(r.get("opened_on")),
            int(r.get("seats") or 0), int(bool(r.get("is_active"))), ch_dt(change.source_ts),
        )
    if t == "orders":
        row = (
            int(r["order_id"]), r.get("order_number") or "", int(r.get("branch_id") or 0),
            int(r.get("employee_id") or 0), int(r.get("customer_id") or 0),
            r.get("channel") or "", r.get("payment_method") or "", r.get("status") or "",
            dec(r.get("subtotal")), dec(r.get("discount_amount")), dec(r.get("total_amount")),
            ch_dt(ts(r.get("ordered_at"))), ch_dt(ts(r.get("updated_at"))),
        )
    elif t == "order_items":
        row = (
            int(r["order_item_id"]), int(r.get("order_id") or 0), int(r.get("product_id") or 0),
            int(r.get("quantity") or 0), dec(r.get("unit_price")), dec(r.get("discount_amount")),
            dec(r.get("line_total")),
        )
    elif t == "inventory_levels":
        row = (
            int(r["branch_id"]), int(r["ingredient_id"]), dec(r.get("quantity_on_hand")),
            dec(r.get("reorder_point")), dec(r.get("reorder_qty")), ch_dt(ts(r.get("updated_at"))),
        )
    else:  # inventory_movements
        row = (
            int(r["movement_id"]), int(r.get("branch_id") or 0), int(r.get("ingredient_id") or 0),
            r.get("movement_type") or "", dec(r.get("quantity_change")),
            int(r.get("reference_order_id") or 0), ch_dt(ts(r.get("moved_at"))),
        )
    return STREAM_TABLES[t][0], row + meta
