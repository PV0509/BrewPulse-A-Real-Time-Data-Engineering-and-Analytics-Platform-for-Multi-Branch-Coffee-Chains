import { useEffect, useRef, useState } from 'react';
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ResponsiveContainer,
  Tooltip, XAxis, YAxis, ReferenceLine,
} from 'recharts';
import {
  AlertTriangle, ArrowRightLeft, BadgePercent, Banknote, BellRing, CreditCard, Database, Flame, PackageX, Plane, QrCode,
  Radio, Server, ShieldAlert, TrendingDown, Workflow, Zap,
} from 'lucide-react';
import { compact, int, usd } from './api';

export const BRANCH_COLORS = {
  BKK1: '#f2a541', RVF: '#4fb3a9', TTP: '#e06c75', SRP: '#6ca6e0', BTB: '#b48ee0', KPT: '#a3c45b',
};
// Branches added later get a steady colour picked from their code.
const EXTRA_COLORS = ['#e08bb5', '#7fd0c7', '#d9b45b', '#8f9be8', '#c98c6b', '#8fce8a'];
export const branchColor = (code) => BRANCH_COLORS[code] || EXTRA_COLORS[[...String(code)].reduce((a, c) => (a * 31 + c.charCodeAt(0)) % 997, 7) % EXTRA_COLORS.length];

/* ------------------------------------------------------------------ primitives */

export function Card({ title, icon: Icon, right, className = '', children }) {
  return (
    <section className={`card ${className}`}>
      {(title || right) && (
        <header className="card-head">
          <h2>{Icon && <Icon size={15} strokeWidth={2.2} />}{title}</h2>
          {right}
        </header>
      )}
      {children}
    </section>
  );
}

/** Number that eases toward its new value instead of jumping. */
export function Ticker({ value, format = int }) {
  const [shown, setShown] = useState(value ?? 0);
  const from = useRef(value ?? 0);
  useEffect(() => {
    if (value == null) return undefined;
    const start = performance.now();
    const a = from.current;
    let raf;
    const step = (t) => {
      // rAF's timestamp can be slightly earlier than `start`; clamp so the tween never overshoots below `a`.
      const k = Math.min(1, Math.max(0, (t - start) / 700));
      const eased = 1 - (1 - k) ** 3;
      setShown(a + (value - a) * eased);
      if (k < 1) raf = requestAnimationFrame(step); else from.current = value;
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [value]);
  return <>{value == null ? '–' : format(shown)}</>;
}

function Sparkline({ points, dataKey, color }) {
  if (!points || points.length < 2) return <div className="spark" />;
  return (
    <div className="spark">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={points} margin={{ top: 2, right: 0, bottom: 0, left: 0 }}>
          <defs>
            <linearGradient id={`sp-${dataKey}`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={color} stopOpacity={0.45} />
              <stop offset="100%" stopColor={color} stopOpacity={0} />
            </linearGradient>
          </defs>
          <YAxis hide domain={['dataMin', 'dataMax']} />
          <Area type="monotone" dataKey={dataKey} stroke={color} strokeWidth={1.6} fill={`url(#sp-${dataKey})`} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

export function Kpi({ label, value, format, sub, icon: Icon, color = 'var(--accent)', history, dataKey }) {
  return (
    <div className="kpi card">
      <div className="kpi-top">
        <span className="kpi-label">{label}</span>
        <span className="kpi-icon" style={{ color, background: `color-mix(in srgb, ${color} 14%, transparent)` }}>
          <Icon size={16} strokeWidth={2.2} />
        </span>
      </div>
      <div className="kpi-value"><Ticker value={value} format={format} /></div>
      <div className="kpi-sub">{sub}</div>
      {dataKey && <Sparkline points={history} dataKey={dataKey} color={color} />}
    </div>
  );
}

export function Tag({ kind, children }) {
  return <span className={`tag tag-${String(kind).toLowerCase()}`}>{children}</span>;
}

function ChartTip({ active, payload, label, fmt = (v) => v, labelFmt = (l) => l }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="tip">
      <div className="tip-label">{labelFmt(label)}</div>
      {payload.map((p) => (
        <div key={p.dataKey} className="tip-row">
          <i style={{ background: p.color || p.stroke || p.fill }} />
          <span>{p.name}</span>
          <b>{fmt(p.value, p.dataKey)}</b>
        </div>
      ))}
    </div>
  );
}

const hhmm = (iso) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? String(iso).slice(11, 16)
    : d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Phnom_Penh' });
};
const axis = { stroke: 'var(--muted)', fontSize: 11, tickLine: false, axisLine: false };

/* ------------------------------------------------------------------ live panels */

export function OrdersPerMinute({ points }) {
  const data = (points || []).map((p) => ({ ...p, label: p.minute }));
  const avg = data.length ? data.reduce((a, p) => a + p.orders, 0) / data.length : 0;
  return (
    <div className="chart-lg">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 10, right: 8, bottom: 0, left: -18 }}>
          <defs>
            <linearGradient id="opm" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--accent)" stopOpacity={0.55} />
              <stop offset="100%" stopColor="var(--accent)" stopOpacity={0.02} />
            </linearGradient>
            <linearGradient id="rpm" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#4fb3a9" stopOpacity={0.25} />
              <stop offset="100%" stopColor="#4fb3a9" stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid vertical={false} stroke="var(--grid)" />
          <XAxis dataKey="label" tickFormatter={hhmm} minTickGap={36} {...axis} />
          <YAxis yAxisId="o" {...axis} allowDecimals={false} />
          <YAxis yAxisId="r" orientation="right" hide />
          <Tooltip content={<ChartTip labelFmt={hhmm} fmt={(v, k) => (k === 'revenue' ? usd(v) : int(v))} />} cursor={{ stroke: 'var(--line-strong)' }} />
          <ReferenceLine yAxisId="o" y={avg} stroke="var(--muted)" strokeDasharray="4 4" strokeOpacity={0.6} />
          <Area yAxisId="r" type="monotone" dataKey="revenue" name="Revenue" stroke="#4fb3a9" strokeWidth={1.5} fill="url(#rpm)" isAnimationActive={false} />
          <Area yAxisId="o" type="monotone" dataKey="orders" name="Orders" stroke="var(--accent)" strokeWidth={2.4} fill="url(#opm)" isAnimationActive={false}
            activeDot={{ r: 4, strokeWidth: 0 }} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

export function TopProducts({ rows }) {
  const max = Math.max(1, ...(rows || []).map((r) => r.qty));
  return (
    <ol className="rank">
      {(rows || []).map((r, i) => (
        <li key={r.product}>
          <span className="rank-n">{i + 1}</span>
          <div className="rank-body">
            <div className="rank-line"><span>{r.product}</span><b>{int(r.qty)}</b></div>
            <div className="meter"><i style={{ width: `${(100 * r.qty) / max}%` }} /></div>
          </div>
        </li>
      ))}
      {!rows?.length && <li className="empty">No completed orders in the last hour.</li>}
    </ol>
  );
}

const PAYMENT_KINDS = [
  { method: 'cash', label: 'Cash', icon: Banknote, color: '#a3c45b' },
  { method: 'qr', label: 'QR', icon: QrCode, color: '#6ca6e0' },
  { method: 'other', label: 'Card and delivery app', icon: CreditCard, color: '#b48ee0' },
];

/** How customers paid today, and whether they were loyalty members or walk-ins. */
export function PaymentMix({ rows }) {
  const by = new Map((rows || []).map((r) => [r.method, r]));
  const total = (rows || []).reduce((a, r) => a + r.orders, 0) || 1;
  return (
    <div className="paymix">
      {PAYMENT_KINDS.map(({ method, label, icon: Icon, color }) => {
        const r = by.get(method) || { orders: 0, revenue: 0, members: 0, walk_ins: 0 };
        const pct = (100 * r.orders) / total;
        return (
          <div key={method}>
            <div className="paymix-top"><Icon size={16} style={{ color }} /><span>{label}</span><b>{pct.toFixed(0)}%</b></div>
            <div className="meter thick"><i style={{ width: `${pct}%`, background: color }} /></div>
            <div className="small muted">{int(r.orders)} orders · {usd(r.revenue, 0)} · {int(r.members)} members, {int(r.walk_ins)} walk-ins</div>
          </div>
        );
      })}
    </div>
  );
}

export function BranchLeaderboard({ rows }) {
  const max = Math.max(1, ...(rows || []).map((r) => r.revenue || 0));
  const total = (rows || []).reduce((a, r) => a + (r.revenue || 0), 0) || 1;
  return (
    <div className="branches">
      {(rows || []).map((r, i) => (
        <div className="branch" key={r.code}>
          <div className={`medal m${i + 1}`}>{i + 1}</div>
          <div className="branch-id">
            <div><b style={{ color: branchColor(r.code) }}>{r.code}</b> <span className="muted">{r.name}</span></div>
            <div className="muted small">{r.city}</div>
          </div>
          <div className="branch-bar">
            <div className="meter thick"><i style={{ width: `${(100 * (r.revenue || 0)) / max}%`, background: branchColor(r.code) }} /></div>
            <div className="small muted">{((100 * (r.revenue || 0)) / total).toFixed(1)}% of chain</div>
          </div>
          <div className="num"><b>{usd(r.revenue, 0)}</b><div className="small muted">{int(r.orders)} orders</div></div>
          <div className="num busy">
            <Activity level={r.last_5m} />
            <div className="small muted">{int(r.last_5m)} / 5m</div>
          </div>
        </div>
      ))}
    </div>
  );
}

function Activity({ level = 0 }) {
  const bars = 5;
  const lit = Math.min(bars, Math.ceil((level || 0) / 4));
  return (
    <div className="activity" title={`${level} orders in the last 5 minutes`}>
      {Array.from({ length: bars }, (_, i) => <i key={i} className={i < lit ? 'on' : ''} style={{ height: 4 + i * 3 }} />)}
    </div>
  );
}

const RULE_ICONS = {
  refund_burst: ArrowRightLeft, large_order: Flame, heavy_discount: BadgePercent, price_override: CreditCard,
  impossible_travel: Plane, sales_drop: TrendingDown, stock_out: PackageX, low_stock: PackageX, refund_or_void: ArrowRightLeft,
};

export function AlertFeed({ alerts }) {
  const seen = useRef(null);
  const keys = (alerts || []).map((a) => a.rule + a.at + a.message);
  const fresh = new Set(seen.current ? keys.filter((k) => !seen.current.has(k)) : []);
  useEffect(() => { seen.current = new Set(keys); });
  if (!alerts?.length) {
    return <div className="empty">No anomalies yet. Inject one: <code>scripts\brewpulse.ps1 scenario refund_burst</code></div>;
  }
  return (
    <div className="feed">
      {alerts.map((a) => {
        const k = a.rule + a.at + a.message;
        const Icon = RULE_ICONS[a.rule.toLowerCase()] || AlertTriangle;
        return (
          <div className={`alert sev-${a.severity} ${fresh.has(k) ? 'fresh' : ''}`} key={k}>
            <div className="alert-icon"><Icon size={15} /></div>
            <div className="alert-body">
              <div className="alert-top">
                <b>{a.rule.toLowerCase().replace(/_/g, ' ')}</b>
                <Tag kind={a.severity}>{a.severity}</Tag>
                <span className="muted small mono">{a.branch_code} · {a.at}</span>
              </div>
              <div className="alert-msg">{a.message}</div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function InventoryWatch({ rows }) {
  if (!rows?.length) return <div className="empty">Every ingredient is comfortably stocked.</div>;
  return (
    <div className="stock">
      {rows.map((s) => {
        const pct = Math.max(0, Math.min(100, (100 * s.on_hand) / Math.max(1, s.reorder_point * 1.5)));
        const eta = s.minutes_to_stockout;
        return (
          <div className="stock-row" key={s.branch_code + s.ingredient_name}>
            <div className="stock-name">
              <b>{s.ingredient_name}</b>
              <span className="muted small"><span style={{ color: branchColor(s.branch_code) }}>●</span> {s.branch_code}</span>
            </div>
            <div className="stock-gauge">
              <div className={`meter thick st-${s.stock_status}`}><i style={{ width: `${pct}%` }} /><em style={{ left: `${100 / 1.5}%` }} /></div>
              <div className="small muted">{int(s.on_hand)} {s.unit} · reorder at {int(s.reorder_point)}</div>
            </div>
            <Tag kind={s.stock_status}>{s.stock_status}</Tag>
            <div className={`eta ${eta != null && eta < 30 ? 'urgent' : ''}`}>
              {eta == null ? '–' : eta >= 120 ? `${(eta / 60).toFixed(1)} h` : `${int(eta)} min`}
              <div className="small muted">to empty</div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

/* ------------------------------------------------------------------ pipeline */

// Each reads Kafka on its own, so one can stop without holding up the others.
const CONSUMERS = [
  { name: 'warehouse', label: 'Warehouse loader', to: '→ ClickHouse', icon: Server },
  { name: 'anomaly', label: 'Anomaly detector', to: '→ alerts topic', icon: ShieldAlert },
  { name: 'notifier', label: 'Alert notifier', to: 'alerts topic → Telegram', icon: BellRing },
];

export function PipelineFlow({ pipeline = {}, recon = {}, batch = [] }) {
  const healthy = pipeline.connector === 'RUNNING' && pipeline.seconds_since_event != null && pipeline.seconds_since_event < 30;
  const consumers = new Map((pipeline.consumers || []).map((c) => [c.name, c]));
  const nodes = [
    { name: 'PostgreSQL', sub: 'POS OLTP', icon: Database },
    { name: 'Debezium', sub: pipeline.connector || '–', icon: Radio, bad: pipeline.connector && pipeline.connector !== 'RUNNING' },
    { name: 'Kafka', sub: `${compact(pipeline.events_5m)} ev / 5m`, icon: Workflow },
  ];
  return (
    <div>
      <div className={`flow ${healthy ? 'flowing' : 'stalled'}`}>
        {nodes.map((n, i) => (
          <div className="flow-step" key={n.name}>
            <div className={`flow-node ${n.bad ? 'bad' : ''}`}>
              <n.icon size={18} />
              <b>{n.name}</b>
              <span>{n.sub}</span>
            </div>
            <div className="flow-pipe"><i /><i /><i /></div>
          </div>
        ))}
        <ul className="fan">
          {CONSUMERS.map(({ name, label, to, icon: Icon }) => {
            const c = consumers.get(name);
            const state = !c ? 'unknown' : !c.running ? 'stopped' : c.lag > 1000 ? 'behind' : 'running';
            return (
              <li key={name} className={state}>
                <Icon size={16} />
                <span><b>{label}</b><small>{to}</small></span>
                <em title="Messages in Kafka this consumer has not read yet">{state}{c?.lag != null && <small>{int(c.lag)} to read</small>}</em>
              </li>
            );
          })}
        </ul>
      </div>
      <div className="health">
        <div><span>Avg latency</span><b>{pipeline.avg_latency_ms == null ? '–' : `${(pipeline.avg_latency_ms / 1000).toFixed(2)} s`}</b></div>
        <div><span>Max latency (5m)</span><b>{pipeline.max_latency_ms == null ? '–' : `${(pipeline.max_latency_ms / 1000).toFixed(2)} s`}</b></div>
        <div><span>Last event</span><b>{pipeline.seconds_since_event == null ? '–' : `${pipeline.seconds_since_event.toFixed(1)} s ago`}</b></div>
        <div><span>PG ⇄ CH reconcile</span>
          <b className={recon.drift ? 'warn' : 'ok'}>{int(recon.match || 0)} ✓ {recon.drift ? `· ${recon.drift} drift` : ''}</b>
        </div>
      </div>
      <div className="batch">
        <div className="batch-title"><Zap size={13} /> Batch pipeline</div>
        {batch.map((b) => (
          <div className="batch-row" key={b.step + b.at}>
            <span className={`dot ${/^success/i.test(b.status) ? 'ok' : /^running/i.test(b.status) ? 'run' : 'bad'}`} />
            <b className="mono">{b.step}</b>
            <span className="muted mono small">{b.at}</span>
            <span className="batch-msg">{b.message}</span>
          </div>
        ))}
        {!batch.length && <div className="empty">Batch has not run yet.</div>}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ trends */

const shortDay = (d) => new Date(d + 'T00:00:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });

export function RevenueTrend({ trends, selected }) {
  if (!trends) return <div className="chart-xl skeleton" />;
  const byDay = new Map();
  const codes = new Set();
  const lastActual = trends.daily.at(-1)?.day;
  trends.daily.forEach((r) => {
    codes.add(r.code);
    const row = byDay.get(r.day) || { day: r.day };
    row[r.code] = r.revenue;
    byDay.set(r.day, row);
  });
  trends.forecast.forEach((r) => {
    const row = byDay.get(r.day) || { day: r.day };
    row[`${r.code}_f`] = r.revenue;
    byDay.set(r.day, row);
  });
  // Join the forecast line to the last actual point so it reads as a continuation.
  if (trends.forecast.length && lastActual && byDay.has(lastActual)) {
    const row = byDay.get(lastActual);
    codes.forEach((c) => { row[`${c}_f`] = row[c]; });
  }
  const data = [...byDay.values()].sort((a, b) => (a.day < b.day ? -1 : 1));
  const show = [...codes].filter((c) => !selected || selected === c);
  return (
    <div className="chart-xl">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 10, right: 12, bottom: 0, left: -6 }}>
          <CartesianGrid vertical={false} stroke="var(--grid)" />
          <XAxis dataKey="day" tickFormatter={shortDay} minTickGap={28} {...axis} />
          <YAxis tickFormatter={(v) => `$${compact(v)}`} {...axis} />
          <Tooltip content={<ChartTip labelFmt={shortDay} fmt={(v) => usd(v, 0)} />} cursor={{ stroke: 'var(--line-strong)' }} />
          {trends.forecast.length > 0 && lastActual && <ReferenceLine x={lastActual} stroke="var(--muted)" strokeDasharray="3 3" label={{ value: 'forecast →', fill: 'var(--muted)', fontSize: 11, position: 'insideTopRight' }} />}
          {show.map((c) => (
            <Line key={c} type="monotone" dataKey={c} name={c} stroke={branchColor(c)} strokeWidth={selected ? 2.8 : 2} dot={false} isAnimationActive={false} />
          ))}
          {trends.forecast.length > 0 && show.map((c) => (
            <Line key={`${c}_f`} type="monotone" dataKey={`${c}_f`} name={`${c} forecast`} stroke={branchColor(c)} strokeWidth={2} strokeDasharray="5 4" dot={false} isAnimationActive={false} legendType="none" />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export function BranchTotals({ trends, selected, onSelect }) {
  if (!trends) return null;
  const totals = {};
  trends.daily.forEach((r) => { totals[r.code] = (totals[r.code] || 0) + r.revenue; });
  const data = Object.entries(totals).map(([code, revenue]) => ({ code, revenue })).sort((a, b) => b.revenue - a.revenue);
  return (
    <div className="chart-md">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} layout="vertical" margin={{ top: 0, right: 16, bottom: 0, left: 0 }}>
          <XAxis type="number" hide />
          <YAxis type="category" dataKey="code" width={46} {...axis} />
          <Tooltip content={<ChartTip fmt={(v) => usd(v, 0)} />} cursor={{ fill: 'var(--hover)' }} />
          <Bar dataKey="revenue" name="Revenue" radius={[0, 6, 6, 0]} barSize={18} onClick={(d) => onSelect(selected === d.code ? null : d.code)} cursor="pointer">
            {data.map((d) => <Cell key={d.code} fill={branchColor(d.code)} fillOpacity={!selected || selected === d.code ? 1 : 0.25} />)}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

const DOW = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

export function Heatmap({ trends }) {
  if (!trends) return <div className="chart-md skeleton" />;
  const hours = [...new Set(trends.hourly.map((r) => r.hour))].sort((a, b) => a - b);
  const max = Math.max(1, ...trends.hourly.map((r) => r.revenue));
  const cell = new Map(trends.hourly.map((r) => [`${r.dow}-${r.hour}`, r.revenue]));
  return (
    <div className="heat" style={{ gridTemplateColumns: `38px repeat(${hours.length}, 1fr)` }}>
      <span />
      {hours.map((h) => <span key={h} className="heat-h">{h % 3 === 0 ? `${h}h` : ''}</span>)}
      {DOW.map((d, i) => (
        <div className="heat-row" key={d} style={{ display: 'contents' }}>
          <span className="heat-d">{d}</span>
          {hours.map((h) => {
            const v = cell.get(`${i + 1}-${h}`) || 0;
            return <i key={h} title={`${d} ${h}:00 · ${usd(v, 0)}`} style={{ '--k': (v / max).toFixed(3) }} />;
          })}
        </div>
      ))}
    </div>
  );
}
