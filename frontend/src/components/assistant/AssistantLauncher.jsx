import { useState } from 'react';
import { matchPath, useLocation } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { useAssistantChat } from '../../hooks/useAssistantChat.js';
import { scopeFromLocation } from '../../utils/assistantScope.js';
import AssistantPanel from './AssistantPanel.jsx';

const HIDDEN_ON = ['/login', '/register', '/checkout/:policyId', '/admin'];

export default function AssistantLauncher() {
  const { pathname, search } = useLocation();
  const { user } = useAuth();
  const [open, setOpen] = useState(false);
  const chat = useAssistantChat();

  if (HIDDEN_ON.some((p) => matchPath(p, pathname))) return null;
  const { scope, label } = scopeFromLocation(pathname, search);
  const ask = { ...chat, send: (text) => chat.send(text, scope) };

  return (
    <>
      {open && (
        <AssistantPanel
          chat={ask}
          scopeLabel={label}
          signedIn={Boolean(user)}
          loginHref={`/login?next=${encodeURIComponent(pathname + search)}`}
          onClose={() => setOpen(false)}
        />
      )}
      <button
        type="button"
        className="assistant-fab"
        aria-expanded={open}
        aria-label={open ? 'Close Ask CoverWise' : 'Open Ask CoverWise'}
        onClick={() => setOpen((o) => !o)}
      >
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z" />
        </svg>
        <span>Ask CoverWise</span>
      </button>
    </>
  );
}
