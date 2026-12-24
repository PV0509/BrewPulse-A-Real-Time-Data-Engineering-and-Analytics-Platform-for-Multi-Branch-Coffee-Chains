"""Alert notifier: brewpulse.alerts -> Telegram (HIGH alerts only).

A slow or unreachable Telegram holds up this consumer and nothing else. Without a bot token it
still reads the alerts and logs them.

    python -m stream.notifier
"""

import time
import urllib.parse
import urllib.request
from collections import OrderedDict
from datetime import UTC, datetime, timedelta

from common.config import env, setup_logging
from stream.kafka import ALERT_TOPIC, BatchConsumer, decode

log = setup_logging("notifier")
TOKEN = env("TELEGRAM_BOT_TOKEN", "")
CHAT = env("TELEGRAM_CHAT_ID", "")
MAX_AGE = timedelta(minutes=60)     # after a long stop, do not send yesterday's news


class AlertNotifier(BatchConsumer):
    def __init__(self):
        super().__init__("notifier", [ALERT_TOPIC], log)
        self.seen = OrderedDict()   # alert ids already handled: a replay must not notify twice
        log.info("Telegram is %s", "on" if TOKEN and CHAT else "not configured: alerts are only logged")

    def handle(self, msg):
        alert = decode(msg.value())
        # Messages without detected_at come from the old stream processor, which notified by itself.
        if not isinstance(alert, dict) or "detected_at" not in alert or alert["alert_id"] in self.seen:
            return
        self.seen[alert["alert_id"]] = True
        if len(self.seen) > 5000:
            self.seen.popitem(last=False)
        if alert["severity"] != "high" or datetime.now(UTC) - datetime.fromisoformat(alert["detected_at"]) > MAX_AGE:
            return
        log.info("HIGH %s: %s", alert["rule"], alert["message"])
        if TOKEN and CHAT:
            self.send(f"☕ BrewPulse HIGH · {alert['rule']}\n{alert['message']}")

    def send(self, text):
        data = urllib.parse.urlencode({"chat_id": CHAT, "text": text}).encode()
        for attempt in range(3):
            try:
                urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN}/sendMessage", data=data, timeout=5)
                return
            except Exception as exc:  # noqa: BLE001 - notifications are best effort
                # The error text can carry the URL, and the URL carries the token.
                log.warning("Telegram attempt %d failed: %s", attempt + 1, str(exc).replace(TOKEN, "***"))
                time.sleep(2 ** attempt)

    def flush(self):
        """Nothing to store: each message is sent as it is read."""


if __name__ == "__main__":
    AlertNotifier().run()
