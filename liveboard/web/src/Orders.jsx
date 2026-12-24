import { useCallback, useEffect, useState } from 'react';
import { Check, History, Receipt, RefreshCw, Search, Trash2, Undo2, X } from 'lucide-react';
import { api, usd } from './api';
import { Card, Tag, branchColor } from './components';
import { demoDecideRefund, demoDeleteOrder, demoDeletedOrders, demoOrders, demoRefunds, demoRequestRefund } from './demo';
import { useEscape } from './Form';

const when = (iso) => new Date(iso).toLocaleString('en-GB', {
  timeZone: 'Asia/Phnom_Penh', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
});
const PAYMENT_LABEL = { cash: 'Cash', aba_qr: 'ABA QR', wing: 'Wing QR', card: 'Card', delivery_app: 'Delivery app' };
const PAGE = 80; // orders per request, same as the API
const STATUS_KIND = { completed: 'ok', refunded: 'medium', voided: 'low' };

/** Asks for a reason before deleting an order or requesting a refund. */
function ReasonDialog({ title, icon: Icon, children, placeholder, submitLabel, danger, onCancel, onConfirm }) {
  useEscape(onCancel);
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setError('');
    try { await onConfirm(reason); } catch (err) { setError(err.message); setBusy(false); }
  };
  return (
    <div className="modal-back" onClick={onCancel}>
      <form className="modal card" role="dialog" aria-modal="true" aria-label={title} onClick={(e) => e.stopPropagation()} onSubmit={submit}>
        <button type="button" className="icon-btn close" onClick={onCancel} aria-label="Close"><X size={16} /></button>
        <div className={`modal-icon ${danger ? '' : 'add'}`}><Icon size={20} /></div>
        <h3>{title}</h3>
        <p className="muted">{children}</p>
        <label className="field">
          <span>Reason (required)</span>
          <textarea autoFocus rows={2} value={reason} onChange={(e) => setReason(e.target.value)} placeholder={placeholder} />
        </label>
        {error && <div className="form-error">{error}</div>}
        <div className="modal-actions">
          <button type="button" className="btn ghost" onClick={onCancel}>Cancel</button>
          <button className={`btn ${danger ? 'danger' : 'primary'}`} disabled={busy || reason.trim().length < 3}><Icon size={15} /> {busy ? 'Saving…' : submitLabel}</button>
        </div>
      </form>
    </div>
  );
}

const REFUND_KIND = { pending: 'medium', approved: 'ok', rejected: 'high' };

/** Sellers see what happened to their branch's requests; managers approve or reject. */
function RefundRequests({ rows, canDecide, onDecide }) {
  const [busy, setBusy] = useState(null);
  const decide = async (r, approve) => { setBusy(r.request_id); await onDecide(r, approve); setBusy(null); };
  return (
    <Card title="Refund requests" icon={Undo2} right={<span className="muted small">{rows.filter((r) => r.status === 'pending').length} waiting</span>}>
      {!rows.length ? <div className="empty">{canDecide ? 'No refund requests.' : 'No refund requests. Press Refund next to an order to ask for one.'}</div> : (
        <ul className="dlog refunds">
          {rows.map((r) => (
            <li key={r.request_id} className={r.status}>
              <div className="dlog-top"><code>{r.order_number}</code><b>{usd(r.total_amount)}</b></div>
              <div className="dlog-reason">“{r.reason}”</div>
              <div className="muted small">{r.requested_by} · {when(r.requested_at)}</div>
              {r.status === 'pending' && canDecide ? (
                <div className="refund-actions">
                  <button className="btn success sm" disabled={busy === r.request_id} onClick={() => decide(r, true)}><Check size={14} /> Approve</button>
                  <button className="btn danger-soft sm" disabled={busy === r.request_id} onClick={() => decide(r, false)}><X size={14} /> Reject</button>
                </div>
              ) : <div className="small refund-state"><Tag kind={REFUND_KIND[r.status]}>{r.status}</Tag>{r.decided_by && <span className="muted"> by {r.decided_by}</span>}</div>}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export default function Orders({ user, branch, demo, onRefundChange }) {
  const canDelete = user.permissions.includes('delete_orders');
  const canRequest = user.permissions.includes('request_refund');
  const canDecide = user.permissions.includes('decide_refund');
  const [refunds, setRefunds] = useState([]);
  const [refundFor, setRefundFor] = useState(null);
  const [list, setList] = useState(null);
  const [more, setMore] = useState(false); // older orders are available
  const [deleted, setDeleted] = useState([]);
  const [status, setStatus] = useState('');
  const [payment, setPayment] = useState('');
  const [q, setQ] = useState('');
  const [target, setTarget] = useState(null);
  const [toast, setToast] = useState('');
  const [error, setError] = useState('');

  const query = (extra) => new URLSearchParams({ ...(branch ? { branch } : {}), status, payment, q, ...extra }).toString();
  const load = useCallback(async () => {
    setError('');
    try {
      if (demo) {
        setList(demoOrders(branch, status, q, payment));
        setMore(false);
        setDeleted(demoDeletedOrders(branch));
        setRefunds(demoRefunds(branch));
        return;
      }
      const [o, d, r] = await Promise.all([
        api(`/api/orders?${query()}`),
        canDelete ? api(`/api/orders/deleted${branch ? `?branch=${branch}` : ''}`) : [],
        api(`/api/refunds${branch ? `?branch=${branch}` : ''}`),
      ]);
      setList(o); setMore(o.length === PAGE); setDeleted(d); setRefunds(r);
    } catch (e) { setError(e.message); }
  }, [branch, status, payment, q, demo, canDelete]); // eslint-disable-line react-hooks/exhaustive-deps

  // New requests and decisions appear without a refresh; the order list stays put while someone reads it.
  useEffect(() => {
    if (demo) return undefined;
    const id = setInterval(() => {
      api(`/api/refunds${branch ? `?branch=${branch}` : ''}`).then(setRefunds).catch(() => {});
    }, 10000);
    return () => clearInterval(id);
  }, [branch, demo]);

  const askRefund = async (reason) => {
    if (demo) demoRequestRefund(refundFor.order_id, reason, user);
    else await api(`/api/orders/${refundFor.order_id}/refund`, { method: 'POST', body: { reason } });
    setToast(`Refund requested for ${refundFor.order_number}`);
    setRefundFor(null);
    load();
  };
  const decideRefund = async (r, approve) => {
    try {
      if (demo) demoDecideRefund(r.request_id, approve, user);
      else await api(`/api/refunds/${r.request_id}/decide`, { method: 'POST', body: { approve } });
      setToast(`Refund ${approve ? 'approved' : 'rejected'} for ${r.order_number}`);
      await load();
    } catch (e) { await load(); setError(e.message); }
    onRefundChange();
  };

  const loadOlder = async () => {
    try {
      const older = await api(`/api/orders?${query({ before: list.at(-1).order_id })}`);
      setList([...list, ...older]); setMore(older.length === PAGE);
    } catch (e) { setError(e.message); }
  };

  useEffect(() => { const id = setTimeout(load, 250); return () => clearTimeout(id); }, [load]);
  useEffect(() => { if (!toast) return undefined; const id = setTimeout(() => setToast(''), 4000); return () => clearTimeout(id); }, [toast]);

  const remove = async (reason) => {
    const r = demo ? demoDeleteOrder(target.order_id, reason, user)
      : await api(`/api/orders/${target.order_id}/delete`, { method: 'POST', body: { reason } });
    setTarget(null);
    setToast(`Order ${r.order_number} deleted (${usd(r.total_amount)})`);
    load(); onRefundChange();
  };

  return (
    <main className="grid">
      <Card title={`Orders · ${branch || 'all branches'}`} icon={Receipt} className="span8"
        right={(
          <div className="filters">
            <div className="input slim"><Search size={14} /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Order number" /></div>
            <select value={payment} onChange={(e) => setPayment(e.target.value)} aria-label="Payment">
              <option value="">All payments</option><option value="cash">Cash</option>
              <option value="qr">QR</option><option value="other">Card / delivery app</option>
            </select>
            <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
              <option value="">All statuses</option><option value="completed">Completed</option>
              <option value="refunded">Refunded</option><option value="voided">Voided</option>
            </select>
            <button className="btn" onClick={load}><RefreshCw size={15} /> Refresh</button>
          </div>
        )}>
        {error && <div className="form-error">{error}</div>}
        {!list ? <div className="skeleton" style={{ height: 300 }} /> : (
          <div className="table-wrap tall">
            <table className="data orders">
              <thead><tr><th>Order</th><th>Items</th><th>Staff</th><th>Payment</th><th>Status</th><th className="r">Total</th><th /></tr></thead>
              <tbody>
                {list.map((o) => (
                  <tr key={o.order_id}>
                    <td className="nowrap"><span className="bdot" style={{ background: branchColor(o.branch_code) }} /><code>{o.order_number}</code><div className="muted small order-time">{when(o.ordered_at)}</div></td>
                    <td className="items" title={o.items}>{o.items}</td>
                    <td className="nowrap">{o.employee}</td>
                    <td className="nowrap">{PAYMENT_LABEL[o.payment_method] || o.payment_method}<div className="muted small">{o.customer_type === 'member' ? 'Loyalty member' : 'Walk-in'}</div></td>
                    <td><Tag kind={STATUS_KIND[o.status]}>{o.status}</Tag></td>
                    <td className="r nowrap"><b>{usd(o.total_amount)}</b></td>
                    <td className="r nowrap">
                      {canDelete && <button className="icon-btn danger" title="Delete order" aria-label={`Delete ${o.order_number}`} onClick={() => setTarget(o)}><Trash2 size={15} /></button>}
                      {canRequest && o.status === 'completed' && (o.refund_pending ? <Tag kind="medium">waiting</Tag>
                        : <button className="btn sm" title="Request refund" aria-label={`Request refund for ${o.order_number}`} onClick={() => setRefundFor(o)}><Undo2 size={14} /> Refund</button>)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!list.length && <div className="empty">No orders match.</div>}
            {more && <div className="more"><button className="btn ghost" onClick={loadOlder}>Show older orders</button></div>}
          </div>
        )}
        <p className="note">{user.history_days ? `You can ask for a refund but not change an order · ${user.branch_code} · last ${user.history_days} days, newest first.` : `All orders from ${branch || 'every branch'}, newest first.`}</p>
      </Card>

      <div className="span4 side">
        <RefundRequests rows={refunds} canDecide={canDecide} onDecide={decideRefund} />
        {canDelete && <Card title="Deletion log" icon={History} right={<span className="muted small">{deleted.length} total</span>}>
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
        </Card>}
      </div>

      {target && (
        <ReasonDialog title={`Delete order ${target.order_number}?`} icon={Trash2} danger submitLabel="Delete order"
          placeholder="e.g. Duplicate order entered twice by mistake" onCancel={() => setTarget(null)} onConfirm={remove}>
          {usd(target.total_amount)} · {target.items || 'no items'} · {when(target.ordered_at)}.
          {target.status === 'completed' && ' Its ingredients go back into stock.'} The order disappears from sales
          everywhere, and a full copy is kept in the deletion log with your name.
        </ReasonDialog>
      )}
      {refundFor && (
        <ReasonDialog title={`Request a refund for ${refundFor.order_number}`} icon={Undo2} submitLabel="Send request"
          placeholder="e.g. Customer got the wrong drink" onCancel={() => setRefundFor(null)} onConfirm={askRefund}>
          {usd(refundFor.total_amount)} · {refundFor.items || 'no items'} · {when(refundFor.ordered_at)}.
          Your branch manager approves or rejects it. The order does not change until then.
        </ReasonDialog>
      )}
      {toast && <div className="toast">{toast}</div>}
    </main>
  );
}
