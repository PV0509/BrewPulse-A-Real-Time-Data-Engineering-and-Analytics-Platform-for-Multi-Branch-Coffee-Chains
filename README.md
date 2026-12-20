# BrewPulse ☕

**A real-time data engineering and analytics platform for a multi-branch coffee chain.**
Data Engineering final project, group **DS-G2**.

BrewPulse lets a coffee chain with six branches (Phnom Penh ×3, Siem Reap, Battambang, Kampot) see what is selling *right now*,
track ingredient stock, compare branches and catch suspicious transactions as they happen. It also cleans and loads
18 months of messy historical exports so live and historical data can be analysed together.

```
 POS simulator ──► PostgreSQL ──(WAL)──► Debezium ──► Kafka ──► stream processor ──┐
   (6 branches)     (OLTP)                (CDC)                (anomaly engine)     │
                                                                                    ├──► ClickHouse ──► Metabase (5 dashboards)
 historical CSV exports ──► batch pipeline (clean · dedupe · SCD2 · reconcile) ─────┘        └──────► Live Ops Board (React)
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
| `stream/` | Kafka consumer: decodes Debezium envelopes, upserts the speed layer (`rt_*` ReplacingMergeTree tables), runs the **anomaly engine**, records CDC latency |
| `batch/` | Generates and then **cleans** historical exports (mixed date formats, currency strings, duplicates, typos in branch/product names, negative quantities). Quarantines bad rows to `dq_issues`, keeps product prices as **SCD Type 2**, loads facts idempotently via a file manifest, **reconciles** Postgres vs ClickHouse per branch-day |
| `warehouse/` | ClickHouse star schema (`fact_sales_line`, `fact_inventory_daily`, `dim_*`) and the semantic layer views (`v_sales` merges batch history and live stream, `v_forecast_7d`, `v_inventory_status`, `v_product_pairs`…) |
| `metabase/` | Auto-provisions the ClickHouse connection and 5 dashboards: Executive overview · Branch comparison · Inventory & waste · Anomalies & risk · Data pipeline & quality |
| `liveboard/` | FastAPI backend (`/api/snapshot`, `/api/stream` via Server-Sent Events, `/api/trends`) + **React** frontend in `liveboard/web` |

## Anomaly rules (stream processor)

| Rule | Severity | Detects |
|---|---|---|
| `LARGE_ORDER` | high/medium | Order far above the branch's normal size (rolling z-score) |
| `HEAVY_DISCOUNT` | medium/high | Discount share above threshold |
| `PRICE_OVERRIDE` | medium | Item sold well below its menu price |
| `REFUND_BURST` | high | One employee issuing several refunds/voids in a short window |
| `IMPOSSIBLE_TRAVEL` | high | Same loyalty card at two branches too far apart for the time between them (haversine distance) |
| `STOCK_OUT` / `LOW_STOCK` | high / medium | Ingredient hits zero or drops below its reorder point |

Alerts are written to `brewpulse_dw.alerts`. Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env` to send HIGH alerts to Telegram as well.

## Live Ops Board (React)

The analyst works in Metabase. The shift manager uses the Live Ops Board, which refreshes every 2 seconds:

- **Live floor**: animated KPIs with sparklines, orders per minute, top sellers, branch leaderboard, anomaly feed,
  stock-out countdown, and an animated pipeline map (PostgreSQL → Debezium → Kafka → Stream → ClickHouse) showing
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
| Head manager (main branch) | `head.manager` | Every branch: live board, read-only query console, delete orders, all reports |
| Branch manager (one per branch) | `manager.<branch>` e.g. `manager.rvf` | Own branch only: live board, read-only query console, delete orders (a reason is required), branch report |
| Seller | `seller.<branch>` | Own branch's live board only. No query console, no Orders tab, no reports |

Branch codes: `bkk1 rvf ttp srp btb kpt`.

The rules are enforced in three places, not just the UI: the API checks `common/roles.py`, Postgres only lets the app delete through `delete_order()` (which re-checks role and branch and keeps a full copy in `order_deletions`), and the query console connects to ClickHouse as a read-only user whose row policies hide other branches.

## Daily reports (21:00)

The `reports` service builds an end-of-day report with charts every day at 21:00: one for the whole chain and one per branch. Managers read them in the **Reports** tab. To build one now, run `.\scripts\brewpulse.ps1 report`. To rebuild a past day, run `.\scripts\brewpulse.ps1 report 2026-12-19`. The files go to `reports_out/`.

## Design notes

- **Lambda-style hybrid.** The speed layer (`rt_*`, from CDC) and the batch layer (`fact_*`, from cleaned exports) meet in the `v_sales` view, so every dashboard sees one sales table.
- **Idempotency.** ReplacingMergeTree with version columns handles CDC replays. The batch run skips files whose checksum is already in `etl_file_manifest`.
- **Observability.** `cdc_events` and `mv_cdc_throughput_minute` measure commit-to-warehouse latency. `etl_audit` logs every batch step. `recon_daily` proves the two systems agree.
- **Security.** Debezium and the ETL use their own least-privilege Postgres roles, and every port binds to `127.0.0.1` only. The credentials in `.env.example` are for local demos only.
