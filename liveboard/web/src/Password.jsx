import { useState } from 'react';
import { KeyRound } from 'lucide-react';
import { api } from './api';
import { Dialog, Field, Text } from './Form';

export default function PasswordDialog({ demo, onClose }) {
  const [f, setF] = useState({ current: '', next: '', again: '' });
  const [done, setDone] = useState(false);
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v }));
  const save = async () => {
    if (done) { onClose(); return; }
    if (f.next !== f.again) throw new Error('The two new passwords are not the same');
    if (demo) throw new Error('Demo mode has no passwords to change');
    await api('/api/me/password', { method: 'POST', body: { current: f.current, new: f.next } });
    setDone(true);
  };
  if (done) {
    return <Dialog key="done" title="Password changed" icon={KeyRound} submitLabel="Done" onClose={onClose} onSubmit={save} intro="Any other device signed in to this account has been signed out." />;
  }
  return (
    <Dialog title="Change your password" icon={KeyRound} submitLabel="Change password" onClose={onClose} onSubmit={save}>
      <Field label="Current password"><Text autoFocus required type="password" value={f.current} onChange={set('current')} autoComplete="current-password" /></Field>
      <Field label="New password (at least 8 characters)"><Text required type="password" minLength={8} value={f.next} onChange={set('next')} autoComplete="new-password" /></Field>
      <Field label="New password again"><Text required type="password" minLength={8} value={f.again} onChange={set('again')} autoComplete="new-password" /></Field>
    </Dialog>
  );
}
