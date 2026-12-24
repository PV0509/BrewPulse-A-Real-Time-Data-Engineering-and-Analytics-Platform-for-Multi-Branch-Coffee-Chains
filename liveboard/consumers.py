"""State and lag of each Kafka consumer group, for the pipeline panel."""

import threading
import time

from confluent_kafka import ConsumerGroupTopicPartitions, TopicPartition
from confluent_kafka.admin import AdminClient, OffsetSpec

from common.config import setup_logging
from stream.kafka import BOOTSTRAP, GROUPS

log = setup_logging("consumers")
TTL = 4
_lock = threading.Lock()
_cache = {"at": 0.0, "data": []}
_admin = None


def _read():
    global _admin
    if _admin is None:
        _admin = AdminClient({"bootstrap.servers": BOOTSTRAP})
    described = _admin.describe_consumer_groups(list(GROUPS.values()), request_timeout=3)
    committed = {}
    for group in GROUPS.values():
        future = _admin.list_consumer_group_offsets([ConsumerGroupTopicPartitions(group)], request_timeout=3)[group]
        committed[group] = [p for p in future.result().topic_partitions if p.offset >= 0]
    wanted = {(p.topic, p.partition) for parts in committed.values() for p in parts}
    ends = {}
    if wanted:
        futures = _admin.list_offsets({TopicPartition(t, n): OffsetSpec.latest() for t, n in wanted}, request_timeout=3)
        ends = {(tp.topic, tp.partition): f.result().offset for tp, f in futures.items()}
    out = []
    for name, group in GROUPS.items():
        try:
            running = len(described[group].result().members) > 0
        except Exception:  # noqa: BLE001 - a group that never started does not exist yet
            running = False
        lag = sum(max(0, ends[(p.topic, p.partition)] - p.offset) for p in committed[group])
        out.append({"name": name, "running": running, "lag": lag if committed[group] else None})
    return out


def status():
    """Cached, and refreshed by one request at a time: every open board asks every 2 seconds."""
    if time.monotonic() - _cache["at"] > TTL and _lock.acquire(blocking=False):
        try:
            _cache["data"] = _read()
        except Exception as exc:  # noqa: BLE001 - the board works without this panel
            log.warning("Consumer groups not readable: %s", exc)
            _cache["data"] = []
        finally:
            _cache["at"] = time.monotonic()
            _lock.release()
    return _cache["data"]
