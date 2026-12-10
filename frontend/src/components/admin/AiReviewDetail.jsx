import { useState } from 'react';
import StatusBadge from '../StatusBadge.jsx';
import { AsyncView, Badge, Button, ErrorMessage, FormField, Modal } from '../ui.jsx';
import { KIND_LABELS, subjectLabel } from '../../utils/agents.js';
import { AiBadge, BandBadge, NextSteps, NoteBadge } from './agentUi.jsx';
import ClaimAssessmentDetails from './ClaimAssessmentDetails.jsx';

const DECIDE_WHERE = {
  kyc_review: 'Decide on the KYC tab first (Verify or Reject).',
  claim_review: 'Decide on the Claims review tab first.',
  fraud_screen: 'Decide on the Claims review tab first, if a decision is needed.',
};

function Section({ title, children }) {
  return (
    <section className="stack">
      <h3 style={{ margin: 0, fontSize: '1rem' }}>{title}</h3>
      {children}
    </section>
  );
}

function Assessment({ state }) {
  const { kyc, fraud, draft } = state;
  return (
    <Section title="Agent assessment">
      <div className="row">
        {kyc && <NoteBadge note={kyc.note} />}
        {kyc && <BandBadge band={kyc.band} label="identity risk" />}
        {fraud?.band && <BandBadge band={fraud.band} />}
        {fraud?.score != null && <span className="small">Fraud score {fraud.score} of {fraud.max_score ?? 100}</span>}
        {draft?.priority === 'HIGH' && <Badge tone="danger">Priority review</Badge>}
      </div>
      {draft?.points?.length > 0 && (
        <ul className="small">
          {draft.points.map((p) => (
            <li key={p.text}>
              {p.text} {p.evidence && <span className="muted">[{p.evidence}]</span>}
            </li>
          ))}
        </ul>
      )}
      {kyc?.missing_information?.length > 0 && <p className="small"><strong>Missing information:</strong> {kyc.missing_information.join(', ')}.</p>}
      <NextSteps steps={draft?.next_steps} />
    </Section>
  );
}

function ClaimSection({ claim }) {
  if (!claim) return null;
  return <Section title="Claim assessment"><ClaimAssessmentDetails claim={claim} /></Section>;
}

function Findings({ findings }) {
  if (!findings?.length) return <Section title="Findings"><p className="small muted">No findings.</p></Section>;
  return (
    <Section title="Findings">
      <ul className="fraud-signals">
        {findings.map((f) => (
          <li key={f.id} className="fraud-signal">
            <div className="row-between">
              <strong className="small">{f.message}</strong>
              <span className="small muted">{f.code} · {f.severity}</span>
            </div>
          </li>
        ))}
      </ul>
    </Section>
  );
}

function Evidence({ results, trace }) {
  return (
    <Section title="Supporting evidence">
      <p className="small muted">Read-only tool calls the agents made. Contents stay masked and are not shown here.</p>
      <ul className="small">
        {(results || []).map((r, i, all) => (
          <li key={r.call_id}>
            <code>{r.tool}</code> — {r.ok ? 'collected' : `failed (${r.error})`}
            {all.slice(0, i).some((p) => p.tool === r.tool) && ' again, to record the decision made'}
          </li>
        ))}
      </ul>
      {trace?.length > 0 && (
        <details>
          <summary className="small">How the agents routed this case</summary>
          <ol className="small">{trace.map((t) => <li key={t.id}>{t.from} → {t.to}: {t.reason}</li>)}</ol>
        </details>
      )}
    </Section>
  );
}

function Outcome({ task, run, onClose }) {
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const hitl = run.state?.hitl;

  if (run.status !== 'WAITING_REVIEW') {
    return (
      <Section title="Review outcome">
        <div className="row">
          {hitl?.observed_outcome && <StatusBadge status={hitl.observed_outcome} />}
          {hitl?.agreed != null && <span className="small">{hitl.agreed ? 'The reviewer agreed with the AI suggestion.' : 'The reviewer differed from the AI suggestion.'}</span>}
          {!hitl && <StatusBadge status={run.status} />}
        </div>
        {hitl?.note && <p className="small muted">Note: {hitl.note}</p>}
      </Section>
    );
  }

  async function submit(agreed) {
    setBusy(true);
    setError(null);
    try {
      await onClose(agreed, note.trim());
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Section title="Review outcome">
      <p className="small">
        {DECIDE_WHERE[task.kind]} Closing this task records what you decided and whether the AI suggestion matched; it
        does not decide anything itself.
      </p>
      <FormField label="Note (optional)">
        <textarea rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
      </FormField>
      <ErrorMessage error={error} />
      <div className="row">
        <Button size="sm" variant="secondary" onClick={() => submit(true)} disabled={busy}>AI suggestion matched</Button>
        <Button size="sm" variant="secondary" onClick={() => submit(false)} disabled={busy}>AI suggestion differed</Button>
      </div>
    </Section>
  );
}

/** One advisory review task with its findings, evidence and outcome. `detail` = useAsync(getAgentRun) state. */
export default function AiReviewDetail({ task, detail, onClose, onDismiss }) {
  return (
    <Modal title={`${KIND_LABELS[task.kind] || task.kind} — ${subjectLabel(task)}`} onClose={onDismiss}>
      <div className="stack">
        <div className="row-between">
          <AiBadge />
          <StatusBadge status={task.status === 'OPEN' ? 'UNDER_REVIEW' : 'RESOLVED'} />
        </div>
        <AsyncView state={detail} loadingLabel="Loading the agent run…" isEmpty={(d) => !d}>
          {(run) => (
            <>
              <Assessment state={run.state || {}} />
              <ClaimSection claim={run.state?.claim} />
              <Findings findings={run.state?.findings} />
              <Evidence results={run.state?.tool_results} trace={run.state?.trace} />
              <Outcome task={task} run={run} onClose={onClose} />
            </>
          )}
        </AsyncView>
        <p className="small muted">
          Advisory only: agents never approve, reject or verify anything, and customers never see these assessments.
        </p>
      </div>
    </Modal>
  );
}
