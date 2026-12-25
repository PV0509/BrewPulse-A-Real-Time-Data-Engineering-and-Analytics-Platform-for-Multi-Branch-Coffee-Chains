import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Banknote, Check, Coffee, Minus, Plus, QrCode } from 'lucide-react';
import { photoOf } from './photos';
import './styles.css';
import './mini.css';

/* The order page inside Telegram. It is built apart from the website (vite build --mode mini) and
   talks only to telegram_bot/miniapp.py, which knows the seller from Telegram's signature. */
const tg = window.Telegram?.WebApp;
const MAX_QTY = 50;
const PAYMENTS = [{ id: 'cash', label: 'Cash', icon: Banknote }, { id: 'aba_qr', label: 'QR', icon: QrCode }];
const usd = (x) => `$${Number(x).toFixed(2)}`;

async function api(path, body) {
  let res;
  try {
    res = await fetch(path, {
      method: body ? 'POST' : 'GET',
      headers: { 'X-Telegram-Init': tg?.initData || '', ...(body ? { 'Content-Type': 'application/json' } : {}) },
      body: body && JSON.stringify(body),
    });
  } catch { throw new Error('No connection. Try again; it will not be ordered twice.'); }
  const data = await res.json().catch(() => null);
  if (!res.ok || !data) throw new Error(typeof data?.detail === 'string' ? data.detail : 'Something went wrong. Please try again.');
  return data;
}

function Photo({ name, className }) {
  const src = photoOf(name);
  return <span className={`photo ${className}`}>{src ? <img src={src} alt="" /> : <Coffee size={22} />}</span>;
}

function Stepper({ item, qty, onChange }) {
  return (
    <span className="stepper">
      <button className="icon-btn" onClick={() => onChange(item.id, -1)} aria-label={`One less ${item.name}`}><Minus size={16} /></button>
      <b>{qty}</b>
      <button className="icon-btn" disabled={qty >= MAX_QTY} onClick={() => onChange(item.id, 1)} aria-label={`One more ${item.name}`}><Plus size={16} /></button>
    </span>
  );
}

function Mini() {
  const [shop, setShop] = useState(null); // { name, branch, menu }
  const [category, setCategory] = useState('');
  const [cart, setCart] = useState({}); // product id -> quantity
  const [review, setReview] = useState(false);
  const [payment, setPayment] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);
  const requestId = useRef(crypto.randomUUID()); // the same until the order is placed, so a retry cannot double it

  useEffect(() => { api('/api/menu').then(setShop).catch((e) => setError(e.message)); }, []);
  useEffect(() => {
    window.scrollTo(0, 0);
    if (!review || !tg?.BackButton) return undefined;
    const back = () => setReview(false);
    tg.BackButton.onClick(back); tg.BackButton.show();
    return () => { tg.BackButton.offClick(back); tg.BackButton.hide(); };
  }, [review, done]);

  const menu = shop?.menu || [];
  const categories = useMemo(() => [...new Set(menu.map((p) => p.category))], [menu]);
  const lines = menu.filter((p) => cart[p.id]);
  const count = lines.reduce((a, p) => a + cart[p.id], 0);
  const total = lines.reduce((a, p) => a + Math.round(p.price * 100) * cart[p.id], 0) / 100;

  const change = (id, by) => {
    tg?.HapticFeedback?.selectionChanged();
    setError('');
    setCart((c) => ({ ...c, [id]: Math.min(MAX_QTY, Math.max(0, (c[id] || 0) + by)) }));
  };
  const place = async () => {
    setBusy(true); setError('');
    try {
      const r = await api('/api/orders', {
        request_id: requestId.current, payment, items: lines.map((p) => ({ product_id: p.id, quantity: cart[p.id] })),
      });
      requestId.current = crypto.randomUUID();
      tg?.HapticFeedback?.notificationOccurred('success');
      setDone(r); setCart({}); setPayment(''); setReview(false);
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };

  if (!shop) return <main className="mini-center">{error ? <div className="form-error">{error}</div> : <p className="muted">Loading the menu…</p>}</main>;

  if (done) {
    return (
      <main className="mini-center">
        <span className="mini-tick"><Check size={40} /></span>
        <h1>Order placed</h1>
        <p className="muted">{done.order_number}</p>
        <p className="mini-paid">{usd(done.total_amount)} <small>paid by {done.payment_method === 'cash' ? 'cash' : 'QR'}</small></p>
        <button className="btn primary wide" onClick={() => setDone(null)}>New order</button>
        <button className="btn wide" onClick={() => tg?.close()}>Close</button>
      </main>
    );
  }

  if (review) {
    return (
      <main className="mini">
        <h1>Check the order</h1>
        {!lines.length && <p className="muted">Nothing in this order.</p>}
        <ul className="cart">
          {lines.map((p) => (
            <li key={p.id}>
              <Photo name={p.name} className="cart-photo" />
              <span className="cart-name"><b>{p.name}</b><small>{usd(p.price * cart[p.id])}</small></span>
              <Stepper item={p} qty={cart[p.id]} onChange={change} />
            </li>
          ))}
        </ul>
        <button className="btn wide" onClick={() => setReview(false)}><Plus size={18} /> Add something else</button>
        <h2>How is the customer paying?</h2>
        <div className="pay">
          {PAYMENTS.map(({ id, label, icon: Icon }) => (
            <button key={id} className={payment === id ? 'on' : ''} aria-pressed={payment === id} onClick={() => setPayment(id)}><Icon size={22} />{label}</button>
          ))}
        </div>
        <div className="mini-bar">
          {error && <div className="form-error">{error}</div>}
          <button className="btn primary wide" disabled={busy || !lines.length || !payment} onClick={place}>
            {busy ? 'Saving…' : !lines.length ? 'Add an item' : !payment ? 'Choose Cash or QR' : `Place order · ${usd(total)}`}
          </button>
        </div>
      </main>
    );
  }

  return (
    <main className="mini">
      <h1>New order</h1>
      <p className="muted">{shop.name} · {shop.branch}</p>
      <div className="chips mini-chips">
        {['', ...categories].map((c) => <button key={c} className={category === c ? 'chip on' : 'chip'} onClick={() => setCategory(c)}>{c || 'All'}</button>)}
      </div>
      <div className="menu">
        {menu.filter((p) => !category || p.category === category).map((p) => (
          <button key={p.id} className={`menu-item ${cart[p.id] ? 'on' : ''}`} onClick={() => change(p.id, 1)}>
            {cart[p.id] > 0 && <span className="menu-qty">{cart[p.id]}</span>}
            <Photo name={p.name} className="menu-photo" />
            <span className="menu-text">
              <b>{p.name}</b><small>{p.size}</small>
              <span className="menu-foot"><span className="menu-price">{usd(p.price)}</span><span className="menu-add"><Plus size={18} strokeWidth={2.6} /></span></span>
            </span>
          </button>
        ))}
      </div>
      {count > 0 && (
        <div className="mini-bar">
          <button className="btn primary wide" onClick={() => setReview(true)}>View order · {count} item{count === 1 ? '' : 's'} · {usd(total)}</button>
        </div>
      )}
    </main>
  );
}

tg?.ready();
tg?.expand();
if (tg?.isVersionAtLeast?.('6.1')) { tg.setHeaderColor('#f3f1f8'); tg.setBackgroundColor('#f3f1f8'); }
createRoot(document.getElementById('root')).render(<Mini />);
