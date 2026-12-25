"""The Telegram Mini App: the photo menu a seller opens from the bot to take an order.

Telegram only opens pages on a public https address. So this is a separate small service with the
order page and nothing else: the website, the dashboards and the databases stay on this computer.

There is no password here. Telegram signs who opened the page (initData) with the bot's token; the
signature is checked on every request, and the chat must be connected to an active seller account.

    uvicorn telegram_bot.miniapp:app
"""

import hashlib
import hmac
import html
import json
import os
import threading
import time
from collections import OrderedDict
from urllib.parse import parse_qsl

from fastapi import BackgroundTasks, Body, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from common.config import setup_logging
from common.telegram import TOKEN, TelegramError, send
from liveboard import orders
from liveboard.auth import User
from telegram_bot import links

log = setup_logging("miniapp")
MAX_AGE = 6 * 3600          # seconds a page may stay open before it must be opened again
MAX_BODY = 20_000
DIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "liveboard", "static", "mini")

app = FastAPI(title="BrewPulse Mini App", docs_url=None, redoc_url=None, openapi_url=None)
placed = OrderedDict()      # (user id, request id) -> answer, so a repeated request is not a second order
place_lock = threading.Lock()


def telegram_id(init_data: str) -> int:
    """The Telegram user who opened the page, or 401 if Telegram did not sign this."""
    fields = dict(parse_qsl(init_data, keep_blank_values=True))
    given = fields.pop("hash", "")
    text = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, text.encode(), hashlib.sha256).hexdigest()
    if not TOKEN or not hmac.compare_digest(expected.encode(), given.encode()):
        raise HTTPException(401, "Open this page from the BrewPulse bot in Telegram.")
    try:
        age, person = time.time() - int(fields["auth_date"]), int(json.loads(fields["user"])["id"])
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(401, "Open this page from the BrewPulse bot in Telegram.") from exc
    if age > MAX_AGE:
        raise HTTPException(401, "This page is too old. Close it and press New order again.")
    return person


def seller(x_telegram_init: str = Header("")) -> tuple[User, int]:
    chat_id = telegram_id(x_telegram_init)      # in a private chat, the chat id is the person's id
    user = links.user_of(chat_id)
    if user is None:
        raise HTTPException(403, "Connect your BrewPulse account to the bot first.")
    if not user.can("take_orders_telegram"):
        raise HTTPException(403, "Only sellers take orders in Telegram.")
    return user, chat_id


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.method == "POST":
        size = request.headers.get("content-length", "")
        if not size.isdigit() or int(size) > MAX_BODY:
            return JSONResponse({"detail": "The order is too large"}, 413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if not request.url.path.startswith("/assets/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/menu")
def api_menu(who=Depends(seller)):
    user, _ = who
    return {"name": user.full_name, "branch": user.branch_name, "menu": orders.menu()}


def receipt(chat_id, done, items):
    names = {p["id"]: p["name"] for p in orders.menu()}
    lines = [f"{int(i['quantity'])} × {html.escape(names.get(int(i['product_id']), 'item'))}" for i in items]
    paid = "cash" if done["payment_method"] == "cash" else "QR"
    try:
        send(chat_id, f"✅ <b>Order placed</b>\n<code>{html.escape(done['order_number'])}</code>\n\n" + "\n".join(lines)
             + f"\n\n<b>${done['total_amount']:,.2f}</b> paid by {paid}")
    except TelegramError as exc:
        log.warning("Receipt not sent: %s", exc)


@app.post("/api/orders")
def api_place(background: BackgroundTasks, body: dict = Body(...), who=Depends(seller)):
    user, chat_id = who
    request_id, items = str(body.get("request_id") or "")[:64], body.get("items")
    if not request_id:
        raise HTTPException(400, "The order has no request id")
    with place_lock:
        done = placed.get((user.id, request_id))
        if done:
            return done
        done = orders.place(user, str(body.get("payment", "")), items)
        placed[(user.id, request_id)] = done
        if len(placed) > 1000:
            placed.popitem(last=False)
    background.add_task(receipt, chat_id, done, items)
    return done


@app.get("/")
def page():
    return FileResponse(os.path.join(DIST, "mini.html"))


if os.path.isdir(os.path.join(DIST, "assets")):
    app.mount("/assets", StaticFiles(directory=os.path.join(DIST, "assets")), name="assets")
