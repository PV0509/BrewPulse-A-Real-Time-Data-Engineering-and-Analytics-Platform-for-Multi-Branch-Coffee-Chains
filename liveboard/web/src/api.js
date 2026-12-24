import { useCallback, useEffect, useRef, useState } from 'react';
import { DEMO_USERS, demoSnapshot, demoTrends } from './demo';

export const forceDemo = new URLSearchParams(window.location.search).has('demo');

const SIGNED_OUT = 'brewpulse:signed-out';

/** fetch() for the BrewPulse API: JSON in/out, the CSRF header, readable errors. */
export async function api(path, { method = 'GET', body } = {}) {
  const res = await fetch(path, {
    method,
    credentials: 'same-origin',
    headers: { 'X-BrewPulse': '1', ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  let data = null;
  try { data = await res.json(); } catch { /* not JSON */ }
  if (!res.ok) {
    const err = new Error(data?.error || data?.detail || `Request failed (${res.status})`);
    err.status = res.status;
    // At sign-in a 401 is a wrong password; anywhere else the session has ended.
    if (res.status === 401 && path !== '/api/login') window.dispatchEvent(new Event(SIGNED_OUT));
    err.offline = data == null; // no JSON at all: the API is not there (e.g. Vite without Docker)
    throw err;
  }
  return data;
}

/**
 * Who is logged in. status: loading | anon | user. `demo` is true when there is no
 * backend (or ?demo): logins are then simulated in the browser.
 */
export function useSession() {
  const [state, setState] = useState({ status: 'loading', user: null, demo: forceDemo });

  useEffect(() => {
    if (forceDemo) {
      // ?demo&as=manager.rvf signs straight in as that demo account (handy for screenshots).
      const as = new URLSearchParams(window.location.search).get('as');
      const user = as && DEMO_USERS.find((u) => u.username === as);
      setState({ status: user ? 'user' : 'anon', user: user || null, demo: true });
      return;
    }
    api('/api/me')
      .then((user) => setState({ status: 'user', user, demo: false }))
      .catch((e) => setState({ status: 'anon', user: null, demo: e.status !== 401 }));
  }, []);

  // Every tab shares one sign-in, so another tab may have signed out or changed account.
  const signedIn = state.status === 'user' && !state.demo;
  useEffect(() => {
    if (!signedIn) return undefined;
    const ended = () => setState((s) => (s.status === 'user' ? { ...s, status: 'anon', user: null, notice: "You've been signed out. Please sign in again." } : s));
    const check = () => {
      if (document.visibilityState !== 'visible') return;
      api('/api/me').then((user) => setState((s) => (s.user && s.user.id !== user.id ? { ...s, user } : s))).catch(() => {}); // a 401 raises SIGNED_OUT
    };
    window.addEventListener(SIGNED_OUT, ended);
    window.addEventListener('focus', check);
    document.addEventListener('visibilitychange', check);
    return () => {
      window.removeEventListener(SIGNED_OUT, ended);
      window.removeEventListener('focus', check);
      document.removeEventListener('visibilitychange', check);
    };
  }, [signedIn]);

  const login = useCallback(async (username, password) => {
    if (state.demo) {
      const user = DEMO_USERS.find((u) => u.username === username.trim().toLowerCase() && !u.off);
      if (!user) throw new Error('Wrong username or password');
      setState({ status: 'user', user, demo: true });
      return;
    }
    const user = await api('/api/login', { method: 'POST', body: { username, password } });
    setState({ status: 'user', user, demo: false });
  }, [state.demo]);

  const logout = useCallback(async () => {
    if (!state.demo) await api('/api/logout', { method: 'POST' }).catch(() => {});
    setState((s) => ({ ...s, status: 'anon', user: null, notice: '' }));
  }, [state.demo]);

  // Reload the user, e.g. after adding a branch, so the branch picker knows about it.
  const refresh = useCallback(async () => {
    if (state.demo) { setState((s) => ({ ...s, user: { ...s.user, branches: [...s.user.branches] } })); return; }
    const user = await api('/api/me').catch(() => null);
    if (user) setState((s) => ({ ...s, user }));
  }, [state.demo]);

  return { ...state, login, logout, refresh };
}

/**
 * Live snapshot over Server-Sent Events for one branch (or the whole chain), with a demo
 * feed when there is no backend. Returns { data, status, history }.
 */
export function useLiveSnapshot(branch, demo) {
  const [data, setData] = useState(null);
  const [status, setStatus] = useState(demo ? 'demo' : 'connecting');
  const history = useRef([]); // rolling KPI history for sparklines

  useEffect(() => {
    let es;
    let demoTimer;
    let gotReal = false;
    history.current = [];
    setData(null);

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
      push(demoSnapshot(branch));
      demoTimer = setInterval(() => push(demoSnapshot(branch)), 2000);
    };

    if (demo) { startDemo(); return () => clearInterval(demoTimer); }

    const qs = branch ? `?branch=${encodeURIComponent(branch)}` : '';
    es = new EventSource(`/api/stream${qs}`);
    es.onmessage = (e) => {
      gotReal = true;
      setStatus('live');
      push(JSON.parse(e.data));
    };
    es.onerror = () => setStatus(gotReal ? 'reconnecting' : 'connecting');
    return () => { es?.close(); clearInterval(demoTimer); };
  }, [branch, demo]);

  return { data, status, history: history.current };
}

export function useTrends(branch, demo, days) {
  const [trends, setTrends] = useState(null);
  useEffect(() => {
    setTrends(null);
    if (demo) { setTrends(demoTrends(branch, days)); return undefined; }
    let alive = true;
    const qs = branch ? `?branch=${encodeURIComponent(branch)}` : '';
    const load = () => api(`/api/trends${qs}`).then((t) => alive && setTrends(t)).catch(() => {});
    load();
    const id = setInterval(load, 60000);
    return () => { alive = false; clearInterval(id); };
  }, [branch, demo, days]);
  return trends;
}

export const usd = (x, digits = 2) => (x == null ? '–' : '$' + Number(x).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits }));
export const int = (x) => (x == null ? '–' : Number(x).toLocaleString('en-US', { maximumFractionDigits: 0 }));
export const compact = (x) => (x == null ? '–' : Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 }).format(x));
