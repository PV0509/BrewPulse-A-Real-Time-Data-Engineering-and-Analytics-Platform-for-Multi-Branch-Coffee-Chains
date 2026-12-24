import { useEffect, useMemo, useState } from 'react';
import { CalendarClock, ExternalLink, FileText, Printer, RefreshCw, Siren } from 'lucide-react';
import { api, usd } from './api';
import { Card, branchColor } from './components';
import { demoReports } from './demo';

const urlOf = (r) => r.url || `/reports/${r.date}/${r.scope}.html`;
const dayLabel = (d) => new Date(`${d}T12:00:00`).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' });

export default function Reports({ user, demo }) {
  const [list, setList] = useState(null);
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');

  const load = async () => {
    try {
      const r = demo ? demoReports(user) : await api('/api/reports');
      setList(r);
      setOpen((cur) => (cur && r.find((x) => x.date === cur.date && x.scope === cur.scope)) || r[0] || null);
    } catch (e) { setMsg(e.message); setList([]); }
  };
  useEffect(() => { load(); }, [demo]); // eslint-disable-line react-hooks/exhaustive-deps

  const byDay = useMemo(() => {
    const m = new Map();
    (list || []).forEach((r) => { if (!m.has(r.date)) m.set(r.date, []); m.get(r.date).push(r); });
    return [...m.entries()];
  }, [list]);

  const runNow = async () => {
    setBusy(true); setMsg('');
    try {
      if (!demo) await api('/api/reports/run', { method: 'POST' });
      setMsg(demo ? 'Demo mode: reports are pre-made samples.' : 'Today\'s report is ready.');
      await load();
    } catch (e) { setMsg(e.message); } finally { setBusy(false); }
  };

  const print = () => document.getElementById('report-frame')?.contentWindow?.print();

  return (
    <main className="grid reports-page">
      <Card title="Daily reports" icon={CalendarClock} className="span4 report-list-card"
        right={<button className="btn primary" onClick={runNow} disabled={busy}><RefreshCw size={14} className={busy ? 'spin' : ''} /> {busy ? 'Building…' : 'Build today now'}</button>}>
        <p className="note lead">Built automatically every evening at <b>21:00</b>. {user.permissions.includes('all_branches') ? 'You see the chain report and every branch.' : `You see ${user.branch_code}'s reports.`}</p>
        {msg && <div className="form-info">{msg}</div>}
        {!list ? <div className="skeleton" style={{ height: 260 }} /> : !list.length ? (
          <div className="empty">No reports yet. The first one appears tonight at 21:00, or press “Build today now”.</div>
        ) : (
          <div className="rlist">
            {byDay.map(([day, items]) => (
              <div key={day} className="rday">
                <div className="rday-title">{dayLabel(day)}</div>
                {items.map((r) => {
                  const active = open && open.date === r.date && open.scope === r.scope;
                  const ch = r.change_vs_last_week;
                  return (
                    <button key={r.scope} className={`ritem ${active ? 'on' : ''}`} onClick={() => setOpen(r)}>
                      <span className="rbadge" style={{ '--c': r.scope === 'CHAIN' ? 'var(--accent)' : branchColor(r.scope) }}>
                        {r.scope === 'CHAIN' ? 'ALL' : r.scope}
                      </span>
                      <span className="rbody">
                        <b>{r.scope === 'CHAIN' ? 'Whole chain' : r.scope_name}</b>
                        <small>{usd(r.revenue, 0)} · {r.orders.toLocaleString('en-US')} orders</small>
                      </span>
                      <span className="rside">
                        {ch != null && <span className={`delta ${ch >= 0 ? 'up' : 'down'}`}>{ch >= 0 ? '▲' : '▼'} {Math.abs(ch)}%</span>}
                        {r.high_alerts > 0 && <span className="ralert"><Siren size={11} /> {r.high_alerts}</span>}
                      </span>
                    </button>
                  );
                })}
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card title={open ? `${open.scope === 'CHAIN' ? 'Whole chain' : open.scope_name} · ${dayLabel(open.date)}` : 'Report'} icon={FileText} className="span8 report-view-card"
        right={open && (
          <div className="filters">
            <button className="btn ghost" onClick={print}><Printer size={14} /> Print / PDF</button>
            <a className="btn ghost" href={urlOf(open)} target="_blank" rel="noreferrer"><ExternalLink size={14} /> Open</a>
          </div>
        )}>
        {open ? <iframe id="report-frame" key={urlOf(open) + open.date} title="Daily report" src={urlOf(open)} className="report-frame" />
          : <div className="empty">Pick a report on the left.</div>}
      </Card>
    </main>
  );
}
