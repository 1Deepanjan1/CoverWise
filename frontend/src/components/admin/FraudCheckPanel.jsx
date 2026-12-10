import { Alert, Badge, Button } from '../ui.jsx';
import { AiUnavailable } from './agentUi.jsx';

const BAND_TONES = { HIGH: 'danger', MEDIUM: 'warning', LOW: 'success' };
const OPEN = ['RUNNING', 'WAITING_REVIEW'];

function evidenceLabel(item) {
  return `${item.type} ${item.ref}${item.detail ? ` — ${item.detail}` : ''}`;
}

function Signal({ signal }) {
  return (
    <li className="fraud-signal">
      <div className="row-between">
        <strong>{signal.title}</strong>
        <span className="small muted">+{signal.points}</span>
      </div>
      <p className="small">{signal.reason}</p>
      {signal.evidence?.length > 0 && (
        <ul className="small muted" aria-label="Evidence">
          {signal.evidence.map((e) => <li key={`${e.type}-${e.ref}-${e.detail}`}>{evidenceLabel(e)}</li>)}
        </ul>
      )}
    </li>
  );
}

function Assessment({ fraud }) {
  if (fraud.status !== 'SCORED') {
    return (
      <Alert tone="warning">
        <p>The fraud score is unavailable right now. Review the documents and claim history manually.</p>
      </Alert>
    );
  }
  return (
    <div className="stack">
      <div className="row">
        <Badge tone={BAND_TONES[fraud.band]}>{fraud.band} risk</Badge>
        <span className="small">Score {fraud.score} of {fraud.max_score ?? 100}</span>
        {fraud.escalated && <Badge tone="danger">Priority review</Badge>}
      </div>
      {/* the template explanation repeats the signals listed below; show only a model-written (grounded) one */}
      {fraud.explanation?.explained_by === 'model' && <p className="small">{fraud.explanation.text}</p>}
      {fraud.signals.length > 0 && (
        <ul className="fraud-signals">{fraud.signals.map((s) => <Signal key={s.code} signal={s} />)}</ul>
      )}
      {fraud.recommended_actions?.length > 0 && (
        <div>
          <strong className="small">Suggested next steps</strong>
          <ul className="small">{fraud.recommended_actions.map((a) => <li key={a}>{a}</li>)}</ul>
        </div>
      )}
    </div>
  );
}

/**
 * Admin-only, advisory fraud-risk check for a claim (P1 Fraud Detection Agent). The score comes from
 * deterministic rules; the text explains it. It never approves, rejects or delays the claim.
 * `check` = useFraudCheck() result.
 */
export default function FraudCheckPanel({ check }) {
  const { run, loading, error, starting, start, close } = check;
  const fraud = run?.state?.fraud;
  const open = run && OPEN.includes(run.status);

  return (
    <section className="card fraud-panel stack" aria-labelledby="fraud-panel-title">
      <div className="row-between">
        <h3 id="fraud-panel-title" style={{ margin: 0 }}>Fraud risk check</h3>
        <Badge tone="accent">AI suggestion · advisory</Badge>
      </div>
      {loading && <p className="small muted">Loading the latest check…</p>}
      {!loading && !run && <p className="small muted">No check has been run for this claim yet.</p>}
      {starting && <p className="small muted" role="status">Checking documents, timing, history, amounts and identity…</p>}
      {fraud && !starting && <Assessment fraud={fraud} />}
      <p className="small muted">
        Advisory only: it never approves, rejects or delays a claim, customers never see it, and the decision is yours.
      </p>
      <AiUnavailable error={error} />
      <div className="row">
        {!open && (
          <Button size="sm" variant="secondary" onClick={start} loading={starting} disabled={loading || starting}>
            {run ? 'Run again' : 'Run fraud check'}
          </Button>
        )}
        {run?.status === 'WAITING_REVIEW' && (
          <>
            <Button size="sm" variant="secondary" onClick={() => close(true, 'Signals relevant to the review')}>Signals were relevant</Button>
            <Button size="sm" variant="secondary" onClick={() => close(false, 'Signals not a concern')}>Not a concern</Button>
          </>
        )}
      </div>
    </section>
  );
}
