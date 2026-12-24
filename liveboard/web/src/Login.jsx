import { useState } from 'react';
import cafe from './assets/login.webp';
import { Coffee, Lock, LogIn, User } from 'lucide-react';
import { PasswordInput } from './Form';

const QUICK = [
  { username: 'super.admin', title: 'Super admin', text: 'Everything, every branch, plus add branches and managers' },
  { username: 'manager.rvf', title: 'Branch manager · RVF', text: 'Riverside only · take orders · query · delete · RVF reports' },
  { username: 'seller.rvf', title: 'Seller · RVF', text: 'Take orders and ask for refunds' },
];

export default function Login({ onLogin, demo, notice }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (e, as) => {
    e?.preventDefault();
    setBusy(true); setError('');
    try { await onLogin(as || username, as ? 'demo' : password); } catch (err) { setError(err.message); } finally { setBusy(false); }
  };

  return (
    <div className="login-wrap">
      <div className="login-photo" style={{ backgroundImage: `url(${cafe})` }} />
      <div className="login-side">
      <div className="login card">
        <div className="login-brand">
          <div className="logo"><Coffee size={22} strokeWidth={2.4} /></div>
          <div>
            <h1>BrewPulse</h1>
            <div className="muted small">Staff sign-in</div>
          </div>
        </div>
        {notice && !error && <div className="form-info" role="status">{notice}</div>}
        <form onSubmit={submit}>
          <label className="field">
            <span>Username</span>
            <div className="input"><User size={16} /><input autoFocus value={username} onChange={(e) => setUsername(e.target.value)}
              placeholder="e.g. manager.bkk1" autoComplete="username" /></div>
          </label>
          <label className="field">
            <span>Password</span>
            <PasswordInput icon={Lock} value={password} onChange={setPassword}
              placeholder="••••••••" autoComplete="current-password" />
          </label>
          {error && <div className="form-error">{error}</div>}
          <button className="btn primary wide" disabled={busy || !username || (!demo && !password)}>
            <LogIn size={16} /> {busy ? 'Signing in…' : 'Sign in'}
          </button>
        </form>
        {demo && (
          <div className="quick">
            <div className="quick-title">Demo mode: no backend, so pick a role</div>
            {QUICK.map(({ username: u, title, text }) => (
              <button key={u} className="quick-btn" onClick={(e) => submit(e, u)} disabled={busy}>
                <b>{title}</b><small>{text}</small>
              </button>
            ))}
          </div>
        )}
        <p className="login-foot muted small">Accounts: <code>super.admin</code>, <code>manager.&lt;branch&gt;</code>, <code>seller.&lt;branch&gt;</code></p>
      </div>
      </div>
    </div>
  );
}
