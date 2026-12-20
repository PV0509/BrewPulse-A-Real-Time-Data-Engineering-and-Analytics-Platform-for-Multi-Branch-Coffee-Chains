"""Turn one report's data (see reports.daily.collect) into a clean, self-contained HTML page."""

from datetime import date
from html import escape

from reports import charts

BRANCH_COLORS = {"BKK1": "#d9772f", "RVF": "#3f9f95", "TTP": "#d0525e", "SRP": "#4f8fd0", "BTB": "#9a72cf",
                 "KPT": "#7fa63a"}
RULE_NAMES = {
    "LARGE_ORDER": "Large order", "HEAVY_DISCOUNT": "Heavy discount", "PRICE_OVERRIDE": "Price override",
    "REFUND_BURST": "Refund burst", "IMPOSSIBLE_TRAVEL": "Impossible travel", "STOCK_OUT": "Stock out",
    "LOW_STOCK": "Low stock",
}


def money(v, digits=2):
    return f"${v:,.{digits}f}"


def pct_change(now, before):
    if not before:
        return None
    return (now - before) / before * 100


def delta_chip(now, before, label, invert=False):
    change = pct_change(now, before)
    if change is None:
        return f'<span class="chip flat">no data{" for " + escape(label) if label else ""}</span>'
    good = change >= 0 if not invert else change <= 0
    arrow = "▲" if change >= 0 else "▼"
    cls = "up" if good else "down"
    if abs(change) < 0.5:
        cls, arrow = "flat", "●"
    return f'<span class="chip {cls}">{arrow} {abs(change):.1f}%{" vs " + escape(label) if label else ""}</span>'


def kpi(title, value, now, prev, label, invert=False, note=""):
    return (f'<div class="kpi"><div class="kpi-t">{escape(title)}</div><div class="kpi-v">{value}</div>'
            f'{delta_chip(now, prev, label, invert)}'
            f'{f"<div class=kpi-n>{note}</div>" if note else ""}</div>')


def highlights(d):
    """A few plain-language sentences a manager can read in ten seconds."""
    k, prev, week = d["kpis"]["today"], d["kpis"]["yesterday"], d["kpis"]["last_week"]
    weekday = date.fromisoformat(d["date"]).strftime("%A")
    out = []
    change = pct_change(k["revenue"], week["revenue"])
    if change is not None:
        word = "up" if change >= 0 else "down"
        out.append(f"Revenue was <b>{money(k['revenue'])}</b>, {word} <b>{abs(change):.1f}%</b> on last {weekday}.")
    else:
        out.append(f"Revenue was <b>{money(k['revenue'])}</b> from <b>{k['orders']:,}</b> orders.")
    if d["hourly"]:
        peak = max(d["hourly"], key=lambda p: p["today"])
        if peak["today"] > 0:
            out.append(f"The busiest hour was <b>{peak['hour']:02d}:00–{peak['hour'] + 1:02d}:00</b> "
                       f"({money(peak['today'], 0)}).")
    if d.get("branches"):
        best = d["branches"][0]
        out.append(f"<b>{escape(best['name'])}</b> led the chain with {money(best['revenue'], 0)} "
                   f"({best['share']:.0f}% of sales).")
    if d["products"]:
        p = d["products"][0]
        out.append(f"Best seller: <b>{escape(p['name'])}</b> ({p['qty']:,} sold).")
    high = sum(r["high"] for r in d["alerts"]["by_rule"])
    if high:
        out.append(f"<b class='bad'>{high} high-severity alert{'s' if high != 1 else ''}</b> need a look (see Risk).")
    out_of_stock = sum(1 for s in d["stock"] if s["status"] == "OUT")
    if out_of_stock:
        out.append(f"<b class='bad'>{out_of_stock} ingredient{'s are' if out_of_stock != 1 else ' is'} out of stock</b>.")
    if d["deletions"]:
        out.append(f"{len(d['deletions'])} order{'s were' if len(d['deletions']) != 1 else ' was'} deleted by a manager.")
    if prev["refunds"] + prev["voids"] and (k["refunds"] + k["voids"]) > 2 * (prev["refunds"] + prev["voids"]):
        out.append("Refunds and voids more than doubled since yesterday.")
    return "".join(f"<li>{s}</li>" for s in out)


def table(headers, rows, align=None):
    align = align or ["l"] * len(headers)
    head = "".join(f'<th class="{a}">{escape(h)}</th>' for h, a in zip(headers, align))
    body = "".join("<tr>" + "".join(f'<td class="{a}">{c}</td>' for c, a in zip(r, align)) + "</tr>" for r in rows)
    return f'<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def render(d):
    k, prev, week = d["kpis"]["today"], d["kpis"]["yesterday"], d["kpis"]["last_week"]
    day = date.fromisoformat(d["date"])
    weekday = day.strftime("%a")
    is_chain = d["scope"] == "CHAIN"
    margin = k["gross_profit"] / k["revenue"] * 100 if k["revenue"] else 0

    def sec(i):  # section numbers shift by one when the chain report adds "Branches" first
        return f"{i + (1 if is_chain else 0):02d}"


    kpis = "".join([
        kpi("Revenue", money(k["revenue"]), k["revenue"], week["revenue"], f"last {weekday}"),
        kpi("Orders", f"{k['orders']:,}", k["orders"], week["orders"], f"last {weekday}"),
        kpi("Average ticket", money(k["avg_ticket"]), k["avg_ticket"], week["avg_ticket"], f"last {weekday}"),
        kpi("Gross profit", money(k["gross_profit"]), k["gross_profit"], week["gross_profit"], f"last {weekday}",
            note=f"{margin:.0f}% margin"),
        kpi("Items sold", f"{k['items']:,}", k["items"], prev["items"], "yesterday"),
        kpi("Refunds + voids", f"{k['refunds'] + k['voids']:,}", k["refunds"] + k["voids"],
            prev["refunds"] + prev["voids"], "yesterday", invert=True,
            note=f"{k['refunds']} refunds · {k['voids']} voids"),
    ])

    hourly = charts.line_chart(d["hourly"])
    products = charts.hbar(d["products"], "name", "revenue", width=440, color="#d9772f",
                           fmt=lambda v: money(v, 0), sub_key="qty_label")
    pay_svg, pay_legend = charts.donut([(p["name"], p["revenue"]) for p in d["payments"]], label="by payment")
    cat_svg, cat_legend = charts.donut([(c["name"], c["revenue"]) for c in d["categories"]], label="by category")

    branch_section = ""
    if is_chain and d["branches"]:
        rows = [{**b, "label": b["code"], "sub": f"{b['orders']:,} orders"} for b in d["branches"]]
        bars = charts.hbar(rows, "label", "revenue", width=440, fmt=lambda v: money(v, 0), sub_key="sub",
                           colors=BRANCH_COLORS)
        tbl = table(["Branch", "Revenue", "vs last week", "Orders", "Avg ticket"], [
            [f'<span class="dot" style="background:{BRANCH_COLORS.get(b["code"], "#999")}"></span>'
             f'<b>{escape(b["code"])}</b><div class="muted sub">{escape(b["name"])}</div>',
             money(b["revenue"], 0), delta_chip(b["revenue"], b["last_week"], None),
             f"{b['orders']:,}", money(b["avg_ticket"])] for b in d["branches"]], ["l", "r", "r", "r", "r"])
        branch_section = f"""
        <section><h2><span>01</span>Branches</h2>
          <div class="two"><div class="panel">{bars}</div><div class="panel">{tbl}</div></div>
        </section>"""

    alerts = d["alerts"]
    risk_rows = [[f'<span class="sev {a["severity"]}">{escape(a["severity"])}</span>', escape(a["time"]),
                  escape(a["branch"]), escape(RULE_NAMES.get(a["rule"], a["rule"])), escape(a["message"])]
                 for a in alerts["latest"]]
    by_rule = "".join(
        f'<div class="rule"><b>{r["high"] + r["medium"] + r["low"]}</b><span>{escape(RULE_NAMES.get(r["rule"], r["rule"]))}</span>'
        f'{"<em class=bad>" + str(r["high"]) + " high</em>" if r["high"] else ""}</div>' for r in alerts["by_rule"])
    risk = (f'<div class="rules">{by_rule}</div>' if by_rule else "") + (
        table(["Severity", "Time", "Branch", "Rule", "What happened"], risk_rows, ["l", "l", "l", "l", "l"])
        if risk_rows else '<p class="calm">No alerts today. 🎉</p>')

    stock_rows = [[f'<span class="sev {"high" if s["status"] == "OUT" else "medium"}">{s["status"]}</span>',
                   escape(s["branch"]), escape(s["ingredient"]),
                   f'{s["on_hand"]:,.0f} {escape(s["unit"])}', f'{s["reorder_point"]:,.0f} {escape(s["unit"])}',
                   f'{s["order_qty"]:,.0f} {escape(s["unit"])}'] for s in d["stock"]]
    stock = (table(["Status", "Branch", "Ingredient", "On hand", "Reorder at", "Order"], stock_rows,
                   ["l", "l", "l", "r", "r", "r"]) if stock_rows
             else '<p class="calm">Every ingredient is above its reorder point.</p>')

    staff_rows = [[f"<b>{escape(s['name'])}</b> <span class='muted'>{escape(s['role'])}</span>", escape(s["branch"]),
                   f"{s['orders']:,}", money(s["revenue"], 0),
                   f'<span class="{"bad" if s["refunds"] + s["voids"] >= 4 else ""}">{s["refunds"]} / {s["voids"]}</span>']
                  for s in d["staff"]]
    staff = table(["Staff", "Branch", "Orders", "Revenue", "Refunds / voids"], staff_rows,
                  ["l", "l", "r", "r", "r"]) if staff_rows else '<p class="calm">No staff activity.</p>'

    deletions = ""
    if d["deletions"]:
        del_rows = [[escape(x["time"]), f"<code>{escape(x['order_number'])}</code>", escape(x["branch"]),
                     money(x["total"]), escape(x["reason"]), escape(x["by"])] for x in d["deletions"]]
        deletions = ('<h3>Orders deleted by managers</h3>' +
                     table(["Time", "Order", "Branch", "Total", "Reason", "Deleted by"], del_rows,
                           ["l", "l", "l", "r", "l", "l"]))

    quality = ""
    if is_chain and d.get("quality"):
        q = d["quality"]
        quality = f"""
        <section class="quiet"><h2><span>{sec(6)}</span>Data quality</h2>
          <div class="facts">
            <div><b class="{'ok' if not q['recon_drift'] else 'bad'}">{q['recon_match']} / {q['recon_match'] + q['recon_drift']}</b>
                 <span>branch-days where PostgreSQL and the warehouse agree</span></div>
            <div><b>{q['dq_issues']:,}</b><span>messy rows fixed or quarantined by the batch pipeline today</span></div>
            <div><b>{q['events']:,}</b><span>change events streamed today (Debezium → Kafka → ClickHouse)</span></div>
          </div>
        </section>"""

    title = "BrewPulse chain" if is_chain else f"{d['scope_name']} ({d['scope']})"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} · Daily report · {day:%d %b %Y}</title>
<style>{CSS}</style></head>
<body><main>
  <header class="hero">
    <div class="brand"><div class="logo">☕</div><div><b>Brew<span>Pulse</span></b><small>Daily report</small></div></div>
    <div class="hero-main">
      <h1>{escape(title)}</h1>
      <p>{day:%A %d %B %Y} · business day closes 21:00 Phnom Penh time</p>
    </div>
    <div class="hero-meta">Generated {escape(d['generated_at'])}<br>{'All 6 branches' if is_chain else 'Branch report'}</div>
  </header>

  <section class="summary">
    <div class="kpis">{kpis}</div>
    <div class="highlights"><h3>Today in brief</h3><ul>{highlights(d)}</ul></div>
  </section>

  {branch_section}

  <section><h2><span>{sec(1)}</span>Sales through the day</h2>
    <div class="panel">
      <div class="legend-row"><span><i class="sw today"></i>Today</span><span><i class="sw typical"></i>Typical {day:%A} (average of the last 4)</span></div>
      {hourly}
    </div>
  </section>

  <section><h2><span>{sec(2)}</span>What sold</h2>
    <div class="two">
      <div class="panel"><h3>Top products by revenue</h3>{products}</div>
      <div class="panel mixes">
        <div class="mix">{cat_svg}{cat_legend}</div>
        <div class="mix">{pay_svg}{pay_legend}</div>
      </div>
    </div>
  </section>

  <section><h2><span>{sec(3)}</span>Risk &amp; anomalies</h2><div class="panel">{risk}{deletions}</div></section>

  <section class="two-sec">
    <div><h2><span>{sec(4)}</span>Stock to reorder</h2><div class="panel">{stock}</div></div>
    <div><h2><span>{sec(5)}</span>Team</h2><div class="panel">{staff}</div></div>
  </section>

  {quality}

  <footer>BrewPulse · generated automatically every day at 21:00 from the live warehouse (ClickHouse) and the POS database.
  Figures include completed orders only; refunds and voids are counted separately.</footer>
</main></body></html>"""


CSS = """
:root { --ink:#2b2118; --muted:#8a7b6f; --line:#eee5dc; --bg:#faf7f3; --card:#fff; --accent:#d9772f; --ok:#2f9a62; --bad:#c8453a; --warn:#b7871b; }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font:14px/1.5 Inter, "Segoe UI", system-ui, -apple-system, sans-serif; -webkit-font-smoothing:antialiased; }
main { max-width: 1000px; margin: 0 auto; padding: 28px 24px 40px; }
.muted { color: var(--muted); } .bad { color: var(--bad); } .ok { color: var(--ok); }
code { font: 12px "JetBrains Mono", ui-monospace, monospace; background:#f4ede6; padding:1px 6px; border-radius:5px; }

.hero { display:grid; grid-template-columns: auto 1fr auto; gap: 24px; align-items:center; padding: 22px 26px; border-radius: 20px;
  background: linear-gradient(120deg, #2b1d14, #4a2e1c 60%, #6b3f20); color:#fbefe3; box-shadow: 0 14px 40px rgba(60,35,15,.18); }
.brand { display:flex; gap:10px; align-items:center; }
.brand .logo { width:40px; height:40px; border-radius:12px; display:grid; place-items:center; font-size:20px; background: linear-gradient(135deg,#ffc477,#d9772f); }
.brand b { font-size:17px; letter-spacing:-.3px; display:block; } .brand b span { color:#ffbf72; } .brand small { color:#d7bfa9; font-size:11.5px; }
.hero h1 { margin:0; font-size:26px; letter-spacing:-.6px; } .hero p { margin:2px 0 0; color:#e3cdb8; }
.hero-meta { text-align:right; color:#d7bfa9; font-size:12px; }

.summary { display:grid; grid-template-columns: 1.55fr 1fr; gap:16px; margin-top:18px; }
.kpis { display:grid; grid-template-columns: repeat(3, 1fr); gap:12px; }
.kpi { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:14px 16px; }
.kpi-t { color:var(--muted); font-size:11.5px; font-weight:600; text-transform:uppercase; letter-spacing:.7px; }
.kpi-v { font-size:24px; font-weight:800; letter-spacing:-.6px; margin:2px 0 6px; font-variant-numeric: tabular-nums; }
.kpi-n { color:var(--muted); font-size:12px; margin-top:6px; }
.chip { display:inline-block; font-size:11.5px; font-weight:700; padding:2px 8px; border-radius:999px; white-space:nowrap; }
.chip.up { background:#e3f4ea; color:var(--ok); } .chip.down { background:#fbe6e3; color:var(--bad); } .chip.flat { background:#f1ece6; color:var(--muted); }
.highlights { background: #fff8ef; border:1px solid #f3dfc5; border-radius:14px; padding:14px 18px; }
.highlights h3 { margin:0 0 6px; font-size:13px; text-transform:uppercase; letter-spacing:.7px; color:var(--accent); }
.highlights ul { margin:0; padding-left:18px; } .highlights li { margin:6px 0; }

section { margin-top: 26px; break-inside: avoid; }
h2 { display:flex; align-items:center; gap:10px; font-size:17px; margin:0 0 10px; letter-spacing:-.2px; }
h2 span { font-size:11px; font-weight:800; color:#fff; background:var(--accent); border-radius:6px; padding:2px 6px; }
h3 { font-size:13px; margin: 0 0 10px; color: var(--ink); }
.panel { background:var(--card); border:1px solid var(--line); border-radius:16px; padding:16px 18px; }
.panel + h3, .panel h3 + table { margin-top: 0; }
.two { display:grid; grid-template-columns: 1fr 1fr; gap:16px; align-items:start; }
.two-sec { display:grid; grid-template-columns: 1fr 1fr; gap:16px; align-items:start; }
.two-sec .panel { min-height: 100%; }

svg.chart { width:100%; height:auto; display:block; }
svg .ax { fill: var(--muted); font-size: 11px; } svg .lb { fill: var(--ink); font-size: 12.5px; font-weight: 600; }
svg .val { fill: var(--ink); font-size: 12px; font-weight: 700; } svg .peak { fill: var(--accent); font-size: 12px; font-weight: 700; }
svg .donut-v { fill: var(--ink); font-size: 17px; font-weight: 800; }
.legend-row { display:flex; gap:18px; color:var(--muted); font-size:12px; margin-bottom:6px; }
.sw { display:inline-block; width:18px; height:0; vertical-align:middle; margin-right:6px; border-top:3px solid var(--accent); }
.sw.typical { border-top:2px dashed #b8aa9c; }
.mixes { display:grid; grid-template-columns: 1fr 1fr; gap:10px; }
.mix svg.donut { width: 150px; height:150px; display:block; margin: 0 auto 8px; }
ul.legend { list-style:none; margin:0; padding:0; font-size:12.5px; }
ul.legend li { display:flex; align-items:center; gap:7px; padding:3px 0; border-bottom:1px dashed var(--line); }
ul.legend li:last-child { border-bottom:0; } ul.legend i { width:9px; height:9px; border-radius:3px; flex:none; }
ul.legend b { margin-left:auto; font-variant-numeric: tabular-nums; }

table { width:100%; border-collapse:collapse; font-size:13px; }
th { text-align:left; color:var(--muted); font-weight:600; font-size:11.5px; text-transform:uppercase; letter-spacing:.5px; padding:6px 8px; border-bottom:1px solid var(--line); }
td { padding:8px; border-bottom:1px solid var(--line); vertical-align: top; }
tr:last-child td { border-bottom:0; }
.r { text-align:right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.sub { font-size: 11.5px; margin-left: 15px; } .l { text-align:left; }
.dot { display:inline-block; width:9px; height:9px; border-radius:50%; margin-right:6px; }
.sev { font-size:10.5px; font-weight:800; text-transform:uppercase; padding:2px 7px; border-radius:999px; letter-spacing:.4px; }
.sev.high { background:#fbe6e3; color:var(--bad); } .sev.medium { background:#fbf1d9; color:var(--warn); } .sev.low { background:#e6eef9; color:#3d6fa8; }
.rules { display:flex; flex-wrap:wrap; gap:10px; margin-bottom: 12px; }
.rule { display:flex; align-items:baseline; gap:6px; padding:8px 12px; background:#faf6f1; border:1px solid var(--line); border-radius:12px; }
.rule b { font-size:18px; } .rule span { color: var(--muted); font-size:12.5px; } .rule em { font-style:normal; font-size:11.5px; font-weight:700; }
.calm { color: var(--muted); margin: 4px 0; }
.panel h3:not(:first-child) { margin-top: 18px; }
.quiet .facts { display:grid; grid-template-columns: repeat(3, 1fr); gap:12px; }
.facts div { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:14px 16px; }
.facts b { display:block; font-size:22px; } .facts span { color: var(--muted); font-size:12.5px; }
footer { margin-top: 30px; color: var(--muted); font-size: 12px; text-align:center; }

@media (max-width: 820px) {
  .hero { grid-template-columns: 1fr; } .hero-meta { text-align:left; }
  .summary, .two, .two-sec, .mixes, .quiet .facts { grid-template-columns: 1fr; }
  .kpis { grid-template-columns: repeat(2, 1fr); }
}
@media print {
  body { background:#fff; } main { padding: 0; } .hero { box-shadow:none; }
  section, .panel, .kpi { break-inside: avoid; }
}
"""
