import { useEffect, useRef, useState } from 'react';
import { ChevronDown, KeyRound, LogOut, Send } from 'lucide-react';
import { branchColor } from './components';
import { useEscape } from './Form';

const initials = (name) => name.split(' ').map((w) => w[0]).join('').slice(0, 2).toUpperCase();

/** The signed-in person, and everything they can do to their own account. */
export default function AccountMenu({ user, onTelegram, onPassword, onLogout }) {
  const [open, setOpen] = useState(false);
  const root = useRef(null);
  const trigger = useRef(null);
  useEscape(() => { setOpen(false); trigger.current?.focus(); }, open);
  useEffect(() => {
    if (!open) return undefined;
    const outside = (e) => { if (!root.current?.contains(e.target)) setOpen(false); };
    document.addEventListener('pointerdown', outside);
    return () => document.removeEventListener('pointerdown', outside);
  }, [open]);

  const pick = (action) => () => { setOpen(false); action(); };
  const role = `${user.role_label}${user.branch_code ? ` · ${user.branch_code}` : ''}`;
  return (
    <div className="me" ref={root}>
      <button ref={trigger} type="button" className="me-btn" onClick={() => setOpen(!open)} aria-expanded={open} aria-label={`Your account: ${user.full_name}`}>
        <span className="avatar" style={{ '--c': user.branch_code ? branchColor(user.branch_code) : 'var(--accent)' }}>{initials(user.full_name)}</span>
        <span className="me-text"><b>{user.full_name}</b><small>{role}</small></span>
        <ChevronDown size={15} className="me-chevron" />
      </button>
      {open && (
        <div className="me-menu">
          <div className="me-card"><b>{user.full_name}</b><small>{role}</small><code>{user.username}</code></div>
          <button type="button" onClick={pick(onPassword)}><KeyRound size={16} /> Change password</button>
          <button type="button" onClick={pick(onTelegram)}><Send size={16} /> Telegram</button>
          <hr />
          <button type="button" className="danger" onClick={pick(onLogout)}><LogOut size={16} /> Sign out</button>
        </div>
      )}
    </div>
  );
}
