import { useState } from 'react';
import { ATTENTION_STATUSES, formatBytes } from '../../utils/claimDocuments.js';
import { formatDate, formatDateTime } from '../../utils/format.js';
import { KYC_SIMULATED_NOTICE, kycDocTypeLabel } from '../../utils/kyc.js';
import StatusBadge from '../StatusBadge.jsx';
import { Alert, AsyncView, Button, ErrorMessage, FormField, Modal } from '../ui.jsx';
import KycAiNotePanel from './KycAiNotePanel.jsx';
import KycDetails from './KycDetails.jsx';

/**
 * Admin review panel for one KYC submission. `state` is the useAsync() detail result owned by the page;
 * `actions` = {review(sub, decision, note), recheck(sub), download(sub)}. `kycNote` (useKycNote result, AI features only)
 * adds the advisory AI KYC note; it never decides.
 */
export default function KycReview({ state, actions, onClose, kycNote }) {
  const title = state.data ? `Simulated KYC review — ${state.data.customer_name || state.data.customer_email}` : 'Simulated KYC review';
  return (
    <Modal title={title} onClose={onClose}>
      <p className="small muted">{KYC_SIMULATED_NOTICE}</p>
      <AsyncView state={state} loadingLabel="Loading submission…" isEmpty={(d) => !d}>
        {(sub) => <KycReviewBody sub={sub} actions={actions} kycNote={kycNote} />}
      </AsyncView>
    </Modal>
  );
}

function KycReviewBody({ sub, actions, kycNote }) {
  const [busy, setBusy] = useState('');
  const [error, setError] = useState(null);
  const [rejecting, setRejecting] = useState(false);
  const [note, setNote] = useState('');
  const [noteError, setNoteError] = useState('');
  const decided = Boolean(sub.review_decision);
  const checking = sub.verification_status === 'PENDING';

  async function run(kind, fn) {
    setBusy(kind);
    setError(null);
    try {
      await fn();
      return true;
    } catch (err) {
      setError(err);
      return false;
    } finally {
      setBusy('');
    }
  }

  async function reject(e) {
    e.preventDefault();
    const text = note.trim();
    if (!text) return setNoteError('A note is required to reject a KYC submission.');
    if (text.length > 500) return setNoteError('Keep the note under 500 characters.');
    setNoteError('');
    if (await run('reject', () => actions.review(sub, 'REJECTED', text))) {
      setRejecting(false);
      setNote('');
    }
  }

  return (
    <div className="stack">
      <div className="row-between">
        <div>
          <strong>{kycDocTypeLabel(sub.doc_type)}</strong>
          <div className="small muted">
            <span className="doc-pick-name">{sub.filename}</span> · {formatBytes(sub.size_bytes)} · submitted {formatDate(sub.created_at)}
            {sub.checked_at && <> · checked {formatDateTime(sub.checked_at)}</>}
          </div>
          <div className="small muted doc-pick-name">{sub.customer_email}</div>
        </div>
        <div className="row" aria-live="polite">
          <StatusBadge status={sub.verification_status} />
          {sub.review_decision && <StatusBadge status={sub.review_decision} />}
        </div>
      </div>

      {!decided && ATTENTION_STATUSES.includes(sub.verification_status) && (
        <Alert tone="warning">
          <p>This submission needs attention. Automated checks support your review but are not proof of authenticity. The decision is yours.</p>
        </Alert>
      )}
      {checking && <Alert tone="info"><p>Automatic checks are still running. You can decide once they finish.</p></Alert>}

      <KycDetails sub={sub} />
      {kycNote && <KycAiNotePanel check={kycNote} decided={decided} />}

      {decided && (
        <p className="small doc-note">
          Decision: {sub.review_decision === 'VERIFIED' ? 'verified' : 'rejected'}
          {sub.reviewed_at && <> on {formatDateTime(sub.reviewed_at)}</>}
          {sub.review_note && <> — {sub.review_note}</>}
        </p>
      )}

      <ErrorMessage error={error} />
      <div className="row">
        <Button variant="secondary" size="sm" onClick={() => run('download', () => actions.download(sub))} loading={busy === 'download'}>Download document</Button>
        {!decided && (
          <>
            <Button variant="accent" size="sm" onClick={() => run('verify', () => actions.review(sub, 'VERIFIED'))} loading={busy === 'verify'} disabled={Boolean(busy) || checking}>Verify</Button>
            <Button variant="danger" size="sm" onClick={() => setRejecting((r) => !r)} disabled={Boolean(busy) || checking} aria-expanded={rejecting}>Reject</Button>
            <Button variant="ghost" size="sm" onClick={() => run('recheck', () => actions.recheck(sub))} loading={busy === 'recheck'} disabled={Boolean(busy) || checking}>Re-run checks</Button>
          </>
        )}
      </div>

      {rejecting && !decided && (
        <form className="doc-reject" onSubmit={reject} noValidate>
          <FormField label="Reason for rejecting" error={noteError} hint="Shown to the customer. Max 500 characters.">
            <textarea rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
          </FormField>
          <div className="row">
            <Button type="submit" variant="danger" size="sm" loading={busy === 'reject'}>Confirm rejection</Button>
            <Button variant="ghost" size="sm" onClick={() => { setRejecting(false); setNoteError(''); }}>Cancel</Button>
          </div>
        </form>
      )}
    </div>
  );
}
