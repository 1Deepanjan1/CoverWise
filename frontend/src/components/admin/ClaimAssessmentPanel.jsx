import { Button } from '../ui.jsx';
import { AiBadge, AiUnavailable } from './agentUi.jsx';
import ClaimAssessmentDetails from './ClaimAssessmentDetails.jsx';
import { OPEN_RUN } from '../../utils/agents.js';

/**
 * Admin-only, advisory claim assessment (P3 Claim Assessment Agent): policy validity, cover, exclusions, amounts and
 * evidence from deterministic rules, cited policy wording and the fraud screen. It never approves, rejects or pays.
 * `assessment` = useClaimAssessment() result.
 */
export default function ClaimAssessmentPanel({ assessment }) {
  const { run, loading, error, starting, start, close } = assessment;
  const claim = run?.state?.claim;
  const open = run && OPEN_RUN.includes(run.status);

  return (
    <section className="card fraud-panel stack" aria-labelledby="claim-assessment-title">
      <div className="row-between">
        <h3 id="claim-assessment-title" style={{ margin: 0 }}>AI claim assessment</h3>
        <AiBadge />
      </div>
      {loading && <p className="small muted">Loading the latest assessment…</p>}
      {!loading && !run && <p className="small muted">No assessment has been prepared for this claim yet.</p>}
      {starting && <p className="small muted" role="status">Checking the policy, cover, amounts, documents and policy wording…</p>}
      {claim && !starting && <ClaimAssessmentDetails claim={claim} />}
      <p className="small muted">
        Advisory only: it never approves, rejects or pays a claim, customers never see it, and the decision is yours.
      </p>
      <AiUnavailable error={error} />
      <div className="row">
        {!open && (
          <Button size="sm" variant="secondary" onClick={start} loading={starting} disabled={loading || starting}>
            {run ? 'Prepare again' : 'Prepare AI assessment'}
          </Button>
        )}
        {run?.status === 'WAITING_REVIEW' && (
          <>
            <Button size="sm" variant="secondary" onClick={() => close(true, 'Assessment matched the decision')}>AI suggestion matched</Button>
            <Button size="sm" variant="secondary" onClick={() => close(false, 'Assessment differed from the decision')}>AI suggestion differed</Button>
          </>
        )}
      </div>
    </section>
  );
}
