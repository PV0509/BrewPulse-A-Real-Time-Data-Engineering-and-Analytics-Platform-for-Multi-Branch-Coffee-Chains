import { useState } from 'react';
import { Download, Play, ShieldCheck, Terminal } from 'lucide-react';
import { api } from './api';
import { Card } from './components';
import { demoQuery } from './demo';

const EXAMPLES = [
  ['Sales today by branch', `SELECT branch_code, uniqExactIf(order_ref, is_revenue) AS orders,
       round(sum(net_revenue), 2) AS revenue,
       round(sum(net_revenue) / nullIf(orders, 0), 2) AS avg_ticket
FROM v_sales
WHERE sale_date = today()
GROUP BY branch_code
ORDER BY revenue DESC`],
  ['Sales by hour', `SELECT sale_hour AS hour, uniqExactIf(order_ref, is_revenue) AS orders,
       round(sum(net_revenue), 2) AS revenue
FROM v_sales
WHERE sale_date = today()
GROUP BY hour
ORDER BY hour`],
  ['Top products · 7 days', `SELECT product_name, sumIf(quantity, is_revenue) AS qty,
       round(sum(net_revenue), 2) AS revenue
FROM v_sales
WHERE sale_date >= today() - 7
GROUP BY product_name
ORDER BY revenue DESC
LIMIT 10`],
  ['Refunds by employee', `SELECT b.branch_code, e.full_name AS employee,
       countIf(o.status = 'refunded') AS refunds, countIf(o.status = 'voided') AS voids
FROM rt_orders AS o FINAL
LEFT JOIN (SELECT * FROM dim_employee FINAL) AS e ON e.employee_id = o.employee_id
LEFT JOIN (SELECT * FROM dim_branch FINAL) AS b ON b.branch_id = o.branch_id
WHERE o._deleted = 0 AND toDate(o.ordered_at) >= today() - 7
GROUP BY b.branch_code, employee
HAVING refunds + voids > 0
ORDER BY refunds + voids DESC`],
  ['Low stock now', `SELECT branch_code, ingredient_name, round(on_hand) AS on_hand,
       round(reorder_point) AS reorder_point, stock_status, minutes_to_stockout
FROM v_inventory_status
WHERE stock_status != 'OK'
ORDER BY stock_status = 'OUT' DESC, on_hand / reorder_point`],
];

function toCsv(result) {
  const esc = (v) => { const s = v == null ? '' : String(v); return /[",\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s; };
  return [result.columns.map(esc).join(','), ...result.rows.map((r) => r.map(esc).join(','))].join('\n');
}

function Cell({ v }) {
  if (v == null) return <span className="null">NULL</span>;
  if (typeof v === 'number') return <span className="num-cell">{Number.isInteger(v) ? v.toLocaleString('en-US') : v.toLocaleString('en-US', { maximumFractionDigits: 4 })}</span>;
  if (typeof v === 'object') return <code>{JSON.stringify(v)}</code>;
  return String(v);
}

export default function QueryConsole({ user, demo }) {
  const [sql, setSql] = useState(EXAMPLES[0][1]);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const scoped = !user.permissions.includes('all_branches');

  const run = async () => {
    setBusy(true); setError('');
    try {
      const r = demo ? demoQuery(sql, user) : await api('/api/query', { method: 'POST', body: { sql } });
      setResult(r);
    } catch (e) { setError(e.message); setResult(null); } finally { setBusy(false); }
  };

  const download = () => {
    const url = URL.createObjectURL(new Blob([toCsv(result)], { type: 'text/csv' }));
    const a = Object.assign(document.createElement('a'), { href: url, download: 'brewpulse-query.csv' });
    a.click(); URL.revokeObjectURL(url);
  };

  return (
    <main className="grid">
      <Card title="Query the warehouse" icon={Terminal} className="span12"
        right={(
          <span className={`scope-note ${scoped ? 'scoped' : ''}`}>
            <ShieldCheck size={14} />
            {scoped ? <>Read-only · you only see <b>{user.branch_code}</b> rows</> : <>Read-only · all branches</>}
          </span>
        )}>
        <div className="examples">
          {EXAMPLES.map(([label, text]) => (
            <button key={label} className={`chip ${sql === text ? 'on' : ''}`} onClick={() => { setSql(text); setResult(null); setError(''); }}>{label}</button>
          ))}
        </div>
        <div className="editor">
          <textarea value={sql} spellCheck={false} onChange={(e) => setSql(e.target.value)}
            onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); run(); } }} />
          <div className="editor-bar">
            <span className="muted small">ClickHouse SQL · tables and <code>v_*</code> views in <code>brewpulse_dw</code> · Ctrl+Enter to run</span>
            <button className="btn primary" onClick={run} disabled={busy || !sql.trim()}><Play size={15} /> {busy ? 'Running…' : 'Run query'}</button>
          </div>
        </div>
        {error && <div className="form-error big">{error}</div>}
        {result && (
          <div className="result">
            <div className="result-bar">
              <span><b>{result.row_count.toLocaleString('en-US')}</b> row{result.row_count === 1 ? '' : 's'}{result.truncated && ' (first 5,000 only)'} · {result.elapsed_ms} ms · ran as <code>{result.ran_as}</code></span>
              <button className="btn ghost" onClick={download} disabled={!result.rows.length}><Download size={14} /> CSV</button>
            </div>
            <div className="table-wrap">
              <table className="data">
                <thead><tr>{result.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
                <tbody>
                  {result.rows.map((r, i) => (
                    // eslint-disable-next-line react/no-array-index-key
                    <tr key={i}>{r.map((v, j) => <td key={j}><Cell v={v} /></td>)}</tr>
                  ))}
                </tbody>
              </table>
              {!result.rows.length && <div className="empty">The query ran but returned no rows.</div>}
            </div>
          </div>
        )}
      </Card>
    </main>
  );
}
