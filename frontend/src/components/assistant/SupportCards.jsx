import { Link } from 'react-router-dom';
import StatusBadge from '../StatusBadge.jsx';

const TYPE_LABELS = { claim: 'Claim', policy: 'Policy', payment: 'Payment', kyc: 'KYC', escalation: 'Support request' };

/** Status cards in a support reply: the customer's own claims, policies, payments, KYC or support request. */
export function SupportCards({ cards }) {
  if (!cards?.length) return null;
  return (
    <ul className="support-cards" aria-label="Your records">
      {cards.map((c) => {
        const body = (
          <>
            <span className="support-card-type">{TYPE_LABELS[c.type] || c.type}</span>
            <span className="support-card-label">{c.label}</span>
            {c.status && <StatusBadge status={c.status} />}
            {c.detail && <span className="support-card-detail small muted">{c.detail}</span>}
          </>
        );
        return (
          <li key={`${c.type}-${c.id ?? c.label}`} className="support-card">
            {c.href ? <Link to={c.href} className="support-card-link">{body}</Link> : <div className="support-card-link">{body}</div>}
          </li>
        );
      })}
    </ul>
  );
}

/** Next steps and a clarifying question (each option is a button that answers it). */
export function SupportFollowUp({ nextSteps, clarification, onPick, disabled }) {
  return (
    <>
      {nextSteps?.length > 0 && (
        <div className="support-next">
          <p className="small"><strong>Next steps</strong></p>
          <ul>{nextSteps.map((s) => <li key={s} className="small">{s}</li>)}</ul>
        </div>
      )}
      {clarification?.options?.length > 0 && (
        <div className="assistant-suggestions" role="group" aria-label={clarification.question}>
          {clarification.options.map((o) => (
            <button key={o} type="button" className="chip" disabled={disabled} onClick={() => onPick(o)}>{o}</button>
          ))}
        </div>
      )}
    </>
  );
}
