import { useEffect, useState } from 'react';
import {
  Activity, AlertOctagon, BarChart3, Boxes, CalendarClock, Coffee, DollarSign, ExternalLink,
  Gauge, Receipt, Siren, Store, Timer, Undo2,
} from 'lucide-react';
import { int, usd, useLiveSnapshot, useTrends } from './api';
import {
  AlertFeed, BranchLeaderboard, BranchTotals, Card, Heatmap, InventoryWatch, Kpi, OrdersPerMinute,
  PipelineFlow, RevenueTrend, Tag, TopProducts, branchColor,
} from './components';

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

export default function App() {
  const { data, status, history } = useLiveSnapshot();
  const [tab, setTab] = useState(new URLSearchParams(window.location.search).get('tab') === 'trends' ? 'trends' : 'live');
  const [branch, setBranch] = useState(null);
  const trends = useTrends(status === 'demo');
  const [label, tone] = STATUS[status] || STATUS.connecting;
  const t = data?.today || {};
  const ac = data?.alert_counts || {};
  const p = data?.pipeline || {};

  return (
    <div className="app">
      <header className="top">
        <div className="brand">
          <div className="logo"><Coffee size={20} strokeWidth={2.4} /></div>
          <div>
            <h1>Brew<span>Pulse</span></h1>
            <div className="muted small">Live operations · 6 branches</div>
          </div>
        </div>
        <nav className="tabs">
          <button className={tab === 'live' ? 'on' : ''} onClick={() => setTab('live')}><Activity size={15} /> Live floor</button>
          <button className={tab === 'trends' ? 'on' : ''} onClick={() => setTab('trends')}><BarChart3 size={15} /> Trends &amp; forecast</button>
        </nav>
        <div className="top-right">
          <div className={`status ${tone}`}><span className="beacon" />{label}</div>
          <Clock />
        </div>
      </header>

      {status === 'demo' && (
        <div className="banner">
          Showing simulated data because the API isn't reachable. Run <code>docker compose up -d</code> and reload for the real pipeline.
        </div>
      )}

      {!data ? (
        <main className="grid"><div className="loading"><div className="cup" />Brewing the first snapshot…</div></main>
      ) : tab === 'live' ? (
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
            right={<span className="legend"><i style={{ background: 'var(--accent)' }} />orders <i style={{ background: '#4fb3a9' }} />revenue <i className="dash" />30-min avg</span>}>
            <OrdersPerMinute points={data.per_minute} />
          </Card>
          <Card title="Top sellers · last hour" icon={Coffee} className="span4">
            <TopProducts rows={data.top_products} />
          </Card>

          <Card title="Branch leaderboard · today" icon={Store} className="span7">
            <BranchLeaderboard rows={data.branches} />
          </Card>
          <Card title="Anomaly feed" icon={AlertOctagon} className="span5"
            right={<span className="muted small">{data.alerts?.length || 0} latest</span>}>
            <AlertFeed alerts={data.alerts} />
          </Card>

          <Card title="Inventory watch · stock-out risk" icon={Boxes} className="span6">
            <InventoryWatch rows={data.stock} />
          </Card>
          <Card title="Data pipeline health" icon={Gauge} className="span6">
            <PipelineFlow pipeline={p} recon={data.recon} batch={data.batch} />
          </Card>
        </main>
      ) : (
        <main className="grid">
          <Card title="Daily revenue · last 30 days + 7-day forecast" icon={CalendarClock} className="span8"
            right={(
              <div className="chips">
                <button className={!branch ? 'chip on' : 'chip'} onClick={() => setBranch(null)}>All</button>
                {Object.keys({ BKK1: 1, RVF: 1, TTP: 1, SRP: 1, BTB: 1, KPT: 1 }).map((c) => (
                  <button key={c} className={branch === c ? 'chip on' : 'chip'} onClick={() => setBranch(branch === c ? null : c)}
                    style={{ '--c': branchColor(c) }}><i />{c}</button>
                ))}
              </div>
            )}>
            <RevenueTrend trends={trends} selected={branch} />
            <p className="note">Forecast = average of the same weekday over the last 4 weeks (seasonal-naive baseline, <code>v_forecast_7d</code>).</p>
          </Card>
          <Card title="30-day revenue by branch" icon={Store} className="span4" right={<span className="muted small">click to focus</span>}>
            <BranchTotals trends={trends} selected={branch} onSelect={setBranch} />
          </Card>
          <Card title="When the chain is busiest · revenue by weekday × hour (last 4 weeks)" icon={BarChart3} className="span12">
            <Heatmap trends={trends} />
          </Card>
        </main>
      )}

      <footer className="foot">
        <span>PostgreSQL → Debezium → Kafka → ClickHouse · batch CSV → clean → SCD2 → ClickHouse</span>
        <span className="links">
          <a href="http://localhost:3030" target="_blank" rel="noreferrer">Metabase <ExternalLink size={12} /></a>
          <a href="http://localhost:18080" target="_blank" rel="noreferrer">Kafka UI <ExternalLink size={12} /></a>
          <span className="muted">DS-G2 · Data Engineering final project</span>
        </span>
      </footer>
    </div>
  );
}
