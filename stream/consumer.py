"""BrewPulse stream processor: Kafka (Debezium) -> ClickHouse, with live anomaly detection.

For every micro-batch of change events it
  1. lands the raw events in cdc_events (audit trail, like the week 7 lab),
  2. upserts typed rows into the rt_* stream tables,
  3. runs the anomaly engine and stores its alerts,
  4. commits the Kafka offsets, and only then
  5. publishes alerts to the brewpulse.alerts topic (and Telegram, if configured).

Offsets are committed only after ClickHouse accepted the batch, so delivery is
at-least-once; every target table is keyed so a replay is harmless.
"""

import json
import os
import signal
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import UTC, datetime

from confluent_kafka import Consumer, KafkaError, KafkaException, Producer

from common.config import clickhouse_client, env, setup_logging
from stream.anomaly import ALERT_COLUMNS, AnomalyEngine, Settings
from stream.debezium import STREAM_TABLES, ch_dt, parse, to_stream_row

log = setup_logging("stream")

BOOTSTRAP = env("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
TOPIC_PATTERN = "^brewpulse\\.public\\..*"
ALERT_TOPIC = env("ALERT_TOPIC", "brewpulse.alerts")
BATCH_SIZE = int(env("STREAM_BATCH_SIZE", "500"))
FLUSH_SECONDS = float(env("STREAM_FLUSH_SECONDS", "1.0"))
MAX_RETRIES = int(env("STREAM_MAX_RETRIES", "5"))
TELEGRAM_TOKEN = env("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT = env("TELEGRAM_CHAT_ID", "")

RAW_COLUMNS = ["topic", "kafka_partition", "kafka_offset", "operation", "message_key", "payload",
               "source_ts", "ingested_at"]

running = True


def _stop(_sig, _frame):
    global running
    running = False


signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)


def decode(raw):
    if raw is None:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {"_raw": raw.decode("utf-8", errors="replace")}


def warm_up(engine, ch):
    """Rebuild the engine's memory after a restart (offsets resume past the snapshot)."""
    try:
        for bid, code, name, lat, lon in ch.query(
                "SELECT branch_id, branch_code, branch_name, latitude, longitude FROM dim_branch FINAL").result_rows:
            engine.branches[bid] = {"code": code, "name": name, "lat": lat, "lon": lon}
        for pid, name, price in ch.query(
                "SELECT product_id, product_name, unit_price FROM v_product_current").result_rows:
            engine.menu_price[pid], engine.product_name[pid] = price, name
        for iid, name in ch.query("SELECT ingredient_id, ingredient_name FROM dim_ingredient FINAL").result_rows:
            engine.ingredient_name[iid] = name
        rows = ch.query(
            """
            SELECT branch_id, groupArray(300)(toFloat64(total_amount))
            FROM (SELECT branch_id, total_amount FROM rt_orders FINAL
                  WHERE status = 'completed' ORDER BY ordered_at DESC LIMIT 300 BY branch_id)
            GROUP BY branch_id
            """
        ).result_rows
        for bid, totals in rows:
            for t in reversed(totals):
                engine.order_stats[bid].add(t)
        log.info("Warm-up: %d branches, %d products, %d ingredients, order history for %d branches",
                 len(engine.branches), len(engine.menu_price), len(engine.ingredient_name), len(rows))
    except Exception:  # noqa: BLE001 - first start: dimensions may not exist yet
        log.warning("Warm-up skipped (warehouse still empty); the Debezium snapshot will fill the caches")


def notify_telegram(alert):
    if not (TELEGRAM_TOKEN and TELEGRAM_CHAT) or alert.severity != "high":
        return
    text = f"☕ BrewPulse {alert.severity.upper()} · {alert.rule}\n{alert.message}"
    data = urllib.parse.urlencode({"chat_id": TELEGRAM_CHAT, "text": text}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage", data=data, timeout=3)
    except Exception as exc:  # noqa: BLE001 - notifications are best effort
        log.warning("Telegram notification failed: %s", exc)


class Pipeline:
    def __init__(self):
        self.ch = clickhouse_client()
        self.engine = AnomalyEngine(Settings())
        warm_up(self.engine, self.ch)
        self.consumer = Consumer({
            "bootstrap.servers": BOOTSTRAP,
            "group.id": env("KAFKA_GROUP_ID", "brewpulse-stream-v1"),
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,
            "allow.auto.create.topics": False,
            "topic.metadata.refresh.interval.ms": 5000,
        })
        self.producer = Producer({"bootstrap.servers": BOOTSTRAP, "linger.ms": 50})
        self.raw, self.alerts = [], []
        self.stream = defaultdict(list)
        self.events_total = 0

    def handle(self, msg):
        now = datetime.now(UTC)
        value = decode(msg.value())
        key = decode(msg.key())
        change = parse(msg.topic(), value) if value is not None else None
        op = "tombstone" if value is None else (change.op if change else "other")
        source_ts = change.source_ts if change else now
        self.raw.append((
            msg.topic(), msg.partition(), msg.offset(), op,
            json.dumps(key, separators=(",", ":"), default=str) if key is not None else "",
            json.dumps(value, separators=(",", ":"), default=str) if value is not None else "",
            ch_dt(source_ts), ch_dt(now),
        ))
        if change is None:
            return
        mapped = to_stream_row(change, msg.offset(), now)
        if mapped:
            self.stream[mapped[0]].append(mapped[1])
        self.alerts.extend(self.engine.process(change))

    def pending(self):
        return len(self.raw)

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
        if not self.raw:
            return
        self._insert("cdc_events", self.raw, RAW_COLUMNS)
        columns = {target: cols for target, cols in STREAM_TABLES.values()}
        for table, rows in self.stream.items():
            self._insert(table, rows, columns[table])
        if self.alerts:
            self._insert("alerts", [a.as_row() for a in self.alerts], ALERT_COLUMNS)
        self.consumer.commit(asynchronous=False)
        self.events_total += len(self.raw)
        summary = ", ".join(f"{t}={len(r)}" for t, r in self.stream.items())
        log.info("Committed %d events (%s)%s", len(self.raw), summary or "no stream rows",
                 f", {len(self.alerts)} alert(s)" if self.alerts else "")
        for a in self.alerts:
            log.warning("ALERT %s %s: %s", a.severity.upper(), a.rule, a.message)
            payload = {"alert_id": a.alert_id, "rule": a.rule, "severity": a.severity, "message": a.message,
                       "branch_id": a.branch_id, "order_id": a.order_id, "event_time": a.event_time.isoformat()}
            self.producer.produce(ALERT_TOPIC, key=a.alert_id, value=json.dumps(payload))
            notify_telegram(a)
        self.producer.poll(0)
        self.raw, self.alerts = [], []
        self.stream = defaultdict(list)

    def run(self):
        self.consumer.subscribe([TOPIC_PATTERN])
        log.info("Subscribed to %s on %s", TOPIC_PATTERN, BOOTSTRAP)
        last_flush = time.monotonic()
        try:
            while running:
                msg = self.consumer.poll(0.25)
                if msg is not None:
                    err = msg.error()
                    if err:
                        if err.retriable() or err.code() in (KafkaError.UNKNOWN_TOPIC_OR_PART,
                                                             KafkaError._PARTITION_EOF):
                            log.debug("Transient Kafka error: %s", err)
                        else:
                            raise KafkaException(err)
                    else:
                        self.handle(msg)
                if self.pending() and (self.pending() >= BATCH_SIZE or time.monotonic() - last_flush >= FLUSH_SECONDS):
                    self.flush()
                    last_flush = time.monotonic()
                elif not self.pending():
                    last_flush = time.monotonic()
            self.flush()
        finally:
            self.consumer.close()
            self.producer.flush(5)
            log.info("Stream processor stopped after %d events", self.events_total)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUNBUFFERED", "1")
    Pipeline().run()
