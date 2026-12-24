import { useCallback, useEffect, useMemo, useState } from 'react';
import { Banknote, Check, Coffee, CreditCard, Minus, Plus, QrCode, Trash2 } from 'lucide-react';
import { api, int, usd } from './api';
import { Card } from './components';
import { demoBestSellers, demoMenu, demoMySales, demoPlaceOrder } from './demo';
import { photoOf } from './photos';

const PAYMENTS = [
  { id: 'cash', label: 'Cash', icon: Banknote },
  { id: 'aba_qr', label: 'QR', icon: QrCode },
];
const MAX_QTY = 50;

function Photo({ name, className }) {
  const src = photoOf(name);
  return <span className={`photo ${className}`}>{src ? <img src={src} alt="" /> : <Coffee size={22} />}</span>;
}

/** View only: orders are counted as they are placed, so nobody types in a daily total. */
function MySales({ sales, error }) {
  return (
    <Card title="My sales today" right={sales && <span className="muted small">{int(sales.orders)} order{sales.orders === 1 ? '' : 's'}</span>}>
      {error && <div className="form-error">{error}</div>}
      {sales && (
        <>
          <div className="mysales">
            <div className="cash"><span>Cash</span><b>{usd(sales.cash)}</b></div>
            <div><span>QR</span><b>{usd(sales.qr)}</b></div>
            {sales.other > 0 && <div><span>Card / delivery</span><b>{usd(sales.other)}</b></div>}
            <div className="total"><span>Total</span><b>{usd(sales.total)}</b></div>
          </div>
          {sales.items.length > 0 && <ul className="sold">{sales.items.map((i) => <li key={i.name}>{i.name} <b>× {int(i.qty)}</b></li>)}</ul>}
          <p className="note">{sales.orders ? 'Cash is what your orders should have put in the drawer. Refunded orders are not counted.' : 'Your orders are added up here as you place them.'}</p>
        </>
      )}
    </Card>
  );
}

function BestSellers({ rows }) {
  return (
    <Card title="Best-selling drinks this month">
      {!rows.length ? <div className="empty">No drinks sold yet this month.</div> : (
        <ol className="best">{rows.map((r) => <li key={r.name}><Photo name={r.name} className="cart-photo" /><span>{r.name}</span><b>{int(r.qty)} cups</b></li>)}</ol>
      )}
    </Card>
  );
}

/** The counter screen: tap drinks, choose cash or QR, place the order. */
export default function Pos({ user, branch, onBranch, demo }) {
  const [menu, setMenu] = useState(null);
  const [category, setCategory] = useState('');
  const [cart, setCart] = useState({}); // product id -> quantity
  const [payment, setPayment] = useState('');
  const [card, setCard] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);

  useEffect(() => {
    if (demo) { setMenu(demoMenu()); return; }
    api('/api/menu').then(setMenu).catch((e) => { setError(e.message); setMenu([]); });
  }, [demo]);

  // The super admin does not work a till, so has no drawer to check.
  const sells = !user.permissions.includes('all_branches');
  const [sales, setSales] = useState(null);
  const [salesError, setSalesError] = useState('');
  const loadSales = useCallback(async () => {
    if (!sells) return;
    try { setSales(demo ? demoMySales(user) : await api('/api/me/sales')); setSalesError(''); } catch (e) { setSalesError(e.message); }
  }, [demo, sells, user]);
  useEffect(() => { loadSales(); const id = setInterval(loadSales, 30000); return () => clearInterval(id); }, [loadSales]); // a refund may be approved meanwhile

  const [best, setBest] = useState(null);
  useEffect(() => {
    if (demo) { setBest(demoBestSellers(branch)); return undefined; }
    let alive = true;
    const load = () => api(`/api/best-sellers${branch ? `?branch=${branch}` : ''}`).then((r) => alive && setBest(r)).catch(() => {}); // a nicety: never in the way of an order
    load();
    const id = setInterval(load, 300000);
    return () => { alive = false; clearInterval(id); };
  }, [branch, demo]);

  const categories = useMemo(() => [...new Set((menu || []).map((p) => p.category))], [menu]);
  const lines = (menu || []).filter((p) => cart[p.id]).map((p) => ({ ...p, qty: cart[p.id] }));
  const total = lines.reduce((a, l) => a + Math.round(l.price * 100) * l.qty, 0) / 100;
  const count = lines.reduce((a, l) => a + l.qty, 0);

  const change = (id, by) => {
    setDone(null);
    setCart((c) => ({ ...c, [id]: Math.min(MAX_QTY, Math.max(0, (c[id] || 0) + by)) }));
  };
  const clear = () => { setCart({}); setPayment(''); setCard(''); setError(''); };

  const place = async () => {
    setBusy(true); setError('');
    const body = { branch, payment, loyalty_card: card.trim(), items: lines.map((l) => ({ product_id: l.id, quantity: l.qty })) };
    try {
      const r = demo ? demoPlaceOrder(body, user) : await api('/api/orders', { method: 'POST', body });
      clear();
      setDone(r);
      loadSales();
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };

  return (
    <main className="grid">
      <Card title="Tap what the customer ordered" className="span8"
        right={(
          <div className="chips">
            <button className={!category ? 'chip on' : 'chip'} onClick={() => setCategory('')}>All</button>
            {categories.map((c) => (
              <button key={c} className={category === c ? 'chip on' : 'chip'} onClick={() => setCategory(c)}>{c}</button>
            ))}
          </div>
        )}>
        {!menu ? <div className="skeleton" style={{ height: 360 }} /> : (
          <div className="menu">
            {menu.filter((p) => !category || p.category === category).map((p) => (
              <button key={p.id} className={`menu-item ${cart[p.id] ? 'on' : ''}`} onClick={() => change(p.id, 1)}>
                {cart[p.id] > 0 && <span className="menu-qty">{cart[p.id]}</span>}
                <Photo name={p.name} className="menu-photo" />
                <span className="menu-text">
                  <b>{p.name}</b>
                  <small>{p.category} · {p.size}</small>
                  <span className="menu-foot"><span className="menu-price">{usd(p.price)}</span><span className="menu-add"><Plus size={18} strokeWidth={2.6} /></span></span>
                </span>
              </button>
            ))}
          </div>
        )}
      </Card>

      <div className="span4 side pos-order">
      <Card title={branch ? `Order · ${branch}` : 'Order'}
        right={count > 0 && <button className="btn sm danger-soft" onClick={clear}><Trash2 size={14} /> Clear</button>}>
        {user.permissions.includes('all_branches') && (
          <label className="field">
            <span>Branch</span>
            <select value={branch || ''} onChange={(e) => onBranch(e.target.value || null)}>
              <option value="">Choose a branch</option>
              {user.branches.map((b) => <option key={b.code} value={b.code}>{b.code} · {b.name}</option>)}
            </select>
          </label>
        )}
        {done && (
          <div className="pos-done">
            <Check size={18} />
            <span><b>{done.order_number}</b><small>{usd(done.total_amount)} paid by {done.payment_method === 'cash' ? 'cash' : 'QR'}</small></span>
          </div>
        )}
        {!lines.length ? <div className="empty">Nothing added yet. Tap a drink to start.</div> : (
          <ul className="cart">
            {lines.map((l) => (
              <li key={l.id}>
                <Photo name={l.name} className="cart-photo" />
                <span className="cart-name"><b>{l.name}</b><small>{usd(l.price)} each</small></span>
                <span className="stepper">
                  <button className="icon-btn" onClick={() => change(l.id, -1)} aria-label={`One less ${l.name}`}><Minus size={14} /></button>
                  <b>{l.qty}</b>
                  <button className="icon-btn" onClick={() => change(l.id, 1)} disabled={l.qty >= MAX_QTY} aria-label={`One more ${l.name}`}><Plus size={14} /></button>
                </span>
                <b className="cart-total">{usd(l.price * l.qty)}</b>
              </li>
            ))}
          </ul>
        )}

        <label className="field">
          <span>Loyalty card (leave empty for a walk-in customer)</span>
          <div className="input"><CreditCard size={15} /><input value={card} onChange={(e) => setCard(e.target.value)} placeholder="e.g. BP000123" /></div>
        </label>

        <div className="field">
          <span>How is the customer paying?</span>
          <div className="pay">
            {PAYMENTS.map(({ id, label, icon: Icon }) => (
              <button key={id} className={payment === id ? 'on' : ''} aria-pressed={payment === id} onClick={() => setPayment(id)}>
                <Icon size={22} />{label}
              </button>
            ))}
          </div>
        </div>
        {error && <div className="form-error">{error}</div>}
        <div className="pos-sum"><span>Total{count > 0 && ` · ${count} item${count === 1 ? '' : 's'}`}</span><b>{usd(total)}</b></div>
        <button className="btn primary wide" disabled={busy || !branch || !lines.length || !payment} onClick={place}>
          {busy ? 'Saving…' : !branch ? 'Choose a branch' : !lines.length ? 'Add an item' : !payment ? 'Choose Cash or QR' : `Place order · ${usd(total)}`}
        </button>
      </Card>
      {sells && <MySales sales={sales} error={salesError} />}
      {best && <BestSellers rows={best} />}
      </div>
    </main>
  );
}
