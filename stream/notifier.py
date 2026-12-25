"""Alert notifier: brewpulse.alerts -> Telegram (HIGH alerts only).

Each alert goes to the manager of its branch and to the super admin, if they connected the
Telegram bot and did not mute alerts (see telegram_bot/links.py), and to TELEGRAM_CHAT_ID if that
is set. A slow or unreachable Telegram holds up this consumer and nothing else. Without a bot
token it still reads the alerts and logs them.

    python -m stream.notifier
"""

import html
import time
from collections import OrderedDict
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from common.config import BUSINESS_TZ, env, setup_logging
from common.telegram import TOKEN, TelegramError, send
from stream.kafka import ALERT_TOPIC, BatchConsumer, decode
from telegram_bot import links

log = setup_logging("notifier")
CHAT = env("TELEGRAM_CHAT_ID", "")
MAX_AGE = timedelta(minutes=60)     # after a long stop, do not send yesterday's news
TZ = ZoneInfo(BUSINESS_TZ)

# rule -> (title, what to do about it)
WORDING = {
    "LARGE_ORDER": ("Very large order", "Ask the branch if this order is real."),
    "HEAVY_DISCOUNT": ("Very big discount", "Ask the staff member why they gave it."),
    "REFUND_BURST": ("Many refunds in a short time", "Check these refunds with the staff member."),
    "IMPOSSIBLE_TRAVEL": ("Loyalty card used in two places", "Someone may be sharing or copying this card."),
    "STOCK_OUT": ("Out of stock", "Order more, or stop selling drinks that need it."),
}


def alert_text(alert, names):
    """One alert as a short message: what happened, where, and what to do."""
    esc = html.escape
    title, advice = WORDING.get(alert["rule"], (alert["rule"].replace("_", " ").capitalize(), ""))
    when = datetime.fromisoformat(alert["event_time"]).astimezone(TZ)
    lines = [f"🚨 <b>{esc(title)}</b>", esc(alert.get("plain") or alert["message"]), ""]
    if names.get("branch"):
        lines.append(f"📍 {esc(names['branch'])}")
    lines.append(f"🕒 {when:%H:%M, %d %b}")
    if names.get("staff"):
        lines.append(f"👤 {esc(names['staff'])}")
    if names.get("order"):
        lines.append(f"🧾 <code>{esc(names['order'])}</code>")
    if advice:
        lines += ["", f"👉 {esc(advice)}"]
    return "\n".join(lines)


class AlertNotifier(BatchConsumer):
    def __init__(self):
        super().__init__("notifier", [ALERT_TOPIC], log)
        self.seen = OrderedDict()   # alert ids already handled: a replay must not notify twice
        log.info("Telegram is %s", "on" if TOKEN else "not configured: alerts are only logged")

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
        if TOKEN:
            chats = self.chats(alert["branch_id"])
            if chats:
                text = alert_text(alert, self.names(alert))
                for chat_id in chats:
                    self.send(chat_id, text)

    def names(self, alert):
        try:
            return links.alert_names(alert["branch_id"], alert["order_id"], alert["employee_id"])
        except Exception as exc:  # noqa: BLE001 - the alert still makes sense without them
            log.warning("Names for the alert not readable: %s", str(exc)[:200])
            return {}

    def chats(self, branch_id):
        found = [CHAT] if CHAT else []
        for attempt in range(2):    # the first try may only discover that PostgreSQL restarted
            try:
                return found + [c for c in links.alert_chats(branch_id) if str(c) != CHAT]
            except Exception as exc:  # noqa: BLE001 - notifications are best effort
                log.warning("Connected chats not readable (attempt %d): %s", attempt + 1, str(exc)[:200])
        return found

    def send(self, chat_id, text):
        for attempt in range(3):
            try:
                send(chat_id, text, buttons=None if str(chat_id) == CHAT else [[("🔕 Turn alerts off", "alerts:off")]])
                return
            except TelegramError as exc:
                log.warning("Telegram attempt %d failed: %s", attempt + 1, exc)
                if exc.code == 403:
                    links.drop_chat(chat_id)
                if 400 <= exc.code < 500:
                    return
                time.sleep(2 ** attempt)

    def flush(self):
        """Nothing to store: each message is sent as it is read."""


if __name__ == "__main__":
    AlertNotifier().run()
