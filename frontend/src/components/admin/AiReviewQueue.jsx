import { formatDateTime } from '../../utils/format.js';
import StatusBadge from '../StatusBadge.jsx';
import { Badge, Button } from '../ui.jsx';
import { KIND_LABELS, REVIEW_BANDS, REVIEW_KINDS, REVIEW_STATUSES, subjectLabel } from '../../utils/agents.js';
import { BandBadge, NoteBadge, SuggestionBadge } from './agentUi.jsx';

function Outcome({ task }) {
  if (task.status === 'OPEN') return <span className="small muted">Awaiting your decision</span>;
  return (
    <div className="row">
      {task.observed_outcome && <StatusBadge status={task.observed_outcome} />}
      {task.agreed != null && <span className="small muted">{task.agreed ? 'agreed with AI' : 'differed from AI'}</span>}
    </div>
  );
}

/** Filters for the AI review queue (status, kind, risk band). */
export function AiReviewFilters({ filters, onFilter }) {
  return (
    <div className="row" style={{ marginBottom: 16, gap: 16 }}>
      {[
        ['status', 'Show', REVIEW_STATUSES],
        ['kind', 'Kind', REVIEW_KINDS],
        ['band', 'Risk', REVIEW_BANDS],
      ].map(([key, label, options]) => (
          <div className="field" key={key} style={{ minWidth: 170 }}>
            <label htmlFor={`ai-${key}`}>{label}</label>
            <select id={`ai-${key}`} value={filters[key]} onChange={(e) => onFilter(key, e.target.value)}>
              {options.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
            </select>
          </div>
        ))}
    </div>
  );
}

/** Table of advisory review tasks. Presentational: the page owns the data (useAiReview). */
export default function AiReviewQueue({ tasks, onOpen }) {
  return (
    <div className="table-wrap">
          <table className="table">
            <caption className="sr-only">AI review tasks</caption>
            <thead>
              <tr><th>Case</th><th>Subject</th><th>AI suggestion</th><th>Priority</th><th>Created</th><th>Outcome</th><th>Actions</th></tr>
            </thead>
            <tbody>
              {tasks.map((t) => (
                <tr key={t.id}>
                  <td>{KIND_LABELS[t.kind] || t.kind}</td>
                  <td>{subjectLabel(t)}</td>
                  <td>
                    <div className="row">
                      <SuggestionBadge suggestion={t.claim_suggestion} />
                      <NoteBadge note={t.kyc_note} />
                      <BandBadge band={t.risk_band} label={t.kind === 'kyc_review' ? 'identity risk' : 'risk'} />
                      {!t.kyc_note && !t.risk_band && !t.claim_suggestion && <span className="small muted">Evidence summary</span>}
                    </div>
                  </td>
                  <td>{t.priority === 'HIGH' ? <Badge tone="danger">High</Badge> : <span className="small muted">Normal</span>}</td>
                  <td>{formatDateTime(t.created_at)}</td>
                  <td><Outcome task={t} /></td>
                  <td>
                    <Button size="sm" variant="secondary" onClick={() => onOpen(t)} aria-label={`Open ${KIND_LABELS[t.kind] || t.kind} for ${subjectLabel(t)}`}>
                      {t.status === 'OPEN' ? 'Review' : 'View'}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
    </div>
  );
}
