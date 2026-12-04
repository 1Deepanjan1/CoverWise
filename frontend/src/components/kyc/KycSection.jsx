import { KYC_SIMULATED_NOTICE, KYC_STATUS_TEXT } from '../../utils/kyc.js';
import StatusBadge from '../StatusBadge.jsx';
import { Alert } from '../ui.jsx';
import KycHistory from './KycHistory.jsx';
import KycSubmitForm from './KycSubmitForm.jsx';

/**
 * Customer "Identity verification (KYC)" panel. `kyc` is the GET /customers/me/kyc payload;
 * `onSubmit(file, docType, consent)` and `onDownload(submission)` are owned by the page.
 */
export default function KycSection({ kyc, onSubmit, onDownload }) {
  const latest = kyc.submissions?.[0];
  const rejectedNote = kyc.status === 'REJECTED' && latest?.review_decision === 'REJECTED' ? latest.review_note : null;

  return (
    <div className="stack">
      <Alert tone="warning"><p><strong>Simulated verification.</strong> {KYC_SIMULATED_NOTICE}</p></Alert>
      <div className="doc-summary" aria-live="polite">
        <div className="row-between">
          <span>Status</span>
          <StatusBadge status={kyc.status} />
        </div>
        <p className="small" style={{ margin: '4px 0 0' }}>{KYC_STATUS_TEXT[kyc.status] || ''}</p>
        {rejectedNote && <p className="small doc-note" style={{ marginTop: 4 }}>Verification team: {rejectedNote}</p>}
      </div>

      {kyc.can_submit ? (
        <KycSubmitForm onSubmit={onSubmit} />
      ) : (
        kyc.reason && <Alert tone="info"><p>{kyc.reason}</p></Alert>
      )}

      {kyc.submissions?.length > 0 && <KycHistory submissions={kyc.submissions} onDownload={onDownload} />}
      {kyc.disclaimer && <p className="small muted doc-disclaimer">{kyc.disclaimer}</p>}
    </div>
  );
}
