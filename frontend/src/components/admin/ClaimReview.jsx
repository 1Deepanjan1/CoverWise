import { useState } from 'react';
import { needsAttention } from '../../utils/claimDocuments.js';
import { formatCurrency, formatDate, humanize } from '../../utils/format.js';
import ClaimTimeline from '../ClaimTimeline.jsx';
import StatusBadge from '../StatusBadge.jsx';
import { Alert, Button, ErrorMessage, FormField, Modal } from '../ui.jsx';
import ClaimDocumentsReview from './ClaimDocumentsReview.jsx';
import ClaimAssessmentPanel from './ClaimAssessmentPanel.jsx';
import FraudCheckPanel from './FraudCheckPanel.jsx';

/**
 * Review dialog for one claim: start review, approve (amount required) or reject (remarks required).
 * Supporting documents (`documents` = useClaimDocuments state, `documentActions`) inform the reviewer
 * but never block or make the decision. `fraudCheck` (useFraudCheck result, AI features only) is an advisory
 * fraud-risk check with the same rule, and `claimAssessment` (useClaimAssessment result) an advisory claim assessment.
 */
export default function ClaimReview({ claim, onReview, onClose, documents, documentActions, fraudCheck, claimAssessment }) {
  const [amount, setAmount] = useState(String(claim.amount_claimed ?? ''));
  const [remarks, setRemarks] = useState('');
  const [errors, setErrors] = useState({});
  const [pending, setPending] = useState('');
  const [error, setError] = useState(null);

  async function act(action) {
    const errs = {};
    if (action === 'approve') {
      const n = Number(amount);
      if (!amount || Number.isNaN(n) || n <= 0) errs.amount = 'Enter the approved amount.';
      else if (n > Number(claim.amount_claimed)) errs.amount = 'Cannot exceed the amount claimed.';
    }
    if (action === 'reject' && remarks.trim().length < 3) errs.remarks = 'Remarks are required to reject a claim.';
    setErrors(errs);
    if (Object.keys(errs).length) return;
    const body = { action };
    if (action === 'approve') body.amount_approved = Number(amount);
    if (remarks.trim()) body.remarks = remarks.trim();
    setPending(action);
    setError(null);
    try {
      await onReview(claim.id, body);
    } catch (err) {
      setError(err);
      setPending('');
    }
  }

  const canStart = claim.status === 'SUBMITTED';
  const canDecide = claim.status === 'UNDER_REVIEW';
  const canReject = canStart || canDecide;
  const attention = needsAttention(documents?.data?.documents);

  return (
    <Modal title={`Review ${claim.claim_number}`} onClose={onClose}>
      <div className="stack">
        <div className="row-between">
          <div>
            <strong>{claim.plan_name}</strong>
            <div className="small muted">{claim.policy_number} · {humanize(claim.claim_type)} · incident {formatDate(claim.incident_date)}</div>
          </div>
          <StatusBadge status={claim.status} />
        </div>
        <p className="small" style={{ whiteSpace: 'pre-wrap' }}>{claim.description}</p>
        <p>Amount claimed: <strong>{formatCurrency(claim.amount_claimed)}</strong></p>
        <ClaimTimeline events={claim.events} />
        {documents && documentActions && <ClaimDocumentsReview state={documents} actions={documentActions} />}
        {claimAssessment && <ClaimAssessmentPanel assessment={claimAssessment} />}
        {fraudCheck && <FraudCheckPanel check={fraudCheck} />}
        {(canStart || canDecide) ? (
          <>
            {canDecide && (
              <FormField label="Approved amount (₹)" error={errors.amount}>
                <input type="number" min="1" value={amount} onChange={(e) => setAmount(e.target.value)} />
              </FormField>
            )}
            <FormField label="Remarks" error={errors.remarks} hint="Required when rejecting.">
              <textarea value={remarks} onChange={(e) => setRemarks(e.target.value)} rows={3} />
            </FormField>
            {attention && (
              <Alert tone="warning">
                <p>Some documents need attention — automated checks support your review but are not proof of authenticity. The decision is yours.</p>
              </Alert>
            )}
            <ErrorMessage error={error} />
            <div className="row">
              {canStart && <Button onClick={() => act('start_review')} loading={pending === 'start_review'} disabled={Boolean(pending)}>Start review</Button>}
              {canDecide && <Button variant="accent" onClick={() => act('approve')} loading={pending === 'approve'} disabled={Boolean(pending)}>Approve</Button>}
              {canReject && <Button variant="danger" onClick={() => act('reject')} loading={pending === 'reject'} disabled={Boolean(pending)}>Reject</Button>}
            </div>
          </>
        ) : (
          <p className="muted">This claim has been decided{claim.admin_remarks ? `: ${claim.admin_remarks}` : '.'}</p>
        )}
      </div>
    </Modal>
  );
}
