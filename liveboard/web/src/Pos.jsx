import { useCallback, useEffect, useMemo, useState } from 'react';
import { Banknote, CalendarDays, Check, ChevronLeft, ChevronRight, Coffee, CreditCard, Minus, Plus, QrCode, ReceiptText, Trash2 } from 'lucide-react';
import { api, int, usd } from './api';
import { Card } from './components';
import { demoBestSellers, demoMenu, demoMySales, demoPlaceOrder } from './demo';
import { Dialog } from './Form';
import { Shop } from './LoginArt';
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

/** One click shows the whole day. Orders are counted as they are placed, so nobody types in a daily total. */
function TodayBar({ user, sales, error, onOpen }) {
  const items = (sales?.items || []).reduce((a, i) => a + i.qty, 0);
  return (
    <section className="today card span12">
      <svg className="today-shop" viewBox="122 180 412 432" aria-hidden="true"><Shop /></svg>
      <div className="today-hello"><b>Hello, {user.full_name}!</b><small>Here is your day so far.</small></div>
      {error ? <div className="form-error">{error}</div> : (
        <div className="today-nums">
          <span><small>My sales today</small><b>{sales ? usd(sales.total) : '…'}</b></span>
          <span><small>Orders</small><b>{sales ? int(sales.orders) : '…'}</b></span>
          <span><small>Items sold</small><b>{sales ? int(items) : '…'}</b></span>
        </div>
      )}
      <div className="today-btns">
        <button className="btn" onClick={() => onOpen(shopDay(-1))}><CalendarDays size={18} /> Another day</button>
        <button className="btn primary" onClick={() => onOpen(shopDay())}><ReceiptText size={18} /> Today’s total</button>
      </div>
    </section>
  );
}

const FIRST_DAY = '2020-01-01';
const shopDay = (offset = 0) => new Date(Date.now() + offset * 86400000).toLocaleDateString('en-CA', { timeZone: 'Asia/Phnom_Penh' }); // YYYY-MM-DD
const moveDay = (day, by) => new Date(Date.parse(day) + by * 86400000).toISOString().slice(0, 10);

/** One day's own sales. Opens on the day that was clicked; any earlier day can be picked. */
function SalesDialog({ firstDay, user, demo, onClose }) {
  const [day, setDay] = useState(firstDay);
  const [typed, setTyped] = useState(firstDay); // what the date box holds, which is half a date while typing
  const [sales, setSales] = useState(null);
  const [error, setError] = useState('');
  const today = shopDay();
  useEffect(() => {
    let alive = true;
    setSales(null); setError('');
    (demo ? Promise.resolve(demoMySales(user, day)) : api(`/api/me/sales?day=${day}`))
      .then((r) => alive && setSales(r)).catch((e) => alive && setError(e.message));
    return () => { alive = false; };
  }, [day, demo, user]);
  const pick = (d) => { setTyped(d); if (d >= FIRST_DAY && d <= today) setDay(d); };
  const name = new Date(day).toLocaleDateString('en-GB', { timeZone: 'UTC', weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
  return (
    <Dialog title={day === today ? 'My total today' : 'My total'} intro={name} submitLabel="Done" cancel={false} onClose={onClose} onSubmit={onClose}>
      <div className="day-pick">
        <button type="button" className="icon-btn" onClick={() => pick(moveDay(day, -1))} aria-label="Day before"><ChevronLeft size={18} /></button>
        <input type="date" value={typed} min={FIRST_DAY} max={today} onChange={(e) => pick(e.target.value)} onBlur={() => setTyped(day)} aria-label="Choose a day" />
        <button type="button" className="icon-btn" onClick={() => pick(moveDay(day, 1))} disabled={day >= today} aria-label="Day after"><ChevronRight size={18} /></button>
        <button type="button" className="btn" onClick={() => pick(today)} disabled={day === today}>Today</button>
      </div>
      {error && <div className="form-error">{error}</div>}
      {!sales && !error && <div className="skeleton" style={{ height: 160, marginBottom: 16 }} />}
      {sales && (
        <>
          <div className="today-total"><b>{usd(sales.total)}</b><span>{int(sales.orders)} order{sales.orders === 1 ? '' : 's'}</span></div>
          <div className="mysales">
            <div className="cash"><span>{day === today ? 'Cash to count in the drawer' : 'Cash'}</span><b>{usd(sales.cash)}</b></div>
            <div><span>QR</span><b>{usd(sales.qr)}</b></div>
            {sales.other > 0 && <div><span>Card / delivery</span><b>{usd(sales.other)}</b></div>}
          </div>
          {sales.items.length > 0 && <ul className="sold">{sales.items.map((i) => <li key={i.name}>{i.name} <b>× {int(i.qty)}</b></li>)}</ul>}
          <p className="note">{sales.orders ? 'Refunded orders are not counted.' : day === today ? 'Nothing sold yet. Your orders are added up here as you place them.' : 'You sold nothing on this day.'}</p>
        </>
      )}
    </Dialog>
  );
}

/** The month's favourites, how many were sold today, and one tap to add another. */
function BestSellers({ rows, menu, branch, onAdd }) {
  const top = Math.max(1, ...rows.map((r) => r.qty));
  return (
    <Card title="Best-selling drinks" right={<span className="muted small">{branch || 'All branches'} · this month</span>}>
      {!rows.length ? <div className="empty">No drinks sold yet this month.</div> : (
        <ol className="best">
          {rows.map((r, i) => {
            const product = menu.find((p) => p.name === r.name);
            return (
              <li key={r.name}>
                <span className="best-n">{i + 1}</span>
                <Photo name={r.name} className="best-photo" />
                <span className="best-text">
                  <b>{r.name}</b>
                  <span className="meter"><i style={{ width: `${(r.qty / top) * 100}%` }} /></span>
                  <small>{int(r.qty)} cups</small>
                </span>
                <span className="best-today"><b>{int(r.today)}</b><small>today</small></span>
                {product && <button className="menu-add" onClick={() => onAdd(product.id)} aria-label={`Add ${r.name} to the order`}><Plus size={18} strokeWidth={2.6} /></button>}
              </li>
            );
          })}
        </ol>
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
  const [openDay, setOpenDay] = useState(null);
  const loadSales = useCallback(async () => {
    if (!sells) return;
    try { setSales(demo ? demoMySales(user) : await api('/api/me/sales')); setSalesError(''); } catch (e) { setSalesError(e.message); }
  }, [demo, sells, user]);
  useEffect(() => { loadSales(); const id = setInterval(loadSales, 30000); return () => clearInterval(id); }, [loadSales]); // a refund may be approved meanwhile

  const [best, setBest] = useState(null);
  const [placed, setPlaced] = useState(0); // counts orders, so the card refreshes after each one
  useEffect(() => {
    if (demo) { setBest(demoBestSellers(branch)); return undefined; }
    let alive = true;
    const load = () => api(`/api/best-sellers${branch ? `?branch=${branch}` : ''}`).then((r) => alive && setBest(r)).catch(() => {}); // a nicety: never in the way of an order
    load();
    const id = setInterval(load, 60000);
    return () => { alive = false; clearInterval(id); };
  }, [branch, demo, placed]);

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
      setPlaced((n) => n + 1);
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };

  return (
    <main className="grid">
      {sells && <TodayBar user={user} sales={sales} error={salesError} onOpen={(day) => { loadSales(); setOpenDay(day); }} />}
      {openDay && <SalesDialog firstDay={openDay} user={user} demo={demo} onClose={() => setOpenDay(null)} />}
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
      {best && <BestSellers rows={best} menu={menu || []} branch={branch} onAdd={(id) => change(id, 1)} />}
      </div>
    </main>
  );
}
