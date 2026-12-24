import { useEffect, useRef, useState } from 'react';
import { Eye, EyeOff, X } from 'lucide-react';

/** Runs `onEscape` when Escape is pressed, while `active`. */
export function useEscape(onEscape, active = true) {
  const latest = useRef(onEscape);
  latest.current = onEscape;
  useEffect(() => {
    if (!active) return undefined;
    const key = (e) => { if (e.key === 'Escape') latest.current(); };
    document.addEventListener('keydown', key);
    return () => document.removeEventListener('keydown', key);
  }, [active]);
}

export function Field({ label, children }) {
  return <label className="field"><span>{label}</span>{children}</label>;
}
export function Text(props) {
  return <div className="input"><input {...props} onChange={(e) => props.onChange(e.target.value)} /></div>;
}

/** A password box with a button to check what was typed. */
export function PasswordInput({ icon: Icon, onChange, ...props }) {
  const [shown, setShown] = useState(false);
  const Toggle = shown ? EyeOff : Eye;
  return (
    <div className="input">
      {Icon && <Icon size={16} />}
      <input {...props} type={shown ? 'text' : 'password'} onChange={(e) => onChange(e.target.value)} />
      <button type="button" className="reveal" onClick={() => setShown(!shown)} aria-label={shown ? 'Hide password' : 'Show password'} title={shown ? 'Hide password' : 'Show password'}><Toggle size={16} /></button>
    </div>
  );
}

export function Dialog({ title, icon: Icon, intro, submitLabel, cancel = true, ready = true, onClose, onSubmit, children }) {
  useEscape(onClose);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setError('');
    try { await onSubmit(); } catch (err) { setError(err.message); setBusy(false); }
  };
  return (
    <div className="modal-back">
      <form className="modal card" role="dialog" aria-modal="true" aria-label={title} onSubmit={submit}>
        <button type="button" className="icon-btn close" onClick={onClose} aria-label="Close"><X size={16} /></button>
        <div className="modal-icon add"><Icon size={20} /></div>
        <h3>{title}</h3>
        {intro && <p className="muted">{intro}</p>}
        {children}
        {error && <div className="form-error">{error}</div>}
        <div className="modal-actions">
          {cancel && <button type="button" className="btn ghost" onClick={onClose}>Cancel</button>}
          <button className="btn primary" disabled={busy || !ready}>{busy ? 'Saving…' : submitLabel}</button>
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
      <Field label="First password (at least 8 characters)"><PasswordInput required minLength={8} value={f.password} onChange={set('password')} autoComplete="new-password" /></Field>
    </>
  );
}
