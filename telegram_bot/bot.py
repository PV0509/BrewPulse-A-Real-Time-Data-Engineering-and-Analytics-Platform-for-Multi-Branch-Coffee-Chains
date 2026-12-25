"""BrewPulse Telegram bot: a quick view, new orders and refunds from a phone.

It calls the same functions as the website (liveboard/orders.py), so roles, branches and the
sellers' 7-day limit are the same in both places. It asks Telegram for messages (long polling),
so it needs no public address. HIGH alerts are sent by the notifier, a Kafka consumer.

    python -m telegram_bot.bot
"""

import html
import json
import re
import signal
import threading
import time
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from common.config import BUSINESS_TZ, clickhouse_client, env, setup_logging
from common.telegram import TOKEN, TelegramError, call, inline, send
from liveboard import orders
from liveboard.auth import User, db, scope_branch
from telegram_bot import links

log = setup_logging("telegram")
TZ = ZoneInfo(BUSINESS_TZ)
SYNC_SECONDS = 3
REASON_SECONDS = 600
CART_SECONDS = 1800      # an order nobody touches for this long is closed
MAX_QTY = 50             # the same limit as place_order()
ORDER_NUMBER = re.compile(r"^[A-Z0-9]{2,8}-\d{6}-[A-Z0-9]+$")
CODE = re.compile(rf"^[{links.ALPHABET}]{{{links.CODE_LENGTH}}}$")

NEW = "🛒 New order"
SALES, ORDERS, ASK, REFUNDS, ALERTS = ("📊 Today's sales", "📋 Today's orders", "↩️ Request a refund",
                                       "↩️ Refund requests", "🔔 Alerts")
COMMANDS = {"/new": NEW, "/sales": SALES, "/orders": ORDERS, "/refund": ASK, "/refunds": REFUNDS, "/alerts": ALERTS}
NOT_CONNECTED = ("👋 This is the BrewPulse bot.\n\nTo connect it, sign in on the BrewPulse website, press the "
                 "<b>paper plane</b> button at the top right, and send me the code it shows.")

stopping = threading.Event()
refund_lock = threading.Lock()
waiting_reason = {}     # chat_id -> (user_id, order_id, order_number, deadline)
carts = {}              # chat_id -> the order being put together: user_id, message_id, menu, items, deadline
_clickhouse = None
esc = html.escape


def local(iso, fmt="%H:%M"):
    return datetime.fromisoformat(iso).astimezone(TZ).strftime(fmt)


def menu(user: User):
    if user.can("decide_refund"):
        return [[SALES, ORDERS], [REFUNDS, ALERTS]]
    first = [[NEW]] if user.can("take_orders_telegram") else []
    return first + [[SALES, ORDERS], [ASK]]


# ---------------------------------------------------------------- what people can ask for
def query(sql):
    global _clickhouse
    try:
        _clickhouse = _clickhouse or clickhouse_client(retries=1, delay=0)
        return _clickhouse.query(sql).result_rows
    except Exception as exc:
        _clickhouse = None
        log.warning("ClickHouse not available: %s", str(exc)[:200])
        raise HTTPException(503, "Sales numbers are not available right now. Try again in a minute.") from exc


def show_sales(chat_id, user):
    """From the warehouse, like the live board, so both show the same numbers. Sellers get their own sales."""
    if not user.can("view_board"):
        mine = orders.my_sales(user)
        lines = ["📊 <b>My sales today</b>", "", f"Cash: <b>${mine['cash']:,.2f}</b>", f"QR: ${mine['qr']:,.2f}"]
        if mine["other"]:
            lines.append(f"Card and delivery: ${mine['other']:,.2f}")
        lines += [f"Total: <b>${mine['total']:,.2f}</b> · {mine['orders']} orders", ""]
        send(chat_id, "\n".join(lines + [f"{esc(i['name'])} × {i['qty']}" for i in mine["items"]]))
        return
    branch = scope_branch(user, None)
    only = f"AND branch_id = {int(branch['id'])}" if branch else ""
    today = f"""FROM (SELECT * FROM rt_orders FINAL WHERE _deleted = 0)
                WHERE toDate(toTimeZone(ordered_at, '{BUSINESS_TZ}')) = toDate(now(), '{BUSINESS_TZ}') {only}"""
    done = "status = 'completed'"
    n, revenue, cash, refunded = query(f"""
        SELECT countIf({done}), toFloat64(sumIf(total_amount, {done})),
               toFloat64(sumIf(total_amount, {done} AND payment_method = 'cash')), countIf(status = 'refunded') {today}""")[0]
    lines = [f"📊 <b>Today · {esc(branch['name']) if branch else 'all branches'}</b>", "",
             f"Sales: <b>${revenue:,.2f}</b>", f"Orders: <b>{n:,}</b>"]
    if n:
        lines += [f"Average order: ${revenue / n:,.2f}", f"Cash: ${cash:,.2f} · QR and other: ${revenue - cash:,.2f}"]
    lines.append(f"Refunded orders: {refunded}")
    if branch is None:
        per_branch = query(f"""
            SELECT b.branch_code, t.n, t.revenue FROM
              (SELECT branch_id, countIf({done}) AS n, toFloat64(sumIf(total_amount, {done})) AS revenue {today}
               GROUP BY branch_id) AS t
            JOIN (SELECT branch_id, branch_code FROM dim_branch FINAL) AS b ON b.branch_id = t.branch_id
            ORDER BY t.revenue DESC""")
        lines += [""] + [f"<b>{esc(code)}</b>  ${money:,.2f} · {count:,} order{'' if count == 1 else 's'}" for code, count, money in per_branch]
    send(chat_id, "\n".join(lines))


# ---------------------------------------------------------------- a new order: one message that changes as you tap
def cart_total(cart):
    return sum(round(cart["menu"][pid]["price"] * 100) * qty for pid, qty in cart["items"].items()) / 100


def cart_text(cart, title, hint=""):
    lines = [f"<b>{title}</b>", ""]
    for pid, qty in cart["items"].items():
        p = cart["menu"][pid]
        lines.append(f"{qty} × {esc(p['name'])}  ${p['price'] * qty:,.2f}")
    if cart["items"]:
        lines += ["", f"Total: <b>${cart_total(cart):,.2f}</b>"]
    return "\n".join(lines + (["", hint] if hint else [])).strip()


def review_button(cart):
    return [[(f"🧾 Review and pay · ${cart_total(cart):,.2f}", "new:review")]] if cart["items"] else []


def categories(cart):
    return list(dict.fromkeys(p["category"] for p in cart["menu"].values()))


def home_view(cart):
    names = [(name, f"new:cat:{i}") for i, name in enumerate(categories(cart))]
    rows = [names[i:i + 2] for i in range(0, len(names), 2)]
    return cart_text(cart, NEW, "What did the customer order?"), rows + review_button(cart) + [[("✖️ Cancel order", "new:cancel")]]


def category_view(cart, index):
    name = categories(cart)[index]
    rows = [[(f"{'✅ ' + str(cart['items'][pid]) + ' × ' if pid in cart['items'] else ''}{p['name']} · ${p['price']:,.2f}",
              f"new:add:{pid}")] for pid, p in cart["menu"].items() if p["category"] == name]
    return cart_text(cart, NEW, f"{esc(name)}: tap an item to add one."), rows + [[("⬅️ Back to menu", "new:home")]] + review_button(cart)


def review_view(cart):
    if not cart["items"]:
        return home_view(cart)
    rows = [[(f"➖ {cart['menu'][pid]['name']}", f"new:less:{pid}"), ("➕ One more", f"new:more:{pid}")] for pid in cart["items"]]
    return (cart_text(cart, "🧾 Check the order", "How did the customer pay? Tapping <b>Cash</b> or <b>QR</b> places the order."),
            rows + [[("⬅️ Add something else", "new:home")], [("💵 Cash", "new:pay:cash"), ("📱 QR", "new:pay:aba_qr")],
                    [("✖️ Cancel order", "new:cancel")]])


def miniapp_url():
    """Where Telegram can open the photo menu, or None while there is no public link.
    The free tunnel gets a new address at every start, so it is asked each time. After an internet
    cut it still names its old, dead address, so /ready (503 when disconnected) is checked first."""
    fixed = env("MINIAPP_URL", "")
    if fixed:
        return fixed if fixed.startswith("https://") else None
    try:
        info = env("TUNNEL_INFO_URL", "http://tunnel:2000/quicktunnel")
        urllib.request.urlopen(info.rsplit("/", 1)[0] + "/ready", timeout=2).close()
        with urllib.request.urlopen(info, timeout=2) as response:
            host = json.loads(response.read()).get("hostname")
        return f"https://{host}" if host else None
    except (OSError, ValueError):
        return None


def new_order(chat_id, user):
    url = miniapp_url()
    if url is None:
        start_order(chat_id, user)
        return
    send(chat_id, f"<b>{NEW}</b>\n\nOpen the menu, tap the photos, then choose Cash or QR.",
         buttons=[[("☕ Open the menu", url)], [("Order here in the chat instead", "new:chat")]])


def start_order(chat_id, user):
    cart = {"user_id": user.id, "menu": {p["id"]: p for p in orders.menu()}, "items": {},
            "deadline": time.monotonic() + CART_SECONDS}
    text, buttons = home_view(cart)
    cart["message_id"] = send(chat_id, text, buttons=buttons)
    carts[chat_id] = cart


def on_order_button(chat_id, message_id, user, value):
    """One tap on the order message. Returns the short note Telegram shows, if any."""
    if value == "chat":
        start_order(chat_id, user)
        return ""
    cart = carts.get(chat_id)
    if (cart is None or cart["message_id"] != message_id or cart["user_id"] != user.id
            or time.monotonic() > cart["deadline"]):
        raise HTTPException(409, f"This order is closed. Press {NEW} to start again.")
    cart["deadline"] = time.monotonic() + CART_SECONDS
    step, _, arg = value.partition(":")
    items, note = cart["items"], ""
    if step == "pay" and arg in ("cash", "aba_qr") and items:
        return place_cart(chat_id, user, cart, arg)
    if step == "cancel":
        carts.pop(chat_id)
        text, buttons = "Order cancelled. Nothing was saved.", []
    elif step in ("add", "more", "less") and arg.isdigit() and int(arg) in cart["menu"]:
        pid = int(arg)
        qty = items.get(pid, 0) + (-1 if step == "less" else 1)
        if qty > MAX_QTY:
            return f"{MAX_QTY} is the most for one item"
        if qty > 0:
            items[pid] = qty
        else:
            items.pop(pid, None)
        product = cart["menu"][pid]
        note = f"{max(qty, 0)} × {product['name']}"
        text, buttons = (category_view(cart, categories(cart).index(product["category"])) if step == "add"
                         else review_view(cart))
    elif step == "cat" and arg.isdigit() and int(arg) < len(categories(cart)):
        text, buttons = category_view(cart, int(arg))
    elif step == "review":
        text, buttons = review_view(cart)
    else:
        text, buttons = home_view(cart)
    call("editMessageText", chat_id=chat_id, message_id=message_id, text=text, parse_mode="HTML", reply_markup=inline(buttons))
    return note


def place_cart(chat_id, user, cart, payment):
    carts.pop(chat_id)      # first, so a second tap can never place the order twice
    try:
        done = orders.place(user, payment, [{"product_id": pid, "quantity": qty} for pid, qty in cart["items"].items()])
    except HTTPException as exc:
        if exc.status_code < 500:       # refused, so certainly not saved: the seller can correct it
            carts[chat_id] = cart
            raise
        raise HTTPException(500, f"Something went wrong. Look in {ORDERS} before you enter this order again.") from exc
    text = (f"✅ <b>Order placed</b>\n<code>{esc(done['order_number'])}</code>\n\n"
            + "\n".join(f"{qty} × {esc(cart['menu'][pid]['name'])}" for pid, qty in cart["items"].items())
            + f"\n\n<b>${done['total_amount']:,.2f}</b> paid by {'cash' if payment == 'cash' else 'QR'}")
    try:
        call("editMessageText", chat_id=chat_id, message_id=cart["message_id"], text=text, parse_mode="HTML",
             reply_markup=inline([]))
    except TelegramError:
        send(chat_id, text)
    return "Order placed"


def order_line(o):
    state = "" if o["status"] == "completed" else f" · <b>{o['status']}</b>"
    if o["refund_pending"]:
        state = " · <b>refund waiting</b>"
    return (f"<code>{esc(o['order_number'])}</code> {local(o['ordered_at'])}\n"
            f"{esc(o['items'] or 'no items')} · ${o['total_amount']:,.2f}{state}")


def show_orders(chat_id, user):
    branch = scope_branch(user, None)
    found = orders.recent(branch, days=1, limit=10)
    where = branch["code"] if branch else "all branches"
    if not found:
        send(chat_id, f"No orders today yet at {esc(where)}.")
        return
    send(chat_id, f"📋 <b>Latest orders today · {esc(where)}</b>\n\n" + "\n\n".join(order_line(o) for o in found))


def show_one_order(chat_id, user, number):
    found = [o for o in orders.recent(scope_branch(user, None), q=number, days=user.history_days, limit=5)
             if o["order_number"].upper() == number]
    if not found:
        send(chat_id, "I can't find that order. Check the number and that it is from your branch"
                      + (f" and the last {user.history_days} days." if user.history_days else "."))
        return
    o = found[0]
    can_ask = user.can("request_refund") and o["status"] == "completed" and not o["refund_pending"]
    send(chat_id, f"{order_line(o)}\n{local(o['ordered_at'], '%d %b %Y')} · {esc(o['employee'] or '')}",
         buttons=[[(ASK, f"ask:{o['order_id']}")]] if can_ask else None)


def choose_refund(chat_id, user):
    found = [o for o in orders.recent(scope_branch(user, None), status="completed", days=1, limit=30)
             if not o["refund_pending"]][:8]
    if not found:
        send(chat_id, f"No orders today to refund. For an older one (last {user.history_days} days), send me its order number.")
        return
    send(chat_id, f"Which order? For an older one (last {user.history_days} days), send me its order number.",
         buttons=[[(f"{local(o['ordered_at'])} · ${o['total_amount']:,.2f} · {o['items'] or o['order_number']}"[:60],
                    f"ask:{o['order_id']}")] for o in found])


def ask_reason(chat_id, user, order_id):
    # The number is only for the message; the database checks the order again when the reason arrives.
    with db().cursor() as cur:
        cur.execute("SELECT order_number FROM orders WHERE order_id = %s AND branch_id = %s", (order_id, user.branch_id))
        row = cur.fetchone()
    if row is None:
        raise HTTPException(404, "Order not found")
    waiting_reason[chat_id] = (user.id, order_id, row[0], time.monotonic() + REASON_SECONDS)
    send(chat_id, f"Why should <code>{esc(row[0])}</code> be refunded?\nType the reason, for example: "
                  "<i>customer got the wrong drink</i>", buttons=[[("Cancel", "cancel")]])


def take_reason(chat_id, user, text):
    user_id, order_id, number, deadline = waiting_reason[chat_id]
    if user_id != user.id or time.monotonic() > deadline:
        waiting_reason.pop(chat_id, None)
        return False
    orders.request_refund(user, order_id, text[:500])
    waiting_reason.pop(chat_id, None)
    send(chat_id, f"✅ Request sent for <code>{esc(number)}</code>. I'll tell you when your manager decides.")
    return True


def refund_text(r):
    return (f"↩️ <b>Refund request · {esc(r['branch_code'])}</b>\n<code>{esc(r['order_number'])}</code> · "
            f"<b>${r['total_amount']:,.2f}</b>\n“{esc(r['reason'])}”\nAsked by {esc(r['requested_by'])}")


def send_refund(chat_id, user_id, r):
    rid = r["request_id"]
    message_id = send(chat_id, refund_text(r), buttons=[[("✅ Approve", f"yes:{rid}"), ("❌ Reject", f"no:{rid}")]])
    remember(rid, user_id, chat_id, message_id)


def show_refunds(chat_id, user):
    pending = [r for r in orders.refunds(scope_branch(user, None)) if r["status"] == "pending"]
    if not pending:
        send(chat_id, "No refund requests are waiting. 👍")
        return
    if len(pending) > 10:
        send(chat_id, f"{len(pending)} requests are waiting. Here are the newest 10.")
    with refund_lock:
        for r in pending[:10]:
            send_refund(chat_id, user.id, r)


def show_alerts(chat_id, user):
    on = links.alerts_on(user.id)
    send(chat_id, "🔔 Urgent alerts are <b>on</b>." if on else "🔕 Urgent alerts are <b>off</b>.",
         buttons=[[("🔕 Turn off", "alerts:off") if on else ("🔔 Turn on", "alerts:on")]])


def allowed(user, permission):
    if not user.can(permission):
        raise HTTPException(403, "Your role cannot do this")


SCREENS = {NEW: ("take_orders_telegram", new_order),
           SALES: ("take_orders", show_sales), ORDERS: ("view_orders", show_orders), ASK: ("request_refund", choose_refund),
           REFUNDS: ("decide_refund", show_refunds), ALERTS: ("decide_refund", show_alerts)}


# ---------------------------------------------------------------- incoming messages and button taps
def welcome(chat_id, user, first=False):
    who = f"{esc(user.full_name)} · {esc(user.branch_name or 'all branches')}"
    text = f"{'✅ Connected' if first else '☕ BrewPulse'}\n<b>{who}</b>\n\nPress a button below, or send an order number."
    if user.can("decide_refund"):
        text += "\nI'll message you about refund requests and urgent alerts."
    send(chat_id, text + "\nSend /stop to disconnect.", keyboard=menu(user))


def on_message(message):
    chat_id, text = message["chat"]["id"], (message.get("text") or "").strip()
    if message["chat"].get("type") != "private":
        return      # in a group, everyone would see the sales and share one login
    word, _, rest = text.partition(" ")
    word = word.split("@")[0].lower()
    code = rest.strip().upper() if word == "/start" else text.upper()
    user = links.user_of(chat_id)
    if CODE.match(code):
        connected = links.connect(code, chat_id)
        if connected:
            waiting_reason.pop(chat_id, None)
            welcome(chat_id, connected, first=True)
            return
        if word == "/start" or user is None:    # otherwise it was just a ten-letter word
            send(chat_id, "That code is wrong or too old. Get a new one on the website; a code works once, "
                          f"for {links.CODE_MINUTES} minutes.")
            return
    if user is None:
        send(chat_id, NOT_CONNECTED)
        return
    if word == "/stop":
        links.disconnect(user.id)
        waiting_reason.pop(chat_id, None)
        carts.pop(chat_id, None)
        call("sendMessage", chat_id=chat_id, text="Disconnected. You can connect again from the website.",
             reply_markup={"remove_keyboard": True})
        return
    screen = SCREENS.get(COMMANDS.get(word, text))
    if screen:
        waiting_reason.pop(chat_id, None)
        allowed(user, screen[0])
        screen[1](chat_id, user)
    elif ORDER_NUMBER.match(text.upper()):
        waiting_reason.pop(chat_id, None)
        show_one_order(chat_id, user, text.upper())
    elif text and not text.startswith("/") and chat_id in waiting_reason and take_reason(chat_id, user, text):
        pass
    else:
        welcome(chat_id, user)


def on_button(query_):
    message = query_.get("message") or {}
    chat = message.get("chat") or {}
    toast = ""
    try:
        user = links.user_of(chat["id"]) if chat.get("type") == "private" else None
        if user is None:
            raise HTTPException(401, "Connect your BrewPulse account first")
        action, _, value = (query_.get("data") or "").partition(":")
        if action == "ask" and value.isdigit():
            allowed(user, "request_refund")
            ask_reason(chat["id"], user, int(value))
        elif action == "new":
            allowed(user, "take_orders_telegram")
            toast = on_order_button(chat["id"], message["message_id"], user, value)
        elif action == "cancel":
            waiting_reason.pop(chat["id"], None)
            call("editMessageText", chat_id=chat["id"], message_id=message["message_id"], text="Cancelled.")
        elif action in ("yes", "no") and value.isdigit():
            allowed(user, "decide_refund")
            done = orders.decide_refund(user, int(value), action == "yes")
            toast = f"{done['order_number']} {done['status']}"
            sync_refunds()
        elif action == "alerts" and value in ("on", "off"):
            allowed(user, "decide_refund")
            links.set_alerts(user.id, value == "on")
            toast = f"Urgent alerts are {value}"
            send(chat["id"], f"{'🔔' if value == 'on' else '🔕'} Urgent alerts are <b>{value}</b>.")
    except HTTPException as exc:
        toast = str(exc.detail)
    finally:
        # Without an answer the button keeps spinning. Very old taps can no longer be answered.
        try:
            call("answerCallbackQuery", callback_query_id=query_["id"], text=toast[:190], show_alert=len(toast) > 40)
        except TelegramError as exc:
            log.info("Button not answered: %s", exc)


def handle(update):
    chat_id = None
    try:
        if "message" in update:
            chat_id = update["message"]["chat"]["id"]
            on_message(update["message"])
        elif "callback_query" in update:
            on_button(update["callback_query"])
    except HTTPException as exc:
        try:
            send(chat_id, f"⚠️ {esc(str(exc.detail))}")
        except TelegramError as failed:
            log.warning("Reply not sent: %s", failed)
    except TelegramError as exc:
        log.warning("Reply not sent: %s", exc)
    except Exception:  # noqa: BLE001 - one bad message must not stop the bot
        log.exception("Update %s failed", update.get("update_id"))
        if chat_id is not None:
            try:
                send(chat_id, "⚠️ Something went wrong. Please try again.")
            except TelegramError as failed:
                log.warning("Reply not sent: %s", failed)


# ---------------------------------------------------------------- refunds: tell managers, then tell the seller
def fetch(sql):
    with db().cursor() as cur:
        cur.execute(sql)
        cols = [c.name for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


def remember(request_id, user_id, chat_id, message_id, closed=False):
    with db().cursor() as cur:
        cur.execute("""INSERT INTO telegram_refund_messages (request_id, user_id, chat_id, message_id, closed)
                       VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                    (request_id, user_id, chat_id, message_id, closed))


REQUEST = """r.request_id, r.order_number, b.branch_code, r.total_amount, r.reason, r.status,
             a.full_name AS requested_by, d.full_name AS decided_by
      FROM refund_requests r
      JOIN branches b ON b.branch_id = r.branch_id
      JOIN app_users a ON a.user_id = r.requested_by
      LEFT JOIN app_users d ON d.user_id = r.decided_by"""
NOT_SENT = """NOT EXISTS (SELECT 1 FROM telegram_refund_messages m WHERE m.request_id = r.request_id
                          AND m.user_id = l.user_id AND m.chat_id = l.chat_id)"""
NEW_REQUESTS = f"""
    SELECT l.user_id, l.chat_id, {REQUEST}
      JOIN app_users u ON u.is_active AND (u.role = 'super_admin'
                                           OR (u.role = 'branch_manager' AND u.branch_id = r.branch_id))
      JOIN telegram_links l ON l.user_id = u.user_id
    WHERE r.status = 'pending' AND {NOT_SENT} ORDER BY r.request_id LIMIT 50"""
DECIDED_MESSAGES = f"""
    SELECT m.chat_id, m.message_id, {REQUEST}
      JOIN telegram_refund_messages m ON m.request_id = r.request_id
    WHERE NOT m.closed AND r.status <> 'pending' LIMIT 50"""
ANSWERS = f"""
    SELECT l.user_id, l.chat_id, {REQUEST}
      JOIN telegram_links l ON l.user_id = r.requested_by
    WHERE a.is_active AND r.status <> 'pending' AND r.decided_at > greatest(l.linked_at, now() - interval '1 day')
      AND {NOT_SENT} ORDER BY r.request_id LIMIT 50"""


def deliver(r, action):
    """Run one send. True when it is settled, so a message Telegram refuses is not retried forever."""
    try:
        action()
        return True
    except TelegramError as exc:
        if exc.code == 403:
            links.drop_chat(r["chat_id"])
            return True
        log.warning("Refund %s: %s", r["request_id"], exc)
        if exc.code == 400 and "message_id" not in r:   # note it as handled, under an id Telegram never uses
            remember(r["request_id"], r["user_id"], r["chat_id"], -r["request_id"], closed=True)
        return exc.code == 400


def sync_refunds():
    """Bring every chat in line with the refund_requests table, wherever the decision was made."""
    with refund_lock:
        for r in fetch(NEW_REQUESTS):
            deliver(r, lambda r=r: send_refund(r["chat_id"], r["user_id"], r))
        for r in fetch(DECIDED_MESSAGES):
            mark = "✅ Approved" if r["status"] == "approved" else "❌ Rejected"
            text = f"{refund_text(r)}\n\n<b>{mark}</b> by {esc(r['decided_by'] or '')}"
            if deliver(r, lambda r=r, text=text: call("editMessageText", chat_id=r["chat_id"], message_id=r["message_id"],
                                                      text=text, parse_mode="HTML", reply_markup=inline([]))):
                with db().cursor() as cur:
                    cur.execute("UPDATE telegram_refund_messages SET closed = TRUE WHERE chat_id = %s AND message_id = %s",
                                (r["chat_id"], r["message_id"]))
        for r in fetch(ANSWERS):
            mark = "✅ Approved" if r["status"] == "approved" else "❌ Rejected"
            text = (f"{mark}: refund for <code>{esc(r['order_number'])}</code> (${r['total_amount']:,.2f}), "
                    f"decided by {esc(r['decided_by'] or '')}.")
            deliver(r, lambda r=r, text=text: remember(r["request_id"], r["user_id"], r["chat_id"],
                                                       send(r["chat_id"], text), closed=True))


def sync_loop():
    while not stopping.wait(SYNC_SECONDS):
        try:
            sync_refunds()
        except Exception as exc:  # noqa: BLE001 - PostgreSQL may be restarting; the next round tries again
            log.warning("Refund sync postponed: %s", str(exc)[:200])


def heartbeat(username):
    """Lets the website show the bot's name, and that it is running."""
    try:
        with db().cursor() as cur:
            cur.execute("""INSERT INTO telegram_bot (only_row, username, seen_at) VALUES (TRUE, %s, now())
                           ON CONFLICT (only_row) DO UPDATE SET username = excluded.username, seen_at = now()""", (username,))
    except Exception as exc:  # noqa: BLE001
        log.warning("Heartbeat not saved: %s", str(exc)[:200])


def pause(exc):
    if exc.code == 409:
        log.error("Another copy of the bot is using this token. Every running copy needs its own token.")
    elif exc.code in (401, 404):
        log.error("Telegram does not accept TELEGRAM_BOT_TOKEN. Check it in .env")
    else:
        log.warning("%s", exc)
    stopping.wait(max(exc.retry_after, 60 if exc.code in (401, 404) else 5))


def main():
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopping.set())
    if not TOKEN:
        log.info("TELEGRAM_BOT_TOKEN is empty: the bot is off")
        stopping.wait()
        return
    me = None
    while me is None and not stopping.is_set():
        try:
            me = call("getMe")
            call("setMyCommands", commands=[{"command": c[1:], "description": t.split(" ", 1)[1]} for c, t in COMMANDS.items()]
                 + [{"command": "stop", "description": "Disconnect"}])
        except TelegramError as exc:
            me = None
            pause(exc)
    if stopping.is_set():
        return
    log.info("Running as @%s", me["username"])
    threading.Thread(target=sync_loop, daemon=True).start()
    offset = 0
    while not stopping.is_set():
        heartbeat(me["username"])
        try:
            updates = call("getUpdates", http_timeout=35, timeout=25, offset=offset,
                           allowed_updates=["message", "callback_query"])
        except TelegramError as exc:
            pause(exc)
            continue
        for update in updates:
            offset = update["update_id"] + 1
            handle(update)


if __name__ == "__main__":
    main()
