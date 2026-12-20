import { useEffect, useRef, useState } from 'react';
import { demoSnapshot, demoTrends } from './demo';

const forceDemo = new URLSearchParams(window.location.search).has('demo');

/**
 * Live snapshot over Server-Sent Events, with a polling fallback and a demo
 * feed when the backend cannot be reached at all.
 * Returns { data, status, history } where status is live | reconnecting | demo.
 */
export function useLiveSnapshot() {
  const [data, setData] = useState(null);
  const [status, setStatus] = useState(forceDemo ? 'demo' : 'connecting');
  const history = useRef([]); // rolling KPI history for sparklines

  useEffect(() => {
    let es;
    let demoTimer;
    let failures = 0;
    let gotReal = false;

    const push = (snap) => {
      const t = snap.today || {};
      history.current = [...history.current.slice(-59), {
        revenue: t.revenue ?? 0, orders: t.orders ?? 0, avg_ticket: t.avg_ticket ?? 0,
        latency: snap.pipeline?.avg_latency_ms ?? 0, alerts: Object.values(snap.alert_counts || {}).reduce((a, b) => a + b, 0),
      }];
      setData(snap);
    };

    const startDemo = () => {
      if (demoTimer) return;
      setStatus('demo');
      push(demoSnapshot());
      demoTimer = setInterval(() => push(demoSnapshot()), 2000);
    };

    if (forceDemo) { startDemo(); return () => clearInterval(demoTimer); }

    fetch('/api/snapshot')
      .then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then((snap) => { gotReal = true; push(snap); setStatus('live'); })
      .catch(() => {});

    es = new EventSource('/api/stream');
    es.onmessage = (e) => {
      gotReal = true; failures = 0;
      if (demoTimer) { clearInterval(demoTimer); demoTimer = null; }
      setStatus('live');
      push(JSON.parse(e.data));
    };
    es.onerror = () => {
      failures += 1;
      if (!gotReal && failures >= 2) { es.close(); startDemo(); } else setStatus('reconnecting');
    };
    // If nothing arrives in 4 s, assume no backend and show the demo feed.
    const guard = setTimeout(() => { if (!gotReal) { es.close(); startDemo(); } }, 4000);

    return () => { es?.close(); clearInterval(demoTimer); clearTimeout(guard); };
  }, []);

  return { data, status, history: history.current };
}

export function useTrends(demo) {
  const [trends, setTrends] = useState(null);
  useEffect(() => {
    if (demo) { setTrends(demoTrends()); return undefined; }
    let alive = true;
    const load = () => fetch('/api/trends')
      .then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then((t) => alive && setTrends(t))
      .catch(() => alive && setTrends(demoTrends()));
    load();
    const id = setInterval(load, 60000);
    return () => { alive = false; clearInterval(id); };
  }, [demo]);
  return trends;
}

export const usd = (x, digits = 2) => (x == null ? '–' : '$' + Number(x).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits }));
export const int = (x) => (x == null ? '–' : Number(x).toLocaleString('en-US'));
export const compact = (x) => (x == null ? '–' : Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 }).format(x));
