import { useCallback, useEffect, useState } from 'react';
import { History, Receipt, RefreshCw, Search, Trash2, X } from 'lucide-react';
import { api, usd } from './api';
import { Card, Tag, branchColor } from './components';
import { demoDeleteOrder, demoDeletedOrders, demoOrders } from './demo';

const when = (iso) => new Date(iso).toLocaleString('en-GB', {
  timeZone: 'Asia/Phnom_Penh', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
});
const STATUS_KIND = { completed: 'ok', refunded: 'medium', voided: 'low' };

function DeleteDialog({ order, onCancel, onConfirm }) {
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setError('');
    try { await onConfirm(reason); } catch (err) { setError(err.message); setBusy(false); }
  };
  return (
    <div className="modal-back" onClick={onCancel}>
      <form className="modal card" onClick={(e) => e.stopPropagation()} onSubmit={submit}>
        <button type="button" className="icon-btn close" onClick={onCancel} aria-label="Close"><X size={16} /></button>
        <div className="modal-icon"><Trash2 size={20} /></div>
        <h3>Delete order {order.order_number}?</h3>
        <p className="muted">
          {usd(order.total_amount)} · {order.items || 'no items'} · {when(order.ordered_at)}.
          {order.status === 'completed' && ' Its ingredients go back into stock.'} The order disappears from sales
          everywhere, and a full copy is kept in the deletion log with your name.
        </p>
        <label className="field">
          <span>Reason (required)</span>
          <textarea autoFocus rows={2} value={reason} onChange={(e) => setReason(e.target.value)}
            placeholder="e.g. Duplicate order entered twice by mistake" />
        </label>
        {error && <div className="form-error">{error}</div>}
        <div className="modal-actions">
          <button type="button" className="btn ghost" onClick={onCancel}>Cancel</button>
          <button className="btn danger" disabled={busy || reason.trim().length < 3}><Trash2 size={15} /> {busy ? 'Deleting…' : 'Delete order'}</button>
        </div>
      </form>
    </div>
  );
}

export default function Orders({ user, branch, demo }) {
  const [list, setList] = useState(null);
  const [deleted, setDeleted] = useState([]);
  const [status, setStatus] = useState('');
  const [q, setQ] = useState('');
  const [target, setTarget] = useState(null);
  const [toast, setToast] = useState('');
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setError('');
    try {
      if (demo) {
        setList(demoOrders(branch, status, q));
        setDeleted(demoDeletedOrders(branch));
        return;
      }
      const qs = new URLSearchParams({ ...(branch ? { branch } : {}), status, q }).toString();
      const [o, d] = await Promise.all([api(`/api/orders?${qs}`), api(`/api/orders/deleted${branch ? `?branch=${branch}` : ''}`)]);
      setList(o); setDeleted(d);
    } catch (e) { setError(e.message); }
  }, [branch, status, q, demo]);

  useEffect(() => { const id = setTimeout(load, 250); return () => clearTimeout(id); }, [load]);
  useEffect(() => { if (!toast) return undefined; const id = setTimeout(() => setToast(''), 4000); return () => clearTimeout(id); }, [toast]);

  const remove = async (reason) => {
    const r = demo ? demoDeleteOrder(target.order_id, reason, user)
      : await api(`/api/orders/${target.order_id}/delete`, { method: 'POST', body: { reason } });
    setTarget(null);
    setToast(`Order ${r.order_number} deleted (${usd(r.total_amount)})`);
    load();
  };

  return (
    <main className="grid">
      <Card title={`Recent orders · ${branch || 'all branches'}`} icon={Receipt} className="span8"
        right={(
          <div className="filters">
            <div className="input slim"><Search size={14} /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Order number" /></div>
            <select value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">All statuses</option><option value="completed">Completed</option>
              <option value="refunded">Refunded</option><option value="voided">Voided</option>
            </select>
            <button className="icon-btn" onClick={load} aria-label="Refresh"><RefreshCw size={15} /></button>
          </div>
        )}>
        {error && <div className="form-error">{error}</div>}
        {!list ? <div className="skeleton" style={{ height: 300 }} /> : (
          <div className="table-wrap tall">
            <table className="data orders">
              <thead><tr><th>Order</th><th>Time</th><th>Items</th><th>Staff</th><th>Status</th><th className="r">Total</th><th /></tr></thead>
              <tbody>
                {list.map((o) => (
                  <tr key={o.order_id}>
                    <td className="nowrap"><span className="bdot" style={{ background: branchColor(o.branch_code) }} /><code>{o.order_number}</code></td>
                    <td className="nowrap muted">{when(o.ordered_at)}</td>
                    <td className="items" title={o.items}>{o.items}</td>
                    <td className="nowrap">{o.employee}</td>
                    <td><Tag kind={STATUS_KIND[o.status]}>{o.status}</Tag></td>
                    <td className="r nowrap"><b>{usd(o.total_amount)}</b></td>
                    <td className="r"><button className="icon-btn danger" title="Delete order" onClick={() => setTarget(o)}><Trash2 size={15} /></button></td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!list.length && <div className="empty">No orders match.</div>}
          </div>
        )}
        <p className="note">Last 2 days, newest first. Only managers see this page; a branch manager only gets their own branch.</p>
      </Card>

      <Card title="Deletion log" icon={History} className="span4" right={<span className="muted small">{deleted.length} total</span>}>
        {!deleted.length ? <div className="empty">No orders have been deleted.</div> : (
          <ul className="dlog">
            {deleted.map((d) => (
              <li key={d.deletion_id}>
                <div className="dlog-top"><code>{d.order_number}</code><b>{usd(d.total_amount)}</b></div>
                <div className="dlog-reason">“{d.reason}”</div>
                <div className="muted small">{d.deleted_by} · {when(d.deleted_at)}</div>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {target && <DeleteDialog order={target} onCancel={() => setTarget(null)} onConfirm={remove} />}
      {toast && <div className="toast">{toast}</div>}
    </main>
  );
}
