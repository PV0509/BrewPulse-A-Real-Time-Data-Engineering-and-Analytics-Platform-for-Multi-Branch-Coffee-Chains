import { useState } from 'react';
import { X } from 'lucide-react';

export function Field({ label, children }) {
  return <label className="field"><span>{label}</span>{children}</label>;
}
export function Text(props) {
  return <div className="input"><input {...props} onChange={(e) => props.onChange(e.target.value)} /></div>;
}

export function Dialog({ title, icon: Icon, intro, submitLabel, onClose, onSubmit, children }) {
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setError('');
    try { await onSubmit(); } catch (err) { setError(err.message); setBusy(false); }
  };
  return (
    <div className="modal-back">
      <form className="modal card" onSubmit={submit}>
        <button type="button" className="icon-btn close" onClick={onClose} aria-label="Close"><X size={16} /></button>
        <div className="modal-icon add"><Icon size={20} /></div>
        <h3>{title}</h3>
        {intro && <p className="muted">{intro}</p>}
        {children}
        {error && <div className="form-error">{error}</div>}
        <div className="modal-actions">
          <button type="button" className="btn ghost" onClick={onClose}>Cancel</button>
          <button className="btn primary" disabled={busy}>{busy ? 'Saving…' : submitLabel}</button>
        </div>
      </form>
    </div>
  );
}

/** Name, username and first password for a new account. */
export function AccountFields({ f, set, usernameHint }) {
  return (
    <>
      <Field label="Full name"><Text autoFocus required minLength={2} maxLength={80} value={f.full_name} onChange={set('full_name')} placeholder="e.g. Sokha Chan" /></Field>
      <Field label="Username"><Text required value={f.username} onChange={(v) => set('username')(v.toLowerCase())} placeholder={usernameHint} autoComplete="off" /></Field>
      <Field label="First password (at least 8 characters)"><Text required type="password" minLength={8} value={f.password} onChange={set('password')} autoComplete="new-password" /></Field>
    </>
  );
}
