import { formatDate } from '../../utils/format.js';
import { kycDocTypeLabel } from '../../utils/kyc.js';
import StatusBadge from '../StatusBadge.jsx';
import { Button } from '../ui.jsx';

/** Admin list of KYC submissions. `onOpen(submission)` opens the review panel. */
export default function KycQueue({ submissions, onOpen }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <caption className="sr-only">KYC submissions</caption>
        <thead>
          <tr><th>Customer</th><th>Document</th><th>Automatic checks</th><th>Decision</th><th>Submitted</th><th>Actions</th></tr>
        </thead>
        <tbody>
          {submissions.map((s) => (
            <tr key={s.id}>
              <td>
                <strong>{s.customer_name || '—'}</strong>
                <div className="small muted doc-pick-name">{s.customer_email}</div>
              </td>
              <td>{kycDocTypeLabel(s.doc_type)}</td>
              <td><StatusBadge status={s.verification_status} /></td>
              <td>{s.review_decision ? <StatusBadge status={s.review_decision} /> : <span className="small muted">Awaiting decision</span>}</td>
              <td>{formatDate(s.created_at)}</td>
              <td>
                <Button size="sm" variant="secondary" onClick={() => onOpen(s)} aria-label={`Review KYC for ${s.customer_name || s.customer_email}`}>
                  {s.review_decision ? 'View' : 'Review'}
                </Button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
