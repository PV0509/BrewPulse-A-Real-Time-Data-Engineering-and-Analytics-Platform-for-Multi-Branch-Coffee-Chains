import { useState } from 'react';
import { Coffee, Crown, Lock, LogIn, Store, User } from 'lucide-react';

const QUICK = [
  { username: 'head.manager', icon: Crown, title: 'Head manager', text: 'All 6 branches · query · delete · every report' },
  { username: 'manager.rvf', icon: Store, title: 'Branch manager · RVF', text: 'Riverside only · query · delete · RVF reports' },
  { username: 'seller.rvf', icon: User, title: 'Seller · RVF', text: 'Riverside live board only' },
];

export default function Login({ onLogin, demo }) {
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
      <div className="login card">
        <div className="login-brand">
          <div className="logo"><Coffee size={22} strokeWidth={2.4} /></div>
          <div>
            <h1>Brew<span>Pulse</span></h1>
            <div className="muted small">Operations for 6 coffee branches</div>
          </div>
        </div>
        <form onSubmit={submit}>
          <label className="field">
            <span>Username</span>
            <div className="input"><User size={16} /><input autoFocus value={username} onChange={(e) => setUsername(e.target.value)}
              placeholder="e.g. manager.bkk1" autoComplete="username" /></div>
          </label>
          <label className="field">
            <span>Password</span>
            <div className="input"><Lock size={16} /><input type="password" value={password} onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••" autoComplete="current-password" /></div>
          </label>
          {error && <div className="form-error">{error}</div>}
          <button className="btn primary wide" disabled={busy || !username || (!demo && !password)}>
            <LogIn size={16} /> {busy ? 'Signing in…' : 'Sign in'}
          </button>
        </form>
        {demo && (
          <div className="quick">
            <div className="quick-title">Demo mode: no backend, so pick a role</div>
            {QUICK.map(({ username: u, icon: Icon, title, text }) => (
              <button key={u} className="quick-btn" onClick={(e) => submit(e, u)} disabled={busy}>
                <span className="quick-icon"><Icon size={16} /></span>
                <span><b>{title}</b><small>{text}</small></span>
              </button>
            ))}
          </div>
        )}
        <p className="login-foot muted small">Accounts: <code>head.manager</code>, <code>manager.&lt;branch&gt;</code>, <code>seller.&lt;branch&gt;</code></p>
      </div>
    </div>
  );
}
