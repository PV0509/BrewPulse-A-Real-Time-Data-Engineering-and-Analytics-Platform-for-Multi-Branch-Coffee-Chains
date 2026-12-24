import { useEffect, useState } from 'react';
import { Send, X } from 'lucide-react';
import { api } from './api';
import { useEscape } from './Form';

/** Connects this account to the Telegram bot with a one-time code. */
export default function TelegramDialog({ demo, onClose }) {
  useEscape(onClose);
  const [state, setState] = useState(null);
  const [code, setCode] = useState(null);
  const [error, setError] = useState('');
  const load = () => api('/api/me/telegram').then((s) => { setState(s); setError(''); }).catch((e) => setError(e.message));

  useEffect(() => {
    if (demo) { setState({ bot: null, linked: false }); return undefined; }
    load();
    const id = setInterval(load, 2000); // notices when the code has been sent to the bot
    return () => clearInterval(id);
  }, [demo]);

  const run = (path, after) => async () => {
    try { after(await api(path, { method: 'POST', body: {} })); setError(''); load(); } catch (e) { setError(e.message); }
  };
  const getCode = run('/api/me/telegram/code', setCode);
  const disconnect = run('/api/me/telegram/disconnect', () => setCode(null));

  let body = <p className="muted">Checking…</p>;
  let action = null;
  if (state?.linked) {
    body = <p className="muted">Your account is connected{state.bot && <> to <b>@{state.bot}</b></>}. Open the chat on your phone and press a button there.</p>;
    action = <button type="button" className="btn ghost" onClick={disconnect}>Disconnect</button>;
  } else if (demo || (state && !state.bot)) {
    body = <p className="muted">{demo ? 'Demo mode cannot connect to Telegram.' : 'The Telegram bot is not running. It needs TELEGRAM_BOT_TOKEN in the .env file.'}</p>;
  } else if (state && code) {
    body = (
      <>
        <p className="muted">Send this code to <b>@{state.bot}</b> in Telegram. It works once, for {code.minutes} minutes.</p>
        <div className="tg-code">{code.code}</div>
        <p className="muted small">Waiting for your message…</p>
      </>
    );
    action = <a className="btn primary" href={`https://t.me/${state.bot}?start=${code.code}`} target="_blank" rel="noreferrer"><Send size={15} /> Open Telegram</a>;
  } else if (state) {
    body = <p className="muted">See your sales and orders and handle refunds from your phone. You get a one-time code to send to <b>@{state.bot}</b>. Never type your password in Telegram.</p>;
    action = <button type="button" className="btn primary" onClick={getCode}>Get a code</button>;
  }
  return (
    <div className="modal-back">
      <div className="modal card" role="dialog" aria-label="Telegram">
        <button type="button" className="icon-btn close" onClick={onClose} aria-label="Close"><X size={16} /></button>
        <div className="modal-icon add"><Send size={20} /></div>
        <h3>{state?.linked ? 'Telegram is connected' : 'Connect Telegram'}</h3>
        {body}
        {error && <div className="form-error">{error}</div>}
        <div className="modal-actions">
          <button type="button" className="btn ghost" onClick={onClose}>Close</button>
          {action}
        </div>
      </div>
    </div>
  );
}
