import { useEffect, useMemo, useState } from 'react';
import { Banknote, Check, Coffee, CreditCard, Minus, Plus, QrCode, ShoppingBag, Trash2 } from 'lucide-react';
import { api, usd } from './api';
import { Card } from './components';
import { demoMenu, demoPlaceOrder } from './demo';

const PAYMENTS = [
  { id: 'cash', label: 'Cash', icon: Banknote },
  { id: 'aba_qr', label: 'QR', icon: QrCode },
];
const MAX_QTY = 50;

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
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };

  return (
    <main className="grid">
      <Card title="Tap what the customer ordered" icon={Coffee} className="span8"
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
                <b>{p.name}</b>
                <small>{p.category} · {p.size}</small>
                <span className="menu-price">{usd(p.price)}</span>
              </button>
            ))}
          </div>
        )}
      </Card>

      <Card title={branch ? `Order · ${branch}` : 'Order'} icon={ShoppingBag} className="span4"
        right={count > 0 && <button className="icon-btn" onClick={clear} title="Clear order" aria-label="Clear order"><Trash2 size={15} /></button>}>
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
    </main>
  );
}
