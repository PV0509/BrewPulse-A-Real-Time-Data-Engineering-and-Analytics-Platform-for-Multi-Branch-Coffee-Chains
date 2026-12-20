// Demo feed: used when the FastAPI backend is unreachable (e.g. previewing the
// frontend without Docker). Shapes match /api/snapshot and /api/trends exactly.

const BRANCHES = [
  { code: 'BKK1', name: 'BKK1 Flagship', city: 'Phnom Penh', w: 1.6 },
  { code: 'RVF', name: 'Riverside', city: 'Phnom Penh', w: 1.45 },
  { code: 'TTP', name: 'Toul Tom Poung', city: 'Phnom Penh', w: 1.1 },
  { code: 'SRP', name: 'Siem Reap Old Market', city: 'Siem Reap', w: 1.05 },
  { code: 'BTB', name: 'Battambang Centre', city: 'Battambang', w: 0.6 },
  { code: 'KPT', name: 'Kampot Riverside', city: 'Kampot', w: 0.55 },
];
const PRODUCTS = ['Iced Latte', 'Khmer Iced Coffee', 'Cappuccino', 'Matcha Latte', 'Americano', 'Croissant', 'Passion Soda', 'Mocha'];
const INGREDIENTS = [['Whole milk', 'ml'], ['Espresso beans', 'g'], ['Condensed milk', 'ml'], ['Matcha powder', 'g'], ['Croissant', 'pcs'], ['Ice', 'g']];
const RULES = [
  ['REFUND_BURST', 'high', (b) => `Employee E${100 + rnd(40)} issued 4 refunds in 10 min at ${b}`],
  ['LARGE_ORDER', 'high', (b) => `Order of ${20 + rnd(30)} items at ${b} is 6.2σ above normal`],
  ['HEAVY_DISCOUNT', 'medium', (b) => `${50 + rnd(40)}% discount applied at ${b}`],
  ['PRICE_OVERRIDE', 'medium', (b) => `Unit price below cost on Iced Latte at ${b}`],
  ['IMPOSSIBLE_TRAVEL', 'high', (b) => `Card used at BKK1 and ${b} within 4 minutes`],
  ['LOW_STOCK', 'medium', (b) => `Whole milk at ${b} is below its reorder point`],
];

function rnd(n) { return Math.floor(Math.random() * n); }
const ppTime = (d) => d.toLocaleTimeString('en-GB', { timeZone: 'Asia/Phnom_Penh', hour12: false });

let state = null;

function init() {
  const now = Date.now();
  const per_minute = Array.from({ length: 30 }, (_, i) => {
    const orders = 28 + rnd(22);
    return { minute: new Date(now - (29 - i) * 60000).toISOString(), orders, revenue: +(orders * (4.2 + Math.random())).toFixed(2) };
  });
  state = {
    orders: 2140 + rnd(200),
    revenue: 9800 + Math.random() * 600,
    refunds: 11, voids: 6,
    branchOrders: BRANCHES.map((b) => Math.round(400 * b.w + rnd(60))),
    per_minute,
    alerts: Array.from({ length: 6 }, () => makeAlert(new Date(now - rnd(3_000_000)))).sort((a, b) => (a.at < b.at ? 1 : -1)),
    stock: INGREDIENTS.map(([name, unit], i) => ({
      branch_code: BRANCHES[i % 6].code, ingredient_name: name, unit,
      reorder_point: 2000, on_hand: 300 + rnd(2400), burn: 15 + rnd(40),
    })),
  };
}

function makeAlert(when) {
  const [rule, severity, msg] = RULES[rnd(RULES.length)];
  const b = BRANCHES[rnd(6)].code;
  return { rule, severity, message: msg(b), branch_code: b, at: ppTime(when) };
}

export function demoSnapshot() {
  if (!state) init();
  const s = state;
  const newOrders = 1 + rnd(3);
  s.orders += newOrders;
  s.revenue += newOrders * (4 + Math.random() * 2);
  if (Math.random() < 0.03) s.refunds += 1;
  s.branchOrders = s.branchOrders.map((v, i) => v + (Math.random() < BRANCHES[i].w / 3 ? 1 : 0));
  const last = s.per_minute[s.per_minute.length - 1];
  const nowMin = new Date(); nowMin.setSeconds(0, 0);
  if (new Date(last.minute).getTime() < nowMin.getTime()) {
    s.per_minute = [...s.per_minute.slice(1), { minute: nowMin.toISOString(), orders: 0, revenue: 0 }];
  }
  const cur = s.per_minute[s.per_minute.length - 1];
  cur.orders += newOrders; cur.revenue = +(cur.revenue + newOrders * 4.8).toFixed(2);
  if (Math.random() < 0.08) s.alerts = [makeAlert(new Date()), ...s.alerts].slice(0, 12);
  s.stock.forEach((x) => { x.on_hand = Math.max(0, x.on_hand - x.burn / 30); if (x.on_hand <= 0) x.on_hand = 2600; });

  const totalBranch = s.branchOrders.reduce((a, b) => a + b, 0);
  const branches = BRANCHES.map((b, i) => ({
    code: b.code, name: b.name, city: b.city, orders: s.branchOrders[i],
    revenue: +(s.revenue * s.branchOrders[i] / totalBranch).toFixed(2), last_5m: Math.round(8 * b.w + rnd(8)),
  })).sort((a, b) => b.revenue - a.revenue);
  const counts = { high: 0, medium: 0, low: 0 };
  s.alerts.forEach((a) => { counts[a.severity] += 1; });

  return {
    generated_at: new Date().toISOString(),
    demo: true,
    today: {
      orders: s.orders, revenue: +s.revenue.toFixed(2), avg_ticket: +(s.revenue / s.orders).toFixed(2),
      refunds: s.refunds, voids: s.voids, orders_last_min: s.per_minute.at(-2).orders,
      revenue_15m: +s.per_minute.slice(-15).reduce((a, p) => a + p.revenue, 0).toFixed(2),
    },
    branches,
    per_minute: s.per_minute.map((p) => ({ ...p })),
    top_products: PRODUCTS.slice(0, 6).map((product, i) => ({ product, qty: Math.round((180 - i * 24) * (0.9 + Math.random() * 0.2)) })),
    alerts: s.alerts,
    alert_counts: counts,
    stock: s.stock
      .map((x) => {
        const status = x.on_hand <= 0 ? 'OUT' : x.on_hand < x.reorder_point ? 'LOW' : 'OK';
        return { ...x, on_hand: Math.round(x.on_hand), stock_status: status, minutes_to_stockout: Math.round(x.on_hand / x.burn) };
      })
      .filter((x) => x.stock_status !== 'OK' || x.minutes_to_stockout < 60)
      .sort((a, b) => a.minutes_to_stockout - b.minutes_to_stockout),
    pipeline: {
      events_5m: 1400 + rnd(300), avg_latency_ms: 420 + rnd(380), max_latency_ms: 1300 + rnd(900),
      seconds_since_event: Math.random() * 2, connector: 'RUNNING',
    },
    batch: [
      { step: 'reconcile', status: 'success', at: '14:10', message: '84 branch-days compared, 0 drift' },
      { step: 'history', status: 'success', at: '14:09', message: '12 files, 1.2M lines loaded, 3,418 rows quarantined' },
      { step: 'dimensions', status: 'success', at: '14:08', message: 'SCD2: 2 product price changes versioned' },
    ],
    recon: { match: 84, drift: 0 },
  };
}

export function demoTrends() {
  const daily = [];
  const forecast = [];
  const today = new Date(); today.setHours(0, 0, 0, 0);
  for (let d = 30; d >= 0; d -= 1) {
    const day = new Date(today.getTime() - d * 86400000);
    const weekend = [0, 6].includes(day.getDay()) ? 1.25 : 1;
    BRANCHES.forEach((b) => {
      const revenue = +(1700 * b.w * weekend * (0.88 + Math.random() * 0.24) * (1 + (30 - d) * 0.004)).toFixed(2);
      daily.push({ day: day.toISOString().slice(0, 10), code: b.code, revenue, orders: Math.round(revenue / 4.6), avg_ticket: 4.6 });
    });
  }
  for (let d = 1; d <= 7; d += 1) {
    const day = new Date(today.getTime() + d * 86400000);
    const weekend = [0, 6].includes(day.getDay()) ? 1.25 : 1;
    BRANCHES.forEach((b) => {
      const revenue = +(1700 * b.w * weekend * 1.12).toFixed(2);
      forecast.push({ day: day.toISOString().slice(0, 10), code: b.code, revenue, orders: Math.round(revenue / 4.6) });
    });
  }
  const hourly = [];
  for (let dow = 1; dow <= 7; dow += 1) {
    for (let hour = 6; hour <= 21; hour += 1) {
      const morning = Math.exp(-((hour - 8) ** 2) / 3);
      const afternoon = 0.75 * Math.exp(-((hour - 15) ** 2) / 5);
      const weekend = dow >= 6 ? 1.3 : 1;
      hourly.push({ dow, hour, revenue: +((morning + afternoon + 0.15) * 4200 * weekend * (0.9 + Math.random() * 0.2)).toFixed(2) });
    }
  }
  return { daily, forecast, hourly, demo: true };
}
