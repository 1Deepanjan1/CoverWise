/* The body of an advisory claim assessment (P3), shared by Claims Review and AI Review. Presentational only. */
import { formatCurrency } from '../../utils/format.js';
import { GATE_LABELS } from '../../utils/agents.js';
import { Alert, Badge } from '../ui.jsx';
import { EvidenceList, NextSteps, SuggestionBadge } from './agentUi.jsx';

/** A passage of the policy wording a reason relies on. The quote is retrieved text, shown as data. */
function Citation({ c }) {
  return (
    <li>
      <span className="small"><strong>{c.title}</strong> — {c.section}{c.pages ? `, p. ${c.pages}` : ''}</span>
      {c.quote && <blockquote className="small muted" style={{ margin: '4px 0 0 12px' }}>“{c.quote}”</blockquote>}
    </li>
  );
}

function Reason({ r }) {
  return (
    <li className="fraud-signal">
      <div className="row-between">
        <strong className="small">{r.reason}</strong>
        <span className="small muted">{r.code}</span>
      </div>
      {r.next_step && <p className="small">{r.next_step}</p>}
      <EvidenceList items={r.evidence} />
      {r.citations?.length > 0 && (
        <ul aria-label="Policy wording" style={{ listStyle: 'none', paddingLeft: 0 }}>
          {r.citations.map((c) => <Citation key={c.ref} c={c} />)}
        </ul>
      )}
      {r.wording_topic && !r.citations?.length && (
        <p className="small muted">No matching policy wording was found for this point; confirm it in the policy document.</p>
      )}
    </li>
  );
}

function PayableRange({ range }) {
  if (!range) return null;
  const same = range.low === range.high;
  return (
    <div>
      <p className="small">
        <strong>If admissible, payable: </strong>
        {same ? formatCurrency(range.high) : `${formatCurrency(range.low)} – ${formatCurrency(range.high)}`}
      </p>
      {range.steps?.length > 1 && (
        <ol className="small muted">
          {range.steps.map((s) => (
            <li key={s.step}>{s.step}: {s.low === s.high ? formatCurrency(s.high) : `${formatCurrency(s.low)} – ${formatCurrency(s.high)}`}</li>
          ))}
        </ol>
      )}
    </div>
  );
}

function List({ title, items }) {
  if (!items?.length) return null;
  return <p className="small"><strong>{title}:</strong> {items.join('; ')}.</p>;
}

/** `claim` = run.state.claim (copied from claims-service's deterministic assessment plus cited wording). */
export default function ClaimAssessmentDetails({ claim }) {
  if (claim.status === 'UNAVAILABLE') {
    return <Alert tone="warning"><p>The claim assessment is unavailable right now. Review the claim, documents and policy manually.</p></Alert>;
  }
  if (claim.status === 'DOCUMENTS_PENDING') {
    return <Alert tone="info"><p>Document checks are still running. Prepare the AI assessment again once they finish.</p></Alert>;
  }
  const lowered = claim.suggestion !== claim.rules_suggestion;
  return (
    <div className="stack">
      <div className="row">
        <SuggestionBadge suggestion={claim.suggestion} />
        {claim.fraud_band && <Badge tone={claim.fraud_band === 'HIGH' ? 'danger' : 'neutral'}>Fraud screen: {claim.fraud_band}</Badge>}
        {claim.priority === 'HIGH' && <Badge tone="danger">Priority review</Badge>}
      </div>
      {claim.explanation?.explained_by === 'model' && <p className="small">{claim.explanation.text}</p>}
      {claim.quality_gate?.length > 0 && (
        <Alert tone="warning">
          <p>
            {lowered && <>The rules suggested <strong>{claim.rules_suggestion}</strong>; the quality checks lowered it to needs information. </>}
            {claim.quality_gate.map((g) => `${GATE_LABELS[g.rule] || g.rule}: ${g.reason}`).join(' ')}
          </p>
        </Alert>
      )}
      <PayableRange range={claim.payable_range} />
      <List title="Missing evidence" items={claim.missing_evidence} />
      <List title="Inconsistencies" items={claim.inconsistencies} />
      {claim.reasons?.length > 0 && <ul className="fraud-signals">{claim.reasons.map((r) => <Reason key={`${r.code}-${r.reason}`} r={r} />)}</ul>}
      {claim.coverage && !claim.coverage.cover_cited && (
        <p className="small muted">No policy wording confirming the cover was found. The agent does not assume cover.</p>
      )}
      <NextSteps steps={claim.recommended_actions} />
    </div>
  );
}
