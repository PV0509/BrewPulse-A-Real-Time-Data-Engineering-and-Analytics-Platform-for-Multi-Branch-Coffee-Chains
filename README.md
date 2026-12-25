# BrewPulse 

**A real-time data engineering and analytics platform for a multi-branch coffee chain.**
Data Engineering final project, group **DS-G2**.

BrewPulse lets a coffee chain with six branches (Phnom Penh ×3, Siem Reap, Battambang, Kampot) see what is selling *right now*,
track ingredient stock, compare branches and catch suspicious transactions as they happen. It also cleans and loads
18 months of messy historical exports so live and historical data can be analysed together.

```
 POS simulator ──► PostgreSQL ──(WAL)──► Debezium ──► Kafka
   + orders          (OLTP)               (CDC)         │
   from the app                                         │  each consumer has its own group and offsets
                                                        ├──► Warehouse loader ──► ClickHouse ──► Metabase (5 dashboards)
                                                        │                             ▲    └───► Live Ops Board (React), 21:00 reports
                                                        ├──► Anomaly detector ──► alerts topic (back in Kafka)
                                                        │                             ├──► Warehouse loader ──► ClickHouse
                                                        │                             └──► Alert notifier ──► Telegram
                                                        └──► (add another consumer without touching these)

 historical CSV exports ──► batch pipeline (clean · dedupe · SCD2 · reconcile) ──► ClickHouse
```

## Quick start

Needs Docker Desktop (≈6 GB RAM free). From the project folder:

```powershell
.\scripts\brewpulse.ps1 up
```

| What | URL |
|---|---|
| **Live Ops Board** (React) | http://localhost:8050 |
| Metabase dashboards | http://localhost:3030 (login: `MB_ADMIN_EMAIL` / `MB_ADMIN_PASSWORD` in `.env`) |
| Kafka UI | http://localhost:18080 |
| ClickHouse HTTP | http://localhost:18123 |
| PostgreSQL | `localhost:15432` |

Without the script, run `copy .env.example .env` and then `docker compose up -d --build`.

### Demo commands

```powershell
.\scripts\brewpulse.ps1 status                     # containers, Debezium state, warehouse row counts
.\scripts\brewpulse.ps1 scenario refund_burst      # inject an anomaly; watch it appear on the board
#   scenarios: large_order, heavy_discount, price_override, refund_burst, impossible_travel
.\scripts\brewpulse.ps1 batch                      # run the batch pipeline now (it also runs every 10 min)
.\scripts\brewpulse.ps1 logs stream                # follow a service
.\scripts\brewpulse.ps1 down                       # stop, keep data   (reset = stop + delete volumes)
```

## Components

| Folder | Role |
|---|---|
| `postgres/init` | OLTP schema (branches, products, orders, order items, inventory), seed data, least-privilege roles, publication for CDC |
| `simulator/` | POS simulator: realistic orders across 6 branches with hourly and weekday rhythm; decrements stock; injects anomaly scenarios at `SIM_ANOMALY_RATE` |
| `cdc/` | Debezium PostgreSQL source connector config + registration |
| `stream/` | Three independent Kafka consumers. `warehouse.py` decodes Debezium envelopes, upserts the speed layer (`rt_*` ReplacingMergeTree tables) and records CDC latency. `detector.py` runs the **anomaly engine** and publishes alerts to Kafka. `notifier.py` sends HIGH alerts to Telegram. `kafka.py` is what they share |
| `batch/` | Generates and then **cleans** historical exports (mixed date formats, currency strings, duplicates, typos in branch/product names, negative quantities). Quarantines bad rows to `dq_issues`, keeps product prices as **SCD Type 2**, loads facts idempotently via a file manifest, **reconciles** Postgres vs ClickHouse per branch-day |
| `warehouse/` | ClickHouse star schema (`fact_sales_line`, `fact_inventory_daily`, `dim_*`) and the semantic layer views (`v_sales` merges batch history and live stream, `v_forecast_7d`, `v_inventory_status`, `v_product_pairs`…) |
| `metabase/` | Auto-provisions the ClickHouse connection and 5 dashboards: Executive overview · Branch comparison · Inventory & waste · Anomalies & risk · Data pipeline & quality |
| `liveboard/` | FastAPI backend (`/api/snapshot`, `/api/stream` via Server-Sent Events, `/api/trends`) + **React** frontend in `liveboard/web` |

## Independent consumers

The anomaly check does not sit between Kafka and ClickHouse. Each consumer has its own consumer group, so Kafka gives each one every message and remembers separately how far it has read. To see it, stop one and watch the **Data pipeline health** panel:

```powershell
docker compose stop anomaly      # sales keep reaching ClickHouse; only the detector's "to read" count grows
docker compose start anomaly     # it catches up from its own offset and raises the alerts it missed
```

It works the other way too: with `docker compose stop stream`, anomalies are still detected while the warehouse waits. Delivery is at-least-once, and alert ids are deterministic, so a replay never stores an alert twice.

## Anomaly rules (anomaly detector)

| Rule | Severity | Detects |
|---|---|---|
| `LARGE_ORDER` | high/medium | Order far above the branch's normal size (rolling z-score) |
| `HEAVY_DISCOUNT` | medium/high | Discount share above threshold |
| `PRICE_OVERRIDE` | medium | Item sold well below its menu price |
| `REFUND_BURST` | high | One employee issuing several refunds/voids in a short window |
| `IMPOSSIBLE_TRAVEL` | high | Same loyalty card at two branches too far apart for the time between them (haversine distance) |
| `STOCK_OUT` / `LOW_STOCK` | high / medium | Ingredient hits zero or drops below its reorder point |

Alerts go to the `brewpulse.alerts` topic, and the warehouse loader stores them in `brewpulse_dw.alerts`. HIGH alerts also go to Telegram, see below.

## Live Ops Board (React)

The analyst works in Metabase. The shift manager uses the Live Ops Board, which refreshes every 2 seconds:

- **Live floor**: animated KPIs with sparklines, orders per minute, top sellers, branch leaderboard, anomaly feed,
  stock-out countdown, and an animated pipeline map (PostgreSQL → Debezium → Kafka → each consumer, with its status and lag) showing
  latency, reconciliation and batch runs.
- **Trends & forecast**: 30-day revenue per branch with a dashed 7-day forecast, click-to-focus branch totals, and a
  weekday × hour heatmap of busy times.

The Docker image builds the frontend itself (multi-stage `Dockerfile`), so you don't need Node to run the project. To work on the UI:

```powershell
.\scripts\brewpulse.ps1 web      # Vite dev server on http://localhost:5173, API proxied to :8050
# http://localhost:5173/?demo    shows the UI on simulated data, no Docker needed
```

If the API can't be reached, the board switches to its demo feed by itself and shows a banner saying so.

## Logins and roles

The Live Ops Board needs a login. All demo accounts use the password in `DEMO_USER_PASSWORD` (`.env`). Run `.\scripts\brewpulse.ps1 users` to list them.

| Role | Account | Can do |
|---|---|---|
| Super admin | `super.admin` | Everything in every branch: live board, read-only query console, delete orders, all reports, take orders in any branch (cash or QR), and the **Branches** tab to add a branch and add or replace its manager |
| Branch manager (one per branch) | `manager.<branch>` e.g. `manager.rvf` | Own branch only, full history: take orders, live board, read-only query console, view and delete orders (a reason is required), approve or reject refund requests, add and switch off sellers, branch report |
| Seller | `seller.<branch>` | Take orders, see their own sales today and the branch's best-selling drinks this month (cups, not money), and look up the branch's orders of the last 7 days. Can ask for a refund, but cannot delete or change an order. No live board, trends, query console or reports |

Branch codes: `bkk1 rvf ttp srp btb kpt`.

The rules are enforced in three places, not just the UI: the API checks `common/roles.py`, Postgres only lets the app delete through `delete_order()` (which re-checks role and branch and keeps a full copy in `order_deletions`) and write through `place_order()`, `request_refund()`, `decide_refund()`, `create_branch()`, `create_branch_manager()`, `create_seller()` and `set_seller_active()`, and the query console connects to ClickHouse as a read-only user whose row policies hide other branches.

## Taking an order

Sellers, branch managers and the super admin (who picks the branch) get a **New order** tab: tap the drinks, choose **Cash** or **QR**, and place the order. A loyalty card number is optional; without one the customer counts as a walk-in. Prices come from the database, not the browser. The menu has 26 items; the ones added after the first release are in `access/menu.py` with their recipes and opening stock, and `app-init` adds any that are missing. The order takes the same route as a simulated one (stock, Debezium, Kafka, ClickHouse), so it reaches the live board within seconds.

**How customers paid** on the live floor splits today's orders into cash, QR (ABA and Wing) and card or delivery app, with loyalty members and walk-ins for each. The Orders tab has a payment filter.

## Adding a branch

Sign in as `super.admin`, open **Branches** and press **Add branch**, then add its manager. The branch gets opening stock and its own read-only query user, and it appears on the live board through CDC. The simulator starts selling there once the branch has a manager. A branch has one manager.

## Refunds

A seller cannot change an order. In **Orders** they press **Refund** next to it and give a reason. The branch manager sees a red count on the Orders tab, then approves or rejects. Only an approval marks the order refunded, and that change goes through Debezium and Kafka like any other, so the refund alerts see it. Stock is not returned, because the drink was made.

## My sales today

Sellers and managers never type in a daily total: every order placed in **New order** is counted at once. The bar at the top of that page keeps their sales today up to date, and one click on **Today's total** shows it split into cash and QR with every item sold, so they can check the cash drawer before closing. The same box can show any earlier day. **Best-selling drinks** shows the branch's top five this month, how many of each were sold today, and a **+** that adds one to the order. Refunded orders are left out.

## Telegram bot

A quick view on the phone, with the same rules as the website (`telegram_bot/`).

| Role | In Telegram |
|---|---|
| Seller | **New order** (tap the items, check, then Cash or QR), their own sales today, the branch's latest orders, request a refund |
| Branch manager | the branch's sales today and latest orders, HIGH alerts in plain words, refund requests with **Approve** and **Reject** buttons |
| Super admin | the same for every branch |

1. Create a bot with @BotFather and put its token in `.env` as `TELEGRAM_BOT_TOKEN`, then run `.\scripts\brewpulse.ps1 up`.
2. Each person signs in on the website, clicks their name at the top right, picks **Telegram** and sends the one-time code to the bot. Nobody types a password in Telegram.

A Telegram chat is connected to one account at a time. Switching an account off or changing its password disconnects it. The bot asks Telegram for messages, so it needs internet but no public address. Two running copies cannot share a token.

### Photo menu in Telegram (Mini App)

Telegram only opens pages that have a public https address, so the photo menu needs one more command:

```powershell
.\scripts\brewpulse.ps1 phone        # start a temporary public link (Cloudflare quick tunnel)
.\scripts\brewpulse.ps1 phone-off    # close it
```

**New order** then shows **Open the menu**: the website's photo menu, on the phone. Without the link, sellers order with buttons in the chat. The address changes at every start, so press **New order** again after a restart.

Only `telegram_bot/miniapp.py` is reachable from outside, not the website or the databases. Every request must carry Telegram's signature and come from a chat connected to an active seller.

## Staff accounts

Branch managers add sellers to their own branch and switch accounts off in **Staff**. The super admin can do it for any branch and can replace a manager in **Branches**. Accounts are switched off, never deleted, so old orders and logs keep their names. Everyone changes their own password: click your name at the top right, then **Change password**. That signs out their other devices.

## Daily reports (21:00)

The `reports` service builds an end-of-day report with charts every day at 21:00: one for the whole chain and one per branch. Managers read them in the **Reports** tab. To build one now, run `.\scripts\brewpulse.ps1 report`. To rebuild a past day, run `.\scripts\brewpulse.ps1 report 2026-12-19`. The files go to `reports_out/`.

## Design notes

- **Lambda-style hybrid.** The speed layer (`rt_*`, from CDC) and the batch layer (`fact_*`, from cleaned exports) meet in the `v_sales` view, so every dashboard sees one sales table.
- **Idempotency.** ReplacingMergeTree with version columns handles CDC replays. The batch run skips files whose checksum is already in `etl_file_manifest`.
- **Observability.** `cdc_events` and `mv_cdc_throughput_minute` measure commit-to-warehouse latency. `etl_audit` logs every batch step. `recon_daily` proves the two systems agree.
- **Security.** Debezium and the ETL use their own least-privilege Postgres roles, and every port binds to `127.0.0.1` only. The credentials in `.env.example` are for local demos only.
