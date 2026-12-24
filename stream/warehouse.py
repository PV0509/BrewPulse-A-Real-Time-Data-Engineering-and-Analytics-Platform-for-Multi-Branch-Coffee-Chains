"""Warehouse loader: Kafka -> ClickHouse. Loads data and nothing else.

For every micro-batch it
  1. lands the raw change events in cdc_events (audit trail, like the week 7 lab),
  2. upserts typed rows into the rt_* stream tables,
  3. stores the alerts the anomaly detector published to brewpulse.alerts.

    python -m stream.warehouse
"""

import json
import time
from collections import defaultdict
from datetime import UTC, datetime

from common.config import clickhouse_client, env, setup_logging
from stream.anomaly import ALERT_COLUMNS, alert_row
from stream.debezium import STREAM_TABLES, ch_dt, parse, to_stream_row
from stream.kafka import ALERT_TOPIC, CDC_TOPICS, BatchConsumer, decode

log = setup_logging("warehouse")

MAX_RETRIES = int(env("STREAM_MAX_RETRIES", "5"))
RAW_COLUMNS = ["topic", "kafka_partition", "kafka_offset", "operation", "message_key", "payload",
               "source_ts", "ingested_at"]


class WarehouseLoader(BatchConsumer):
    def __init__(self):
        super().__init__("warehouse", [CDC_TOPICS, ALERT_TOPIC], log)
        self.ch = clickhouse_client()
        self.columns = {target: cols for target, cols in STREAM_TABLES.values()}
        self.reset()

    def reset(self):
        self.raw, self.alerts = [], []
        self.stream = defaultdict(list)

    def handle(self, msg):
        now = datetime.now(UTC)
        value = decode(msg.value())
        if msg.topic() == ALERT_TOPIC:
            row = alert_row(value)
            if row:
                self.alerts.append(row)
            return
        key = decode(msg.key())
        change = parse(msg.topic(), value) if value is not None else None
        op = "tombstone" if value is None else (change.op if change else "other")
        self.raw.append((
            msg.topic(), msg.partition(), msg.offset(), op,
            json.dumps(key, separators=(",", ":"), default=str) if key is not None else "",
            json.dumps(value, separators=(",", ":"), default=str) if value is not None else "",
            ch_dt(change.source_ts if change else now), ch_dt(now),
        ))
        mapped = to_stream_row(change, msg.offset(), now) if change else None
        if mapped:
            self.stream[mapped[0]].append(mapped[1])

    def _insert(self, table, rows, columns):
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                self.ch.insert(table, rows, column_names=columns)
                return
            except Exception:
                if attempt == MAX_RETRIES:
                    log.exception("Insert into %s failed %d times; offsets stay uncommitted", table, attempt)
                    raise
                delay = min(2 ** (attempt - 1), 30)
                log.warning("Insert into %s failed (attempt %d/%d), retrying in %ds", table, attempt, MAX_RETRIES,
                            delay)
                time.sleep(delay)

    def flush(self):
        if self.raw:
            self._insert("cdc_events", self.raw, RAW_COLUMNS)
        for table, rows in self.stream.items():
            self._insert(table, rows, self.columns[table])
        if self.alerts:
            self._insert("alerts", self.alerts, ALERT_COLUMNS)
        summary = ", ".join(f"{t}={len(r)}" for t, r in self.stream.items())
        log.info("Loaded %d events (%s), %d alert(s)", len(self.raw), summary or "no stream rows", len(self.alerts))
        self.reset()


if __name__ == "__main__":
    WarehouseLoader().run()
