import { useCallback, useEffect, useState } from 'react';
import { Plus, Store, UserPlus } from 'lucide-react';
import { api } from './api';
import { Card, Tag, branchColor } from './components';
import { AccountFields, Dialog, Field, Text } from './Form';
import { demoAddBranch, demoAddManager, demoBranches } from './demo';

// City centres, to fill in the location. The distance between branches drives the
// "same card in two far-apart branches" alert, so the coordinates matter.
const CITIES = {
  'Phnom Penh': [11.5564, 104.9282], 'Siem Reap': [13.3633, 103.8564], Battambang: [13.0957, 103.2022],
  Kampot: [10.6104, 104.181], Sihanoukville: [10.6093, 103.5296], 'Kampong Cham': [11.9934, 105.4635],
  'Ta Khmau': [11.4833, 104.95], 'Poipet': [13.6572, 102.5635], Kep: [10.4829, 104.3167], Kratie: [12.4881, 106.0188],
};

function BranchDialog({ onClose, onSave }) {
  const [f, setF] = useState({
    code: '', name: '', city: 'Phnom Penh', latitude: CITIES['Phnom Penh'][0], longitude: CITIES['Phnom Penh'][1], seats: 40,
    opened_on: new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Phnom_Penh' }),
  });
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v }));
  const setCity = (city) => setF((x) => {
    const at = CITIES[city.trim()];
    return { ...x, city, ...(at ? { latitude: at[0], longitude: at[1] } : {}) };
  });
  return (
    <Dialog title="Add a branch" icon={Store} submitLabel="Add branch" onClose={onClose} onSubmit={() => onSave(f)}
      intro="It opens with a full set of opening stock. Next you add its manager.">
      <div className="form-grid">
        <Field label="Branch code"><Text autoFocus required value={f.code} onChange={(v) => set('code')(v.toUpperCase())} placeholder="e.g. SHV" pattern="[A-Z0-9]{2,8}" title="2 to 8 letters or digits" maxLength={8} /></Field>
        <Field label="Seats"><Text required type="number" min="1" max="1000" value={f.seats} onChange={set('seats')} /></Field>
      </div>
      <Field label="Branch name"><Text required minLength={3} value={f.name} onChange={set('name')} placeholder="e.g. BrewPulse Sihanoukville" /></Field>
      <div className="form-grid">
        <Field label="City"><Text required list="cities" value={f.city} onChange={setCity} /></Field>
        <Field label="Opening date"><Text required type="date" value={f.opened_on} onChange={set('opened_on')} /></Field>
        <Field label="Latitude"><Text required type="number" step="any" min="-90" max="90" value={f.latitude} onChange={set('latitude')} /></Field>
        <Field label="Longitude"><Text required type="number" step="any" min="-180" max="180" value={f.longitude} onChange={set('longitude')} /></Field>
      </div>
      <datalist id="cities">{Object.keys(CITIES).map((c) => <option key={c} value={c} />)}</datalist>
    </Dialog>
  );
}

function ManagerDialog({ branch, onClose, onSave }) {
  const old = branch.manager_name;
  const [f, setF] = useState({ full_name: '', username: old ? '' : `manager.${branch.code.toLowerCase()}`, password: '' });
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v }));
  return (
    <Dialog title={old ? `Replace the manager of ${branch.code}` : `Add a manager for ${branch.code}`} icon={UserPlus}
      submitLabel={old ? 'Replace manager' : 'Add manager'} onClose={onClose} onSubmit={() => onSave({ ...f, replace: !!old })}
      intro={old ? `${old} is signed out and can no longer sign in. Their past orders and decisions stay on record.`
        : `They can sign in straight away and only see ${branch.name}.`}>
      <AccountFields f={f} set={set} usernameHint={`e.g. manager2.${branch.code.toLowerCase()}`} />
    </Dialog>
  );
}

export default function Branches({ demo, onChanged }) {
  const [list, setList] = useState(null);
  const [adding, setAdding] = useState(false);
  const [managerFor, setManagerFor] = useState(null);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  const load = useCallback(async () => {
    try { setList(demo ? demoBranches() : await api('/api/branches')); setError(''); } catch (e) { setError(e.message); setList((l) => l || []); }
  }, [demo]);
  useEffect(() => { load(); }, [load]);

  const saveBranch = async (f) => {
    const b = demo ? demoAddBranch(f) : await api('/api/branches', { method: 'POST', body: f });
    setAdding(false);
    setMessage(b.warning || `${b.code} added. Now add its manager.`);
    setManagerFor(b);
    load(); onChanged();
  };
  const saveManager = async (f) => {
    const r = demo ? demoAddManager(managerFor, f) : await api(`/api/branches/${managerFor.id}/manager`, { method: 'POST', body: f });
    setMessage(`${f.full_name.trim()} can now sign in as ${r.username}.`);
    setManagerFor(null);
    load();
  };

  return (
    <main className="grid">
      <Card title="Branches and their managers" icon={Store} className="span12"
        right={<button className="btn primary" onClick={() => { setMessage(''); setAdding(true); }}><Plus size={15} /> Add branch</button>}>
        {message && <div className="form-info">{message}</div>}
        {error && <div className="form-error">{error}</div>}
        {!list ? <div className="skeleton" style={{ height: 300 }} /> : (
          <div className="table-wrap">
            <table className="data">
              <thead><tr><th>Branch</th><th>Name</th><th>City</th><th>Opened</th><th className="r">Seats</th><th className="r">Staff</th><th>Manager</th></tr></thead>
              <tbody>
                {list.map((b) => (
                  <tr key={b.id}>
                    <td className="nowrap"><span className="bdot" style={{ background: branchColor(b.code) }} /><b>{b.code}</b></td>
                    <td>{b.name}</td>
                    <td className="nowrap">{b.city}</td>
                    <td className="nowrap muted">{b.opened_on}</td>
                    <td className="r">{b.seats}</td>
                    <td className="r">{b.staff}</td>
                    <td className="nowrap">
                      {b.manager_username ? <>{b.manager_name} <code>{b.manager_username}</code> <button className="btn ghost sm" onClick={() => { setMessage(''); setManagerFor(b); }}>Replace</button></> : (
                        <><Tag kind="low">none</Tag> <button className="btn ghost" onClick={() => { setMessage(''); setManagerFor(b); }}><UserPlus size={14} /> Add manager</button></>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {adding && <BranchDialog onClose={() => setAdding(false)} onSave={saveBranch} />}
      {managerFor && <ManagerDialog key={managerFor.id} branch={managerFor} onClose={() => setManagerFor(null)} onSave={saveManager} />}
    </main>
  );
}
