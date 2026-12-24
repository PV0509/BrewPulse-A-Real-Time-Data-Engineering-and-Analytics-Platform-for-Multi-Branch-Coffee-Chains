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
    payments: demoPayments(row?.orders ?? 0, row?.revenue ?? 0),
    per_minute: snap.per_minute.map((p) => ({ ...p, orders: Math.max(0, Math.round(p.orders * share)), revenue: +(p.revenue * share).toFixed(2) })),
    top_products: snap.top_products.map((p) => ({ ...p, qty: Math.round(p.qty * share) })),
    alerts: keep(snap.alerts.slice(0, 4)).map((a) => ({ ...a, message: a.message.replace(/\b(BKK1|RVF|TTP|SRP|BTB|KPT)\b/g, branch) })),
    alert_counts: snap.alerts.slice(0, 4).reduce((c, a) => ({ ...c, [a.severity]: (c[a.severity] || 0) + 1 }), {}),
    stock: keep(snap.stock.slice(0, 4)),
  };
}

function demoPayments(orders, revenue) {
  return [['cash', 0.27], ['qr', 0.48], ['other', 0.25]].map(([method, share]) => {
    const n = Math.round(orders * share);
    const members = Math.round(n * 0.55);
    return { method, orders: n, revenue: +(revenue * share).toFixed(2), members, walk_ins: n - members };
  });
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
    payments: demoPayments(s.orders, s.revenue),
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
      consumers: ['warehouse', 'anomaly', 'notifier'].map((name) => ({ name, running: true, lag: name === 'notifier' ? 0 : rnd(12) })),
    },
    batch: [
      { step: 'reconcile', status: 'success', at: '14:10', message: '84 branch-days compared, 0 drift' },
      { step: 'history', status: 'success', at: '14:09', message: '12 files, 1.2M lines loaded, 3,418 rows quarantined' },
      { step: 'dimensions', status: 'success', at: '14:08', message: 'SCD2: 2 product price changes versioned' },
    ],
    recon: { match: 84, drift: 0 },
  };
}

export function demoTrends(branch, days) {
  const all = chainTrends();
  if (days) {
    const keep = [...new Set(all.daily.map((d) => d.day))].slice(-days);
    all.daily = all.daily.filter((d) => keep.includes(d.day));
    all.forecast = [];
    all.hourly = all.hourly.map((h) => ({ ...h, revenue: +(h.revenue / 4).toFixed(2) }));
  }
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
  const known = BRANCHES.filter((b) => !b.isNew); // a branch added a moment ago has no history
  for (let d = 30; d >= 0; d -= 1) {
    const day = new Date(today.getTime() - d * 86400000);
    const weekend = [0, 6].includes(day.getDay()) ? 1.25 : 1;
    known.forEach((b) => {
      const revenue = +(1700 * b.w * weekend * (0.88 + Math.random() * 0.24) * (1 + (30 - d) * 0.004)).toFixed(2);
      daily.push({ day: day.toISOString().slice(0, 10), code: b.code, revenue, orders: Math.round(revenue / 4.6), avg_ticket: 4.6 });
    });
  }
  for (let d = 1; d <= 7; d += 1) {
    const day = new Date(today.getTime() + d * 86400000);
    const weekend = [0, 6].includes(day.getDay()) ? 1.25 : 1;
    known.forEach((b) => {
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
  super_admin: ['all_branches', 'decide_refund', 'delete_orders', 'manage_branches', 'manage_staff', 'run_query', 'take_orders', 'view_board', 'view_orders', 'view_reports'],
  branch_manager: ['decide_refund', 'delete_orders', 'manage_staff', 'run_query', 'take_orders', 'view_board', 'view_orders', 'view_reports'],
  seller: ['request_refund', 'take_orders', 'view_orders'],
};
const LABEL = { super_admin: 'Super admin', branch_manager: 'Branch manager', seller: 'Seller' };
const ALL = BRANCHES.map((b, i) => ({ id: i + 1, code: b.code, name: b.name, city: b.city }));
const person = (id, username, full_name, role, b) => ({
  id, username, full_name, role, role_label: LABEL[role], permissions: PERMS[role], history_days: role === 'seller' ? 7 : null,
  branch_id: b?.id ?? null, branch_code: b?.code ?? null, branch_name: b?.name ?? null,
  branches: PERMS[role].includes('all_branches') ? ALL : [],
});
export const DEMO_USERS = [
  person(99, 'super.admin', 'Super Admin', 'super_admin', null),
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
  const codes = user.branch_code ? [user.branch_code] : BRANCHES.map((b) => b.code);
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
    ran_as: PERMS[user.role].includes('all_branches') ? 'bp_query_all' : `bp_query_${user.branch_code.toLowerCase()}`,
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
      channel: 'walk_in', payment_method: ['aba_qr', 'cash', 'card', 'wing'][rnd(4)], customer_type: rnd(2) ? 'member' : 'walk_in',
      status: STATUSES[rnd(STATUSES.length)], total_amount: total, discount_amount: 0, ordered_at: when.toISOString(),
      items: items.join(', '), item_count: n,
    };
  });
}

const PAYMENT_GROUPS = { cash: ['cash'], qr: ['aba_qr', 'wing'], other: ['card', 'delivery_app'] };

export function demoOrders(branch, status, q, payment) {
  if (!demoOrderList) demoOrderList = makeOrders();
  return demoOrderList
    .filter((o) => (!branch || o.branch_code === branch) && (!status || o.status === status)
      && (!payment || PAYMENT_GROUPS[payment].includes(o.payment_method))
      && (!q || o.order_number.toLowerCase().includes(q.toLowerCase())))
    .slice(0, 80)
    .map((o) => ({ ...o, refund_pending: demoRefundList.some((r) => r.order_id === o.order_id && r.status === 'pending') }));
}

export function demoDeleteOrder(orderId, reason, user) {
  if (!reason || reason.trim().length < 3) throw new Error('A reason is required');
  const o = demoOrderList.find((x) => x.order_id === orderId);
  if (!o) throw new Error(`Order ${orderId} does not exist`);
  if (user.role === 'branch_manager' && o.branch_code !== user.branch_code) throw new Error('You can only delete orders from your own branch');
  demoOrderList = demoOrderList.filter((x) => x.order_id !== orderId);
  demoRefundList.forEach((r) => { if (r.order_id === orderId && r.status === 'pending') Object.assign(r, { status: 'rejected', decided_by: user.full_name }); });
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

/* ------------------------------------------------------------------ demo counter */

const CATEGORIES = ['Coffee', 'Tea', 'Frappe', 'Soda', 'Bakery', 'Food'];
const MENU = [
  ['Espresso', 'Coffee', 1.5], ['Hot Americano', 'Coffee', 2], ['Iced Americano', 'Coffee', 2.25], ['Hot Latte', 'Coffee', 2.75],
  ['Iced Latte', 'Coffee', 3], ['Cappuccino', 'Coffee', 2.75], ['Mocha', 'Coffee', 3.25], ['Caramel Macchiato', 'Coffee', 3.5],
  ['Khmer Iced Coffee', 'Coffee', 2], ['Matcha Latte', 'Tea', 3.25], ['Iced Lemon Tea', 'Tea', 1.75], ['Caramel Frappe', 'Frappe', 3.75],
  ['Matcha Frappe', 'Frappe', 3.95], ['Mocha Frappe', 'Frappe', 3.95], ['Cookies and Cream Frappe', 'Frappe', 4.25], ['Strawberry Frappe', 'Frappe', 3.95],
  ['Thai Milk Tea', 'Tea', 2.5], ['Peach Iced Tea', 'Tea', 2.25], ['Hot Green Tea', 'Tea', 1.75],
  ['Passion Fruit Soda', 'Soda', 2.25], ['Butter Croissant', 'Bakery', 1.75], ['Banana Cake', 'Bakery', 1.5], ['Chicken Sandwich', 'Food', 3.5],
  ['Ham and Cheese Toast', 'Food', 3.25], ['Fried Rice', 'Food', 3.75], ['French Fries', 'Food', 2.25],
].map(([name, category, price], i) => ({ id: i + 1, name, category, size: 'Regular', price }))
  .sort((a, b) => CATEGORIES.indexOf(a.category) - CATEGORIES.indexOf(b.category));
export const demoMenu = () => MENU;

export function demoPlaceOrder({ branch, items, payment, loyalty_card: card }, user) {
  if (!demoOrderList) demoOrderList = makeOrders();
  const lines = items.map((i) => ({ ...MENU.find((m) => m.id === i.product_id), qty: i.quantity }));
  const now = new Date();
  const id = Math.max(...demoOrderList.map((o) => o.order_id)) + 1;
  const total = +lines.reduce((a, l) => a + l.price * l.qty, 0).toFixed(2);
  const order = {
    order_id: id, order_number: `${branch}-${now.toISOString().slice(2, 10).replaceAll('-', '')}-P${String(id).padStart(7, '0')}`,
    branch_code: branch, employee: user.full_name, channel: 'walk_in', payment_method: payment,
    customer_type: card ? 'member' : 'walk_in', status: 'completed', total_amount: total, discount_amount: 0,
    ordered_at: now.toISOString(), items: lines.map((l) => `${l.name} ×${l.qty}`).join(', '), item_count: lines.length,
  };
  demoOrderList = [order, ...demoOrderList];
  return order;
}

export const demoBestSellers = (branch) => [['Iced Latte', 1840], ['Khmer Iced Coffee', 1715], ['Matcha Latte', 1290], ['Cappuccino', 1105], ['Mocha', 860]]
  .map(([name, qty]) => ({ name, qty: branch ? Math.round(qty / 6) : qty, today: Math.round(qty / (branch ? 130 : 22)) }));

export function demoMySales(user, onDay) {
  if (!demoOrderList) demoOrderList = makeOrders();
  const day = (d) => new Date(d).toLocaleDateString('en-GB', { timeZone: 'Asia/Phnom_Penh' });
  const mine = demoOrderList.filter((o) => o.employee === user.full_name && o.status === 'completed' && day(o.ordered_at) === day(onDay ? `${onDay}T12:00:00+07:00` : Date.now()));
  const qty = {};
  mine.forEach((o) => o.items.split(', ').forEach((line) => { const [name, n] = line.split(' ×'); qty[name] = (qty[name] || 0) + Number(n); }));
  const paid = (group) => +mine.filter((o) => PAYMENT_GROUPS[group].includes(o.payment_method)).reduce((a, o) => a + o.total_amount, 0).toFixed(2);
  const [cash, qr, other] = ['cash', 'qr', 'other'].map(paid);
  return { orders: mine.length, items: Object.entries(qty).map(([name, n]) => ({ name, qty: n })).sort((a, b) => b.qty - a.qty), cash, qr, other, total: +(cash + qr + other).toFixed(2) };
}

/* ------------------------------------------------------------------ demo branches */

const branchInfo = new Map(ALL.map((b) => [b.code, { seats: 45, opened_on: '2024-06-01', staff: 5 }]));

export function demoBranches() {
  return ALL.map((b) => {
    const m = DEMO_USERS.find((u) => u.role === 'branch_manager' && u.branch_code === b.code && !u.off);
    return { ...b, ...branchInfo.get(b.code), manager_name: m?.full_name ?? null, manager_username: m?.username ?? null };
  });
}

export function demoAddBranch(f) {
  if (ALL.some((b) => b.code === f.code)) throw new Error(`Branch code ${f.code} is already in use`);
  const b = { id: ALL.length + 1, code: f.code, name: f.name.trim(), city: f.city.trim() };
  if (!state) init();
  BRANCHES.push({ ...b, w: 0.5, isNew: true });
  state.branchOrders.push(0);
  ALL.push(b);
  branchInfo.set(b.code, { seats: Number(f.seats), opened_on: f.opened_on, staff: 0 });
  return b;
}

export function demoAddManager(branch, f) {
  const username = f.username.trim().toLowerCase();
  if (DEMO_USERS.some((u) => u.username === username)) throw new Error(`Username ${username} is already taken`);
  const old = DEMO_USERS.find((u) => u.role === 'branch_manager' && u.branch_code === branch.code && !u.off);
  if (old) old.off = true; else branchInfo.get(branch.code).staff += 1;
  DEMO_USERS.push(person(100 + DEMO_USERS.length, username, f.full_name.trim(), 'branch_manager', branch));
  return { username };
}

/* ------------------------------------------------------------------ demo staff + refunds */

export function demoStaff(branch) {
  return DEMO_USERS.filter((u) => u.role === 'seller' && (!branch || u.branch_code === branch))
    .map((u) => ({ id: u.id, username: u.username, full_name: u.full_name, branch_code: u.branch_code, is_active: !u.off, last_login_at: null }));
}

export function demoAddSeller(f) {
  const username = f.username.trim().toLowerCase();
  if (DEMO_USERS.some((u) => u.username === username)) throw new Error(`Username ${username} is already taken`);
  DEMO_USERS.push(person(100 + DEMO_USERS.length, username, f.full_name.trim(), 'seller', ALL.find((b) => b.code === f.branch)));
  branchInfo.get(f.branch).staff += 1;
  return { username };
}

export function demoSetSeller(id, active) {
  const u = DEMO_USERS.find((x) => x.id === id);
  u.off = !active;
  branchInfo.get(u.branch_code).staff += active ? 1 : -1;
}

const demoRefundList = [];
export function demoRefunds(branch) {
  return demoRefundList.filter((r) => !branch || r.branch_code === branch)
    .sort((a, b) => (b.status === 'pending') - (a.status === 'pending') || b.request_id - a.request_id).map((r) => ({ ...r }));
}

export function demoRequestRefund(orderId, reason, user) {
  const o = demoOrderList.find((x) => x.order_id === orderId);
  demoRefundList.push({
    request_id: demoRefundList.length + 1, order_id: orderId, order_number: o.order_number, branch_code: o.branch_code,
    total_amount: o.total_amount, reason: reason.trim(), status: 'pending', requested_by: user.full_name,
    requested_at: new Date().toISOString(), decided_by: null, decided_at: null,
  });
}

export function demoDecideRefund(id, approve, user) {
  const r = demoRefundList.find((x) => x.request_id === id);
  Object.assign(r, { status: approve ? 'approved' : 'rejected', decided_by: user.full_name, decided_at: new Date().toISOString() });
  if (approve) demoOrderList.find((x) => x.order_id === r.order_id).status = 'refunded';
}

/* ------------------------------------------------------------------ demo reports */

export function demoReports(user) {
  const out = [];
  const today = new Date();
  for (let back = 0; back < 7; back += 1) {
    const d = new Date(today.getTime() - back * 86400000).toISOString().slice(0, 10);
    const scopes = PERMS[user.role].includes('all_branches') ? ['CHAIN', ...BRANCHES.map((b) => b.code)] : [user.branch_code];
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
