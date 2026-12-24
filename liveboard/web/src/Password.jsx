import { useState } from 'react';
import { Check, Circle, KeyRound } from 'lucide-react';
import { api } from './api';
import { Dialog, Field, PasswordInput } from './Form';

export default function PasswordDialog({ demo, onClose }) {
  const [f, setF] = useState({ current: '', next: '', again: '' });
  const [done, setDone] = useState(false);
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v }));
  const rules = [
    ['At least 8 characters', f.next.length >= 8],
    ['Different from your current password', f.next !== '' && f.next !== f.current],
    ['Both new passwords match', f.next !== '' && f.next === f.again],
  ];
  const save = async () => {
    if (demo) throw new Error('Demo mode has no passwords to change');
    await api('/api/me/password', { method: 'POST', body: { current: f.current, new: f.next } });
    setDone(true);
  };
  if (done) {
    return <Dialog key="done" title="Password changed" icon={Check} submitLabel="Done" cancel={false} onClose={onClose} onSubmit={onClose} intro="Use the new password next time you sign in. Your other devices have been signed out, and Telegram is disconnected." />;
  }
  return (
    <Dialog title="Change your password" icon={KeyRound} submitLabel="Change password" onClose={onClose} onSubmit={save}
      ready={f.current !== '' && rules.every(([, ok]) => ok)}
      intro={demo ? 'Demo mode has no real accounts, so nothing can be saved here.' : 'This signs out your other devices and disconnects Telegram. You stay signed in here.'}>
      <Field label="Current password"><PasswordInput autoFocus required value={f.current} onChange={set('current')} autoComplete="current-password" /></Field>
      <Field label="New password"><PasswordInput required minLength={8} value={f.next} onChange={set('next')} autoComplete="new-password" /></Field>
      <Field label="New password again"><PasswordInput required minLength={8} value={f.again} onChange={set('again')} autoComplete="new-password" /></Field>
      <ul className="rules">
        {rules.map(([text, ok]) => <li key={text} className={ok ? 'met' : ''}>{ok ? <Check size={14} aria-label="Done:" /> : <Circle size={14} aria-label="Still needed:" />} {text}</li>)}
      </ul>
    </Dialog>
  );
}
