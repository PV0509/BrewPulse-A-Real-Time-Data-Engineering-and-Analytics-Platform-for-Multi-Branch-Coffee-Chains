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

export function demoSnapshot(branch) {
  const snap = chainSnapshot();
  if (!branch) return snap;
  // One branch: keep its own rows and scale the chain totals by its share.
  const row = snap.branches.find((b) => b.code === branch);
  const share = row ? row.revenue / snap.branches.reduce((a, b) => a + b.revenue, 0) : 0.15;
  const t = snap.today;
  const keep = (list) => list.map((x) => ({ ...x, branch_code: branch }));
  return {
    ...snap,
    scope: branch,
    today: {
      ...t, orders: row?.orders ?? 0, revenue: row?.revenue ?? 0, refunds: Math.round(t.refunds * share),
      voids: Math.round(t.voids * share), orders_last_min: Math.max(1, Math.round(t.orders_last_min * share)),
      revenue_15m: +(t.revenue_15m * share).toFixed(2),
    },
    branches: row ? [row] : [],
    per_minute: snap.per_minute.map((p) => ({ ...p, orders: Math.max(0, Math.round(p.orders * share)), revenue: +(p.revenue * share).toFixed(2) })),
    top_products: snap.top_products.map((p) => ({ ...p, qty: Math.round(p.qty * share) })),
    alerts: keep(snap.alerts.slice(0, 4)).map((a) => ({ ...a, message: a.message.replace(/\b(BKK1|RVF|TTP|SRP|BTB|KPT)\b/g, branch) })),
    alert_counts: snap.alerts.slice(0, 4).reduce((c, a) => ({ ...c, [a.severity]: (c[a.severity] || 0) + 1 }), {}),
    stock: keep(snap.stock.slice(0, 4)),
  };
}

function chainSnapshot() {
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

export function demoTrends(branch) {
  const all = chainTrends();
  if (!branch) return all;
  const share = (BRANCHES.find((b) => b.code === branch)?.w || 1) / BRANCHES.reduce((a, b) => a + b.w, 0);
  return {
    ...all,
    daily: all.daily.filter((d) => d.code === branch),
    forecast: all.forecast.filter((d) => d.code === branch),
    hourly: all.hourly.map((h) => ({ ...h, revenue: +(h.revenue * share).toFixed(2) })),
  };
}

function chainTrends() {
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

/* ------------------------------------------------------------------ demo logins */

const PERMS = {
  head_manager: ['all_branches', 'delete_orders', 'run_query', 'view_board', 'view_reports'],
  branch_manager: ['delete_orders', 'run_query', 'view_board', 'view_reports'],
  seller: ['view_board'],
};
const LABEL = { head_manager: 'Head manager', branch_manager: 'Branch manager', seller: 'Seller' };
const ALL = BRANCHES.map((b, i) => ({ id: i + 1, code: b.code, name: b.name, city: b.city }));
const person = (id, username, full_name, role, b) => ({
  id, username, full_name, role, role_label: LABEL[role], permissions: PERMS[role],
  branch_id: b?.id ?? null, branch_code: b?.code ?? null, branch_name: b?.name ?? null,
  branches: role === 'head_manager' ? ALL : [],
});
export const DEMO_USERS = [
  person(1, 'head.manager', 'Head Manager', 'head_manager', ALL[0]),
  ...ALL.map((b, i) => person(2 + i, `manager.${b.code.toLowerCase()}`, ['Sokha Chan', 'Rithy Meas', 'Vanna Kim', 'Pisey Ly', 'Kosal Heng', 'Bopha Keo'][i], 'branch_manager', b)),
  ...ALL.map((b, i) => person(8 + i, `seller.${b.code.toLowerCase()}`, ['Dara Sok', 'Sreymom Nuon', 'Visal Pich', 'Nimol Seng', 'Chenda Ly', 'Makara Kim'][i], 'seller', b)),
];

/* ------------------------------------------------------------------ demo query console */

export function demoQuery(sql, user) {
  const s = sql.trim();
  if (!/^\s*(--[^\n]*\n\s*)*(select|with|show|describe|desc|explain)\b/i.test(s)) {
    const e = new Error('Only read queries are allowed here: SELECT, WITH, SHOW, DESCRIBE or EXPLAIN');
    throw e;
  }
  const codes = user.branch_code && user.role !== 'head_manager' ? [user.branch_code] : BRANCHES.map((b) => b.code);
  const lower = s.toLowerCase();
  let columns; let rows;
  if (lower.includes('hour')) {
    columns = ['hour', 'orders', 'revenue'];
    rows = Array.from({ length: 15 }, (_, i) => { const o = Math.round((40 + 120 * Math.exp(-((i + 6 - 8) ** 2) / 4) + 60 * Math.exp(-((i + 6 - 15) ** 2) / 6)) * codes.length / 6); return [i + 6, o, +(o * 4.6).toFixed(2)]; });
  } else if (lower.includes('product')) {
    columns = ['product_name', 'qty', 'revenue'];
    rows = PRODUCTS.map((p, i) => { const q = Math.round((900 - i * 90) * codes.length / 6); return [p, q, +(q * 4.4).toFixed(2)]; });
  } else if (lower.includes('employee') || lower.includes('refund')) {
    columns = ['branch_code', 'employee', 'refunds', 'voids'];
    rows = codes.flatMap((c, i) => [[c, ['Dara Sok', 'Sreymom Nuon', 'Visal Pich', 'Nimol Seng', 'Chenda Ly', 'Makara Kim'][BRANCHES.findIndex((b) => b.code === c)] || 'Staff', 3 - (i % 3), i % 2]]);
  } else if (lower.includes('stock') || lower.includes('inventory')) {
    columns = ['branch_code', 'ingredient_name', 'on_hand', 'reorder_point', 'stock_status'];
    rows = codes.flatMap((c) => INGREDIENTS.slice(0, 3).map(([n], j) => [c, n, 400 + j * 650, 2000, j === 2 ? 'OK' : 'LOW']));
  } else {
    columns = ['branch_code', 'orders', 'revenue', 'avg_ticket'];
    rows = codes.map((c) => { const b = BRANCHES.find((x) => x.code === c); const o = Math.round(420 * b.w); return [c, o, +(o * 4.6).toFixed(2), 4.6]; });
  }
  return {
    columns, rows, row_count: rows.length, truncated: false, elapsed_ms: +(8 + Math.random() * 30).toFixed(1),
    ran_as: user.role === 'head_manager' ? 'bp_query_all' : `bp_query_${user.branch_code.toLowerCase()}`,
  };
}

/* ------------------------------------------------------------------ demo orders */

let demoOrderList = null;
let demoDeleted = [];
const STATUSES = ['completed', 'completed', 'completed', 'completed', 'completed', 'completed', 'refunded', 'voided'];

function makeOrders() {
  const now = Date.now();
  return Array.from({ length: 160 }, (_, i) => {
    const b = BRANCHES[i % 6];
    const n = 1 + rnd(3);
    const items = Array.from({ length: n }, () => `${PRODUCTS[rnd(PRODUCTS.length)]} ×${1 + rnd(2)}`);
    const total = +(n * (3.5 + Math.random() * 2.5)).toFixed(2);
    const when = new Date(now - i * 47000 - rnd(30000));
    return {
      order_id: 90000 - i, order_number: `${b.code}-${when.toISOString().slice(0, 10).replaceAll('-', '')}-${String(900 - i).padStart(4, '0')}`,
      branch_code: b.code, employee: ['Dara Sok', 'Sreymom Nuon', 'Visal Pich', 'Nimol Seng', 'Chenda Ly', 'Makara Kim'][i % 6],
      channel: ['walk_in', 'pickup', 'delivery'][rnd(3)], payment_method: ['aba_qr', 'cash', 'card', 'wing'][rnd(4)],
      status: STATUSES[rnd(STATUSES.length)], total_amount: total, discount_amount: 0, ordered_at: when.toISOString(),
      items: items.join(', '), item_count: n,
    };
  });
}

export function demoOrders(branch, status, q) {
  if (!demoOrderList) demoOrderList = makeOrders();
  return demoOrderList
    .filter((o) => (!branch || o.branch_code === branch) && (!status || o.status === status)
      && (!q || o.order_number.toLowerCase().includes(q.toLowerCase())))
    .slice(0, 80);
}

export function demoDeleteOrder(orderId, reason, user) {
  if (!reason || reason.trim().length < 3) throw new Error('A reason is required');
  const o = demoOrderList.find((x) => x.order_id === orderId);
  if (!o) throw new Error(`Order ${orderId} does not exist`);
  if (user.role === 'branch_manager' && o.branch_code !== user.branch_code) throw new Error('You can only delete orders from your own branch');
  demoOrderList = demoOrderList.filter((x) => x.order_id !== orderId);
  demoDeleted = [{
    deletion_id: demoDeleted.length + 1, order_number: o.order_number, branch_code: o.branch_code, status: o.status,
    total_amount: o.total_amount, ordered_at: o.ordered_at, reason: reason.trim(), deleted_by: user.full_name,
    deleted_at: new Date().toISOString(),
  }, ...demoDeleted];
  return { order_number: o.order_number, total_amount: o.total_amount };
}

export function demoDeletedOrders(branch) {
  return demoDeleted.filter((d) => !branch || d.branch_code === branch);
}

/* ------------------------------------------------------------------ demo reports */

export function demoReports(user) {
  const out = [];
  const today = new Date();
  for (let back = 0; back < 7; back += 1) {
    const d = new Date(today.getTime() - back * 86400000).toISOString().slice(0, 10);
    const scopes = user.role === 'head_manager' ? ['CHAIN', ...BRANCHES.map((b) => b.code)] : [user.branch_code];
    scopes.forEach((scope, i) => {
      const b = BRANCHES.find((x) => x.code === scope);
      const revenue = +((b ? 1700 * b.w : 10650) * (0.9 + ((back * 7 + i) % 5) * 0.05)).toFixed(2);
      out.push({
        date: d, scope, scope_name: b ? b.name : 'All branches', generated_at: `${d}, 21:00`, revenue,
        orders: Math.round(revenue / 4.6), change_vs_last_week: +(((back * 13 + i * 7) % 21) - 8).toFixed(1),
        high_alerts: (back + i) % 3, stock_issues: (back + 2 * i) % 4, deletions: back === 0 && i < 2 ? 1 : 0,
        url: `/demo-reports/${scope === 'CHAIN' ? 'CHAIN' : 'BRANCH'}.html`,
      });
    });
  }
  return out;
}
