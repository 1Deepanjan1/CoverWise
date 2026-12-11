import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Button } from '../ui.jsx';
import AssistantMessage from './AssistantMessage.jsx';

const SUGGESTIONS = [
  'What is the waiting period for pre-existing diseases?',
  'What is not covered under this plan?',
  'Which documents do I need for a hospitalisation claim?',
];
const SUPPORT_SUGGESTIONS = [
  'Where is my claim?',
  'Did my last payment go through?',
  'What is my KYC status?',
  'What is the waiting period for pre-existing diseases?',
];

export default function AssistantPanel({ chat, scopeLabel, signedIn, loginHref, onClose }) {
  const [text, setText] = useState('');
  const [sourceError, setSourceError] = useState('');
  const [confirmClear, setConfirmClear] = useState(false);
  const listRef = useRef(null);
  const inputRef = useRef(null);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);
  useEffect(() => {
    listRef.current?.lastElementChild?.scrollIntoView?.({ block: 'end' });
  }, [chat.messages]);

  function submit(e) {
    e.preventDefault();
    if (!text.trim() || chat.busy) return;
    chat.send(text);
    setText('');
  }

  async function openSource(id) {
    setSourceError('');
    try {
      await chat.openSource(id);
    } catch (err) {
      setSourceError(err.message || 'Could not open the document.');
    }
  }

  return (
    <section className="assistant-panel" role="dialog" aria-label="Ask CoverWise" onKeyDown={(e) => e.key === 'Escape' && onClose()}>
      <header className="assistant-head">
        <div>
          <h2>Ask CoverWise</h2>
          <p className="small muted">{scopeLabel}</p>
        </div>
        <div className="assistant-head-actions">
          {signedIn && chat.support && (
            <Button variant="ghost" size="sm" onClick={chat.escalate} disabled={chat.busy}>Talk to a person</Button>
          )}
          <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close assistant">✕</Button>
        </div>
      </header>
      {signedIn && (
        <div className="assistant-tools" role="toolbar" aria-label="Chat options">
          <Button variant="secondary" size="sm" onClick={chat.reset} disabled={chat.busy || chat.messages.length === 0}>New chat</Button>
          {chat.support && (
            <Button variant="ghost" size="sm" onClick={() => setConfirmClear(true)} disabled={chat.busy} aria-expanded={confirmClear}>
              Clear chat history
            </Button>
          )}
        </div>
      )}
      {confirmClear && (
        <div className="assistant-confirm" role="group" aria-label="Clear chat history?">
          <p>Delete all your saved Ask CoverWise conversations? Open support requests stay with our team.</p>
          <div className="assistant-confirm-actions">
            <Button variant="danger" size="sm" loading={chat.busy} onClick={async () => { await chat.clearHistory(); setConfirmClear(false); }}>
              Yes, clear history
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setConfirmClear(false)} disabled={chat.busy}>Cancel</Button>
          </div>
        </div>
      )}
      {chat.notice && (
        <p className={`assistant-note assistant-notice${chat.notice.error ? ' is-error' : ''}`} role="status">{chat.notice.text}</p>
      )}

      {!signedIn ? (
        <div className="assistant-empty">
          <p>Sign in to ask questions about plan coverage, exclusions and claims. Answers come from the policy documents, with page references.</p>
          <Link className="btn btn-primary" to={loginHref}>Sign in</Link>
        </div>
      ) : (
        <>
          <ol className="assistant-list" ref={listRef} aria-live="polite">
            {chat.messages.length === 0 && (
              <li className="assistant-empty">
                {chat.support ? (
                  <p>Ask about your claims, policies, payments or KYC, or about what a plan covers. Policy answers come from the CoverWise documents, with the source. I can look things up but I can’t change anything.</p>
                ) : (
                  <p>Ask about coverage, waiting periods, exclusions or how to claim. I answer only from CoverWise policy documents and show the source.</p>
                )}
                <div className="assistant-suggestions">
                  {(chat.support ? SUPPORT_SUGGESTIONS : SUGGESTIONS).map((s) => (
                    <button key={s} type="button" className="chip" onClick={() => chat.send(s)}>{s}</button>
                  ))}
                </div>
              </li>
            )}
            {chat.messages.map((m) => (
              <AssistantMessage key={m.id} message={m} onOpenSource={openSource} onRate={chat.rate} onPick={chat.send} busy={chat.busy} />
            ))}
          </ol>
          {sourceError && <p className="assistant-note is-error" role="alert">{sourceError}</p>}
          <form className="assistant-form" onSubmit={submit}>
            <label htmlFor="assistant-input" className="sr-only">Your question</label>
            <textarea
              id="assistant-input"
              ref={inputRef}
              rows={2}
              maxLength={2000}
              value={text}
              placeholder={chat.support ? 'Ask about your claims, policies or cover…' : 'Ask about this plan…'}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) submit(e);
              }}
            />
            <Button type="submit" loading={chat.busy} disabled={!text.trim()}>Send</Button>
          </form>
          <p className="assistant-disclaimer">AI answers can be incomplete. The policy wording always applies, and claims are decided by CoverWise staff.{chat.support && ' Choose “Talk to a person” any time.'}</p>
        </>
      )}
    </section>
  );
}
