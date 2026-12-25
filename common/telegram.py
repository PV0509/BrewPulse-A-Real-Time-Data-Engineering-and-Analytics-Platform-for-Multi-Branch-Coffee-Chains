"""A small Telegram Bot API client. The token is never logged and never part of an error."""

import json
import time
import urllib.error
import urllib.request

from common.config import env

TOKEN = env("TELEGRAM_BOT_TOKEN", "")
API = env("TELEGRAM_API_URL", "https://api.telegram.org")


class TelegramError(Exception):
    """code 0 means Telegram was not reached; 403 means the person blocked the bot."""

    def __init__(self, code, description, retry_after=0):
        super().__init__(f"Telegram {code}: {description}")
        self.code, self.retry_after = code, retry_after


def call(method, http_timeout=10, **params):
    request = urllib.request.Request(f"{API}/bot{TOKEN}/{method}", data=json.dumps(params).encode(),
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=http_timeout) as response:
            return json.loads(response.read())["result"]
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read())
        except ValueError:
            body = {}
        error = TelegramError(exc.code, body.get("description", "no details"),
                              (body.get("parameters") or {}).get("retry_after", 0))
    except (OSError, ValueError) as exc:
        error = TelegramError(0, type(exc).__name__)
    raise error  # outside the except blocks, so no traceback carries the URL and its token


def send(chat_id, text, buttons=None, keyboard=None):
    """Send an HTML message. buttons: rows of (label, callback data or https page) under it. Returns the message id."""
    params = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if buttons:
        params["reply_markup"] = inline(buttons)
    elif keyboard:
        params["reply_markup"] = {"keyboard": [[{"text": t} for t in row] for row in keyboard],
                                  "resize_keyboard": True, "is_persistent": True}
    try:
        return call("sendMessage", **params)["message_id"]
    except TelegramError as exc:
        if exc.code != 429 or exc.retry_after > 30:
            raise
        time.sleep(exc.retry_after + 1)
        return call("sendMessage", **params)["message_id"]


def inline(buttons):
    """An https address opens as a Mini App inside Telegram; anything else comes back to the bot."""
    return {"inline_keyboard": [[{"text": t, "web_app": {"url": d}} if d.startswith("https://") else
                                 {"text": t, "callback_data": d} for t, d in row] for row in buttons]}
