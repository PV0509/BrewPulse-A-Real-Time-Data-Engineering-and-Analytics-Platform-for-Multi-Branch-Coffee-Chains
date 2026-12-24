import { useCallback, useEffect, useState } from 'react';
import { Plus, UserPlus, Users } from 'lucide-react';
import { api } from './api';
import { Card, Tag, branchColor } from './components';
import { AccountFields, Dialog, Field } from './Form';
import { demoAddSeller, demoSetSeller, demoStaff } from './demo';

const when = (iso) => (iso ? new Date(iso).toLocaleString('en-GB', {
  timeZone: 'Asia/Phnom_Penh', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
}) : 'Never');

function SellerDialog({ user, branch, onClose, onSave }) {
  const [f, setF] = useState({ branch: branch || '', full_name: '', username: '', password: '' });
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v }));
  return (
    <Dialog title="Add a seller" icon={UserPlus} submitLabel="Add seller" onClose={onClose} onSubmit={() => onSave(f)}
      intro="They can sign in straight away. Sellers take orders and ask for refunds, and only see their branch's last 7 days.">
      {user.permissions.includes('all_branches') && (
        <Field label="Branch">
          <select required value={f.branch} onChange={(e) => set('branch')(e.target.value)}>
            <option value="">Choose a branch</option>
            {user.branches.map((b) => <option key={b.code} value={b.code}>{b.code} · {b.name}</option>)}
          </select>
        </Field>
      )}
      <AccountFields f={f} set={set} usernameHint="e.g. dara.sok" />
    </Dialog>
  );
}

/** A branch manager looks after their own sellers; the super admin after everyone's. */
export default function Staff({ user, branch, demo }) {
  const [list, setList] = useState(null);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  const load = useCallback(async () => {
    try {
      setList(demo ? demoStaff(branch) : await api(`/api/staff${branch ? `?branch=${branch}` : ''}`));
      setError('');
    } catch (e) { setError(e.message); setList((l) => l || []); }
  }, [branch, demo]);
  useEffect(() => { load(); }, [load]);

  const add = async (f) => {
    const r = demo ? demoAddSeller(f) : await api('/api/staff', { method: 'POST', body: f });
    setAdding(false);
    setMessage(`${f.full_name.trim()} can now sign in as ${r.username}.`);
    load();
  };
  const toggle = async (s) => {
    setMessage('');
    try {
      if (demo) demoSetSeller(s.id, !s.is_active);
      else await api(`/api/staff/${s.id}/active`, { method: 'POST', body: { active: !s.is_active } });
      setMessage(s.is_active ? `${s.full_name} is signed out and can no longer sign in.` : `${s.full_name} can sign in again.`);
      load();
    } catch (e) { setError(e.message); }
  };

  return (
    <main className="grid">
      <Card title={`Sellers · ${branch || 'all branches'}`} icon={Users} className="span12"
        right={<button className="btn primary" onClick={() => { setMessage(''); setAdding(true); }}><Plus size={15} /> Add seller</button>}>
        {message && <div className="form-info">{message}</div>}
        {error && <div className="form-error">{error}</div>}
        {!list ? <div className="skeleton" style={{ height: 200 }} /> : !list.length ? <div className="empty">No sellers here yet. Add the first one.</div> : (
          <div className="table-wrap">
            <table className="data">
              <thead><tr><th>Branch</th><th>Name</th><th>Username</th><th>Last sign-in</th><th>Account</th><th /></tr></thead>
              <tbody>
                {list.map((s) => (
                  <tr key={s.id}>
                    <td className="nowrap"><span className="bdot" style={{ background: branchColor(s.branch_code) }} /><b>{s.branch_code}</b></td>
                    <td>{s.full_name}</td>
                    <td><code>{s.username}</code></td>
                    <td className="nowrap muted">{when(s.last_login_at)}</td>
                    <td><Tag kind={s.is_active ? 'ok' : 'high'}>{s.is_active ? 'on' : 'off'}</Tag></td>
                    <td className="r"><button className={`btn sm ${s.is_active ? 'danger-soft' : 'success'}`} onClick={() => toggle(s)}>{s.is_active ? 'Switch off' : 'Switch on'}</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {adding && <SellerDialog user={user} branch={branch} onClose={() => setAdding(false)} onSave={add} />}
    </main>
  );
}
