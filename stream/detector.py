"""Anomaly detector: Kafka change events -> alerts on the brewpulse.alerts topic.

Reads the same events as the warehouse loader but in its own consumer group, so neither waits for
the other. It never writes to ClickHouse. It reads it once, in the background, to remember the menu
and normal order sizes after a restart; if ClickHouse is down it detects anyway and tries again.

    python -m stream.detector
"""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from confluent_kafka import Producer

from common.config import clickhouse_client, setup_logging
from stream.anomaly import AnomalyEngine, Settings
from stream.debezium import parse
from stream.kafka import ALERT_TOPIC, BOOTSTRAP, CDC_TOPICS, BatchConsumer, decode

log = setup_logging("anomaly")
WARM_UP_WAIT = 20        # seconds to give ClickHouse before starting without it
WARM_UP_RETRY = 60


def read_memory():
    ch = clickhouse_client(retries=1, delay=0)
    try:
        return {
            "branches": ch.query("SELECT branch_id, branch_code, branch_name, latitude, longitude "
                                 "FROM dim_branch FINAL").result_rows,
            "products": ch.query("SELECT product_id, product_name, unit_price FROM v_product_current").result_rows,
            "ingredients": ch.query("SELECT ingredient_id, ingredient_name FROM dim_ingredient FINAL").result_rows,
            "totals": ch.query("""
                SELECT branch_id, groupArray(300)(toFloat64(total_amount))
                FROM (SELECT branch_id, total_amount FROM rt_orders FINAL
                      WHERE status = 'completed' AND _deleted = 0 ORDER BY ordered_at DESC LIMIT 300 BY branch_id)
                GROUP BY branch_id""").result_rows,
        }
    finally:
        ch.close()


def apply_memory(engine, memory):
    """Fill the gaps only: whatever the engine already learned from Kafka is newer."""
    for bid, code, name, lat, lon in memory["branches"]:
        engine.branches.setdefault(bid, {"code": code, "name": name, "lat": lat, "lon": lon})
    for pid, name, price in memory["products"]:
        engine.menu_price.setdefault(pid, price)
        engine.product_name.setdefault(pid, name)
    for iid, name in memory["ingredients"]:
        engine.ingredient_name.setdefault(iid, name)
    for bid, totals in memory["totals"]:
        stats = engine.order_stats[bid]
        if len(stats) < engine.s.min_history:
            for total in reversed(totals):
                stats.add(total)


class AnomalyDetector(BatchConsumer):
    def __init__(self):
        super().__init__("anomaly", [CDC_TOPICS], log)
        self.engine = AnomalyEngine(Settings())
        self.producer = Producer({"bootstrap.servers": BOOTSTRAP, "linger.ms": 20, "enable.idempotence": True})
        self.failed = None
        self.started = datetime.now(UTC)
        self.catching_up = set()     # partitions this group reads for the first time
        self.pool = ThreadPoolExecutor(1)
        self.memory = self.pool.submit(read_memory)
        self.retry_at = 0.0
        deadline = time.monotonic() + WARM_UP_WAIT
        while self.memory and time.monotonic() < deadline and self.running:
            self.tick()
            time.sleep(0.25)

    def tick(self):
        """Pick up the warm-up result when it is ready; ask again later if ClickHouse was not."""
        if self.memory is None:
            return
        if self.memory.done():
            try:
                memory = self.memory.result()
                apply_memory(self.engine, memory)
                self.memory = None
                self.pool.shutdown(wait=False)
                log.info("Warm-up: %d branches, %d products, order history for %d branches",
                         len(memory["branches"]), len(memory["products"]), len(memory["totals"]))
            except Exception as exc:  # noqa: BLE001 - detection does not depend on ClickHouse
                if not self.retry_at:
                    log.warning("Warm-up postponed, ClickHouse not ready: %s", str(exc)[:200])
                    self.retry_at = time.monotonic() + (5 if self.total == 0 else WARM_UP_RETRY)
                elif time.monotonic() >= self.retry_at:
                    self.retry_at = 0.0
                    self.memory = self.pool.submit(read_memory)

    def on_assign(self, consumer, partitions):
        # On its very first start this group reads days of old events. They teach the engine what is
        # normal, but must not raise alerts again for things that are long over.
        # Once anything is committed, an uncommitted topic is simply new and its events count.
        committed = consumer.committed(partitions, timeout=15)
        if all(p.offset < 0 for p in committed):
            self.catching_up.update((p.topic, p.partition) for p in committed)

    def handle(self, msg):
        value = decode(msg.value())
        change = parse(msg.topic(), value) if value is not None else None
        if change is None:
            return
        alerts = self.engine.process(change)
        if (msg.topic(), msg.partition()) in self.catching_up:
            if change.source_ts < self.started:
                return
            self.catching_up.discard((msg.topic(), msg.partition()))
        for a in alerts:
            log.warning("ALERT %s %s: %s", a.severity.upper(), a.rule, a.message)
            self.producer.produce(ALERT_TOPIC, key=a.alert_id, value=json.dumps(a.as_event()),
                                  on_delivery=self._delivered)
        self.producer.poll(0)

    def _delivered(self, err, _msg):
        if err is not None:
            self.failed = err

    def flush(self):
        # Every alert must be safely in Kafka before the events that caused it count as read.
        left = self.producer.flush(30)
        if left or self.failed:
            raise RuntimeError(f"Alerts not delivered to Kafka: {self.failed or f'{left} still waiting'}")


if __name__ == "__main__":
    AnomalyDetector().run()
