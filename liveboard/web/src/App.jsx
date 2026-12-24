import { useCallback, useEffect, useState } from 'react';
import {
  Activity, AlertOctagon, BarChart3, Boxes, CalendarClock, Coffee, DollarSign, ExternalLink, FileText,
  Gauge, KeyRound, LogOut, Receipt, ShoppingBag, Siren, Store, Terminal, Timer, Undo2, Users, Wallet,
} from 'lucide-react';
import { api, int, usd, useLiveSnapshot, useSession, useTrends } from './api';
import {
  AlertFeed, BranchLeaderboard, BranchTotals, Card, Heatmap, InventoryWatch, Kpi, OrdersPerMinute,
  PaymentMix, PipelineFlow, RevenueTrend, Tag, TopProducts, branchColor,
} from './components';
import Branches from './Branches';
import Login from './Login';
import Orders from './Orders';
import PasswordDialog from './Password';
import Pos from './Pos';
import QueryConsole from './QueryConsole';
import Reports from './Reports';
import Staff from './Staff';
import { demoRefunds } from './demo';

function Clock() {
  const [now, setNow] = useState(new Date());
  useEffect(() => { const id = setInterval(() => setNow(new Date()), 1000); return () => clearInterval(id); }, []);
  return (
    <div className="clock">
      <span className="mono">{now.toLocaleTimeString('en-GB', { timeZone: 'Asia/Phnom_Penh' })}</span>
      <span className="muted small">{now.toLocaleDateString('en-GB', { timeZone: 'Asia/Phnom_Penh', weekday: 'short', day: 'numeric', month: 'short' })} · Phnom Penh</span>
    </div>
  );
}

const STATUS = {
  live: ['Live', 'ok'], connecting: ['Connecting', 'warn'], reconnecting: ['Reconnecting', 'warn'], demo: ['Demo data', 'demo'],
};

const TABS = [
  { id: 'live', label: 'Live floor', icon: Activity, perm: 'view_board' },
  { id: 'pos', label: 'New order', icon: ShoppingBag, perm: 'take_orders' },
  { id: 'trends', label: 'Trends', icon: BarChart3, perm: 'view_board' },
  { id: 'query', label: 'Query', icon: Terminal, perm: 'run_query' },
  { id: 'orders', label: 'Orders', icon: Receipt, perm: 'view_orders' },
  { id: 'reports', label: 'Reports', icon: FileText, perm: 'view_reports' },
  { id: 'staff', label: 'Staff', icon: Users, perm: 'manage_staff' },
  { id: 'branches', label: 'Branches', icon: Store, perm: 'manage_branches' },
];

const initials = (name) => name.split(' ').map((w) => w[0]).join('').slice(0, 2).toUpperCase();

export default function App() {
  const session = useSession();
  if (session.status === 'loading') {
    return <div className="app"><div className="loading"><div className="cup" />Opening BrewPulse…</div></div>;
  }
  if (session.status !== 'user') return <Login onLogin={session.login} demo={session.demo} />;
  return <Board session={session} />;
}

function Board({ session }) {
  const { user, demo, logout, refresh } = session;
  const perms = new Set(user.permissions);
  const tabs = TABS.filter((t) => perms.has(t.perm));
  const asked = new URLSearchParams(window.location.search).get('tab');
  const [tab, setTab] = useState(tabs.some((t) => t.id === asked) ? asked : 'live');
  const seesAll = perms.has('all_branches');
  const [picked, setPicked] = useState(null); // all-branch roles: null = whole chain
  const scope = seesAll ? picked : user.branch_code;
  const [changingPassword, setChangingPassword] = useState(false);
  const [waiting, setWaiting] = useState(0); // refund requests a manager still has to decide

  const decides = perms.has('decide_refund');
  const countRefunds = useCallback(async () => {
    if (!decides) return;
    try {
      const list = demo ? demoRefunds(scope) : await api(`/api/refunds${scope ? `?branch=${scope}` : ''}`);
      setWaiting(list.filter((r) => r.status === 'pending').length);
    } catch { /* the badge is a hint; the Orders tab shows real errors */ }
  }, [decides, demo, scope]);
  useEffect(() => { countRefunds(); const id = setInterval(countRefunds, 10000); return () => clearInterval(id); }, [countRefunds]);

  return (
    <div className="app">
      <header className="top">
        <div className="brand">
          <div className="logo"><Coffee size={20} strokeWidth={2.4} /></div>
          <div>
            <h1>Brew<span>Pulse</span></h1>
            <div className="muted small">{scope ? `${scope} · ${seesAll ? (user.branches.find((b) => b.code === scope)?.name || '') : user.branch_name}` : `All ${user.branches.length} branches`}</div>
          </div>
        </div>
        <nav className="tabs">
          {tabs.map(({ id, label, icon: Icon }) => (
            <button key={id} className={tab === id ? 'on' : ''} onClick={() => setTab(id)}><Icon size={15} /> {label}{id === 'orders' && waiting > 0 && <span className="badge" title="Refund requests waiting">{waiting}</span>}</button>
          ))}
        </nav>
        <div className="top-right">
          {seesAll && (
            <label className="scope-pick">
              <Store size={14} />
              <select value={picked || ''} onChange={(e) => setPicked(e.target.value || null)}>
                <option value="">All branches</option>
                {user.branches.map((b) => <option key={b.code} value={b.code}>{b.code} · {b.name}</option>)}
              </select>
            </label>
          )}
          <Clock />
          <div className="me">
            <span className="avatar" style={{ '--c': user.branch_code ? branchColor(user.branch_code) : 'var(--accent)' }}>{initials(user.full_name)}</span>
            <span className="me-text"><b>{user.full_name}</b><small>{user.role_label}{user.branch_code && !seesAll ? ` · ${user.branch_code}` : ''}</small></span>
            <button className="icon-btn" onClick={() => setChangingPassword(true)} title="Change password" aria-label="Change password"><KeyRound size={15} /></button>
            <button className="icon-btn" onClick={logout} title="Sign out" aria-label="Sign out"><LogOut size={15} /></button>
          </div>
        </div>
      </header>

      {demo && (
        <div className="banner">
          Demo mode: simulated data and logins, because the API isn't reachable. Run <code>docker compose up -d</code> for the real pipeline.
        </div>
      )}

      {tab === 'live' && <LiveFloor branch={scope} demo={demo} showPipeline={perms.has('run_query')} />}
      {tab === 'trends' && <Trends days={user.history_days} branch={scope} branches={user.branches} demo={demo} />}
      {tab === 'pos' && <Pos user={user} branch={scope} onBranch={setPicked} demo={demo} />}
      {changingPassword && <PasswordDialog demo={demo} onClose={() => setChangingPassword(false)} />}
      {tab === 'staff' && <Staff user={user} branch={scope} demo={demo} />}
      {tab === 'branches' && <Branches demo={demo} onChanged={refresh} />}
      {tab === 'query' && <QueryConsole user={user} demo={demo} />}
      {tab === 'orders' && <Orders user={user} branch={scope} demo={demo} onRefundChange={countRefunds} />}
      {tab === 'reports' && <Reports user={user} demo={demo} />}

      <footer className="foot">
        <span>PostgreSQL → Debezium → Kafka → ClickHouse · batch CSV → clean → SCD2 → ClickHouse</span>
        <span className="links">
          {perms.has('run_query') && <a href="http://localhost:3030" target="_blank" rel="noreferrer">Metabase <ExternalLink size={12} /></a>}
          {seesAll && <a href="http://localhost:18080" target="_blank" rel="noreferrer">Kafka UI <ExternalLink size={12} /></a>}
          <span className="muted">DS-G2 · Data Engineering final project</span>
        </span>
      </footer>
    </div>
  );
}

function LiveStatus({ status }) {
  const [label, tone] = STATUS[status] || STATUS.connecting;
  return <div className={`status ${tone}`}><span className="beacon" />{label}</div>;
}

function LiveFloor({ branch, demo, showPipeline }) {
  const { data, status, history } = useLiveSnapshot(branch, demo);
  const t = data?.today || {};
  const ac = data?.alert_counts || {};
  const p = data?.pipeline || {};
  if (!data) return <main className="grid"><div className="loading"><div className="cup" />Brewing the first snapshot…</div></main>;
  return (
    <main className="grid">
      <div className="kpis">
        <Kpi label="Revenue today" value={t.revenue} format={(v) => usd(v)} icon={DollarSign} color="#f2a541"
          sub={<>{usd(t.revenue_15m)} in the last 15 min</>} history={history} dataKey="revenue" />
        <Kpi label="Orders today" value={t.orders} icon={Receipt} color="#4fb3a9"
          sub={<>{int(t.orders_last_min)} in the last minute</>} history={history} dataKey="orders" />
        <Kpi label="Avg ticket" value={t.avg_ticket} format={(v) => usd(v)} icon={Gauge} color="#6ca6e0"
          sub="completed orders" history={history} dataKey="avg_ticket" />
        <Kpi label="Refunds · voids" value={(t.refunds ?? 0) + (t.voids ?? 0)} icon={Undo2} color="#b48ee0"
          sub={<>{int(t.refunds)} refunds · {int(t.voids)} voids</>} />
        <Kpi label="Alerts · last hour" value={(ac.high || 0) + (ac.medium || 0) + (ac.low || 0)} icon={Siren} color="#e06c75"
          sub={<><Tag kind="high">{ac.high || 0} high</Tag> <Tag kind="medium">{ac.medium || 0} med</Tag></>} history={history} dataKey="alerts" />
        <Kpi label="CDC latency" value={p.avg_latency_ms == null ? null : p.avg_latency_ms / 1000} format={(v) => `${v.toFixed(2)} s`}
          icon={Timer} color="#a3c45b" sub="Postgres commit → ClickHouse" history={history} dataKey="latency" />
      </div>

      <Card title="Orders per minute" icon={Activity} className="span8"
        right={<span className="legend"><LiveStatus status={status} /><i style={{ background: 'var(--accent)' }} />orders <i style={{ background: '#4fb3a9' }} />revenue <i className="dash" />30-min avg</span>}>
        <OrdersPerMinute points={data.per_minute} />
      </Card>
      <Card title="Top sellers · last hour" icon={Coffee} className="span4">
        <TopProducts rows={data.top_products} />
      </Card>

      <Card title="How customers paid · today" icon={Wallet} className="span12">
        <PaymentMix rows={data.payments} />
      </Card>

      {/* One branch: a one-row leaderboard says nothing, so alerts and stock share the row instead. */}
      {!branch && (
        <Card title="Branch leaderboard · today" icon={Store} className="span7">
          <BranchLeaderboard rows={data.branches} />
        </Card>
      )}
      <Card title="Anomaly feed" icon={AlertOctagon} className={branch ? 'span6' : 'span5'}
        right={<span className="muted small">{data.alerts?.length || 0} latest</span>}>
        <AlertFeed alerts={data.alerts} />
      </Card>

      <Card title="Inventory watch · stock-out risk" icon={Boxes} className={branch || showPipeline ? 'span6' : 'span12'}>
        <InventoryWatch rows={data.stock} />
      </Card>
      {showPipeline && (
        <Card title="Data pipeline health" icon={Gauge} className={branch ? 'span12' : 'span6'}>
          <PipelineFlow pipeline={p} recon={data.recon} batch={data.batch} />
        </Card>
      )}
    </main>
  );
}

function Trends({ days, branch: scope, branches, demo }) {
  const trends = useTrends(scope, demo, days);
  const [branch, setBranch] = useState(null);
  const codes = scope ? [scope] : branches.map((b) => b.code);
  return (
    <main className="grid">
      <Card title={days ? `Daily revenue · last ${days} days` : 'Daily revenue · last 30 days + 7-day forecast'} icon={CalendarClock} className="span8"
        right={(
          <div className="chips">
            {!scope && <button className={!branch ? 'chip on' : 'chip'} onClick={() => setBranch(null)}>All</button>}
            {codes.map((c) => (
              <button key={c} className={branch === c || scope ? 'chip on' : 'chip'} onClick={() => !scope && setBranch(branch === c ? null : c)}
                style={{ '--c': branchColor(c) }}><i />{c}</button>
            ))}
          </div>
        )}>
        <RevenueTrend trends={trends} selected={scope || branch} />
        {!days && <p className="note">Forecast = average of the same weekday over the last 4 weeks (seasonal-naive baseline, <code>v_forecast_7d</code>).</p>}
      </Card>
      <Card title={`${days || 30}-day revenue by branch`} icon={Store} className="span4" right={!scope && <span className="muted small">click to focus</span>}>
        <BranchTotals trends={trends} selected={scope || branch} onSelect={(c) => !scope && setBranch(c)} />
      </Card>
      <Card title={`When ${scope || 'the chain'} is busiest · revenue by weekday × hour (last ${days ? `${days} days` : '4 weeks'})`} icon={BarChart3} className="span12">
        <Heatmap trends={trends} />
      </Card>
    </main>
  );
}
