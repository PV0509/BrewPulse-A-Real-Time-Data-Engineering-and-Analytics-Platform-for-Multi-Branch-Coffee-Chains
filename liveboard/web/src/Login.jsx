import { useRef, useState } from 'react';
import { Coffee, ShieldCheck, Store } from 'lucide-react';
import { PasswordInput } from './Form';
import LoginArt from './LoginArt';

/** One click starts the username; in demo mode it signs straight in. */
const ROLES = [
  { label: 'Seller', icon: Coffee, prefix: 'seller.', demoUser: 'seller.rvf' },
  { label: 'Manager', icon: Store, prefix: 'manager.', demoUser: 'manager.rvf' },
  { label: 'Super admin', icon: ShieldCheck, prefix: 'super.admin', demoUser: 'super.admin' },
];

export default function Login({ onLogin, demo, notice }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [caps, setCaps] = useState(false);
  const [help, setHelp] = useState(false);
  const form = useRef(null);
  const nameBox = useRef(null);

  const submit = async (e, as) => {
    e?.preventDefault();
    setBusy(true); setError('');
    try { await onLogin(as || username, as ? 'demo' : password); } catch (err) {
      setError(err.message);
      if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) form.current?.animate({ transform: [0, -8, 7, -5, 3, 0].map((x) => `translateX(${x}px)`) }, 350);
    } finally { setBusy(false); }
  };

  const pickRole = (role) => {
    if (demo) { submit(null, role.demoUser); return; }
    // Keep a branch that is already typed: seller.bkk1 → manager.bkk1
    const branch = role.prefix.endsWith('.') ? username.match(/^(?:seller|manager)\.(.*)$/)?.[1] || '' : '';
    setUsername(role.prefix + branch);
    nameBox.current?.focus();
  };

  return (
    <div className="login-wrap">
      <div className="login">
        <div className="login-form">
          <div className="login-brand"><Coffee size={22} strokeWidth={2.3} /> BrewPulse</div>
          <h1>Hello again!</h1>
          <p className="login-lead">Sign in to start your shift</p>
          {notice && !error && <div className="form-info" role="status">{notice}</div>}
          <form ref={form} onSubmit={submit}>
            <label className="login-field">
              <span>Username</span>
              <div className="input"><input ref={nameBox} autoFocus required value={username} onChange={(e) => setUsername(e.target.value)}
                placeholder="seller.bkk1" autoComplete="username" autoCapitalize="none" spellCheck={false} /></div>
            </label>
            <label className="login-field">
              <span>Password</span>
              <PasswordInput required={!demo} value={password} onChange={setPassword} placeholder="Your password" autoComplete="current-password"
                onKeyUp={(e) => setCaps(!!e.getModifierState?.('CapsLock'))} />
            </label>
            <div className="login-row">
              {caps && <span className="caps">Caps Lock is on</span>}
              <button type="button" className="link" aria-expanded={help} onClick={() => setHelp(!help)}>Forgot password?</button>
            </div>
            {help && <div className="login-help" role="status">Sellers: ask your branch manager for a new account. Managers: ask the super admin. After 5 wrong tries, wait 5 minutes.</div>}
            {error && <div className="form-error" role="alert">{error}</div>}
            <button className="login-submit" disabled={busy}>{busy && <span className="btn-spin" />}{busy ? 'Signing in…' : 'Sign in'}</button>
          </form>
          <div className="login-or"><span>{demo ? 'Demo: sign in as' : 'I am a'}</span></div>
          <div className="login-roles">
            {ROLES.map((role) => <button type="button" key={role.label} onClick={() => pickRole(role)} disabled={busy}><role.icon size={20} />{role.label}</button>)}
          </div>
        </div>
        <LoginArt />
      </div>
    </div>
  );
}
