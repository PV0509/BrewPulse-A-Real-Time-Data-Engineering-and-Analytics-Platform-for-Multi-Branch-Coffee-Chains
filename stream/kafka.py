"""What every BrewPulse Kafka consumer shares.

Kafka hands the same change events to several independent consumers. Each one has its own consumer
group, so its own offsets: a slow or stopped consumer falls behind alone and catches up later,
while the others keep going.

    warehouse   change events + alerts  -> ClickHouse          stream/warehouse.py
    anomaly     change events           -> brewpulse.alerts    stream/detector.py
    notifier    brewpulse.alerts        -> Telegram            stream/notifier.py

Delivery is at-least-once: offsets are committed only after flush() has stored the batch, so every
output is keyed to make a replay harmless.
"""

import json
import signal
import time

from confluent_kafka import Consumer, KafkaError, KafkaException, TopicPartition

from common.config import env

BOOTSTRAP = env("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
ALERT_TOPIC = env("ALERT_TOPIC", "brewpulse.alerts")
CDC_TOPICS = "^brewpulse\\.public\\..*"
GROUPS = {
    # Keeps the name the single stream processor used, so it resumes where that one stopped.
    "warehouse": env("KAFKA_GROUP_ID", "brewpulse-stream-v1"),
    "anomaly": env("ANOMALY_GROUP_ID", "brewpulse-anomaly-v1"),
    "notifier": env("NOTIFIER_GROUP_ID", "brewpulse-notifier-v1"),
}
BATCH_SIZE = int(env("STREAM_BATCH_SIZE", "500"))
FLUSH_SECONDS = float(env("STREAM_FLUSH_SECONDS", "1.0"))


def decode(raw):
    if raw is None:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {"_raw": raw.decode("utf-8", errors="replace")}


class BatchConsumer:
    """Poll loop with micro-batches. Subclasses implement handle(msg) and flush()."""

    def __init__(self, name, topics, log):
        self.name, self.topics, self.log = name, topics, log
        self.running = True
        self.pending = 0
        self.offsets = {}        # (topic, partition) -> next offset, for the current batch
        self.total = 0
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, self._stop)
        self.consumer = Consumer({
            "bootstrap.servers": BOOTSTRAP,
            "group.id": GROUPS[name],
            "client.id": f"brewpulse-{name}",
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,
            "allow.auto.create.topics": False,
            "topic.metadata.refresh.interval.ms": 5000,
        })

    def _stop(self, _sig, _frame):
        self.running = False

    def handle(self, msg):
        raise NotImplementedError

    def flush(self):
        """Store everything handled since the last flush. Raise if that fails: nothing is committed then."""
        raise NotImplementedError

    def tick(self):
        """Called about four times a second, between messages."""

    def on_assign(self, consumer, partitions):
        """Called when Kafka gives this consumer its partitions."""

    def _flush(self, commit=True):
        if not self.pending:
            return
        self.flush()
        if commit:
            self.consumer.commit(offsets=[TopicPartition(t, p, o) for (t, p), o in self.offsets.items()],
                                 asynchronous=False)
        self.total += self.pending
        self.pending = 0
        self.offsets.clear()

    def _on_revoke(self, _consumer, _partitions):
        """Kafka is about to share out partitions again (a new topic is enough): finish the batch first."""
        self._flush()

    def _on_lost(self, _consumer, _partitions):
        """The partitions are already gone, so the offsets cannot be committed. The batch is read again."""
        self._flush(commit=False)

    def run(self):
        self.consumer.subscribe(self.topics, on_assign=self.on_assign, on_revoke=self._on_revoke,
                                on_lost=self._on_lost)
        self.log.info("Consumer group %s subscribed to %s on %s", GROUPS[self.name], self.topics, BOOTSTRAP)
        last_flush = last_tick = time.monotonic()
        try:
            while self.running:
                msg = self.consumer.poll(0.25)
                now = time.monotonic()
                if now - last_tick >= 0.25:
                    self.tick()
                    last_tick = now
                if msg is not None:
                    err = msg.error()
                    if err is None:
                        self.handle(msg)
                        self.pending += 1
                        self.offsets[(msg.topic(), msg.partition())] = msg.offset() + 1
                    elif not (err.retriable() or err.code() in (KafkaError.UNKNOWN_TOPIC_OR_PART,
                                                                KafkaError._PARTITION_EOF)):
                        raise KafkaException(err)
                if not self.pending:
                    last_flush = time.monotonic()
                elif self.pending >= BATCH_SIZE or time.monotonic() - last_flush >= FLUSH_SECONDS:
                    self._flush()
                    last_flush = time.monotonic()
            self._flush()
        finally:
            self.consumer.close()
            self.log.info("Stopped after %d messages", self.total)
