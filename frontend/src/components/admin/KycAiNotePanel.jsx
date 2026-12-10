import { Alert, Badge, Button } from '../ui.jsx';
import { OPEN_RUN } from '../../utils/agents.js';
import { AiBadge, AiUnavailable, BandBadge, EvidenceList, NextSteps, NoteBadge } from './agentUi.jsx';

const MANUAL = {
  CHECKS_PENDING: 'Automatic checks are still running, so there is no note yet. Run the AI review again once they finish.',
  MANUAL_CHECK: 'The automatic checks did not produce a usable result. Check the document by hand.',
  UNAVAILABLE: 'The AI KYC note is unavailable right now. Review the document and its checks manually.',
};

function Note({ kyc }) {
  if (kyc.status !== 'ASSESSED') {
    return <Alert tone="info"><p>{MANUAL[kyc.status] || MANUAL.UNAVAILABLE}</p></Alert>;
  }
  return (
    <div className="stack">
      <div className="row">
        <NoteBadge note={kyc.note} />
        <BandBadge band={kyc.band} label="identity risk" />
        {kyc.priority === 'HIGH' && <Badge tone="danger">Priority review</Badge>}
      </div>
      {kyc.explanation?.explained_by === 'model' && <p className="small">{kyc.explanation.text}</p>}
      {kyc.band === 'NOT_CHECKED' ? (
        <Alert tone="info">
          <p className="small">
            <strong>Identity check incomplete.</strong> The ID number could not be read, so it was not compared with
            other accounts. Only the uploaded file was compared, and it matched no other account. Read the number on
            the image before deciding.
          </p>
        </Alert>
      ) : (
        kyc.identity_reasons?.length > 0 && (
          <p className="small">Identity indicators: {kyc.identity_reasons.join('; ')}.</p>
        )
      )}
      {kyc.reasons?.length > 0 ? (
        <ul className="fraud-signals">
          {kyc.reasons.map((r) => (
            <li key={r.code} className="fraud-signal">
              <div className="row-between">
                <strong>{r.reason}</strong>
                <span className="small muted">{r.code}</span>
              </div>
              <EvidenceList items={r.evidence} />
            </li>
          ))}
        </ul>
      ) : (
        <p className="small muted">The automatic checks found nothing to follow up.</p>
      )}
      {kyc.missing_information?.length > 0 && (
        <p className="small"><strong>Missing information:</strong> {kyc.missing_information.join(', ')}.</p>
      )}
      <NextSteps steps={kyc.recommended_actions} />
    </div>
  );
}

/**
 * Admin-only, advisory AI KYC note for a submission (P2 KYC Verification Agent), built from the existing
 * automatic checks. It never verifies or rejects anyone. `check` = useKycNote() result.
 */
export default function KycAiNotePanel({ check, decided }) {
  const { run, loading, error, starting, start, close } = check;
  const kyc = run?.state?.kyc;
  const open = run && OPEN_RUN.includes(run.status);

  return (
    <section className="card stack" aria-labelledby="kyc-note-title">
      <div className="row-between">
        <h3 id="kyc-note-title" style={{ margin: 0 }}>AI KYC note</h3>
        <AiBadge />
      </div>
      {loading && <p className="small muted">Loading the latest note…</p>}
      {!loading && !run && <p className="small muted">No AI review has been prepared for this submission yet.</p>}
      {starting && <p className="small muted" role="status">Reading the automatic checks…</p>}
      {kyc && !starting && <Note kyc={kyc} />}
      <p className="small muted">
        Advisory only: it never verifies or rejects KYC, customers never see it, and identity data stays masked.
      </p>
      <AiUnavailable error={error} />
      <div className="row">
        {!open && (
          <Button size="sm" variant="secondary" onClick={start} loading={starting} disabled={loading || starting}>
            {run ? 'Prepare again' : 'Prepare AI review'}
          </Button>
        )}
        {run?.status === 'WAITING_REVIEW' && decided && (
          <>
            <Button size="sm" variant="secondary" onClick={() => close(true, 'Decision matched the AI note')}>Note matched my decision</Button>
            <Button size="sm" variant="secondary" onClick={() => close(false, 'Decision differed from the AI note')}>Note did not match</Button>
          </>
        )}
        {run?.status === 'WAITING_REVIEW' && !decided && (
          <span className="small muted">Decide below; then record whether the note matched.</span>
        )}
      </div>
    </section>
  );
}
