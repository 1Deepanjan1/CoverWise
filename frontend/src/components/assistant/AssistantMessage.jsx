import { SupportCards, SupportFollowUp } from './SupportCards.jsx';

// One chat bubble. Assistant answers show source chips and thumbs feedback; support replies also show status
// cards, next steps and the options of a clarifying question.
export default function AssistantMessage({ message, onOpenSource, onRate, onPick, busy }) {
  const { role, text, pending, citations = [], refused, error, piiMasked, messageId, rating } = message;
  const cls = ['assistant-msg', `assistant-msg-${role}`, refused && 'is-refused', error && 'is-error'].filter(Boolean).join(' ');
  return (
    <li className={cls}>
      <div className="assistant-bubble">
        {pending && !text ? <span className="assistant-typing" aria-label="Assistant is answering">…</span> : text}
      </div>
      {piiMasked && (
        <p className="assistant-note">
          For your privacy, personal details you typed were removed before processing. Please don't share ID, phone or card numbers here.
        </p>
      )}
      <SupportCards cards={message.cards} />
      <SupportFollowUp nextSteps={message.nextSteps} clarification={message.clarification} onPick={onPick} disabled={busy} />
      {citations.length > 0 && (
        <div className="assistant-sources" aria-label="Sources">
          {citations.map((c) => (
            <button
              key={`${c.n}-${c.document_id}`}
              type="button"
              className="assistant-source"
              onClick={() => onOpenSource(c.document_id)}
              title={`Open ${c.title}`}
            >
              <span className="assistant-source-n">[{c.n}]</span> {c.title} · {c.section} · p.{c.page_from}
            </button>
          ))}
        </div>
      )}
      {role === 'assistant' && messageId && !refused && (
        <div className="assistant-feedback" role="group" aria-label="Was this answer helpful?">
          <button type="button" aria-pressed={rating === 1} onClick={() => onRate(message, 1)} aria-label="Helpful">
            👍
          </button>
          <button type="button" aria-pressed={rating === -1} onClick={() => onRate(message, -1)} aria-label="Not helpful">
            👎
          </button>
        </div>
      )}
    </li>
  );
}
