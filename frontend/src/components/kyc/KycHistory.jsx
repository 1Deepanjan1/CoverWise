import { useState } from 'react';
import { formatBytes } from '../../utils/claimDocuments.js';
import { formatDate } from '../../utils/format.js';
import { kycDocTypeLabel } from '../../utils/kyc.js';
import StatusBadge from '../StatusBadge.jsx';
import { Button, ErrorMessage } from '../ui.jsx';

/** Customer's past KYC submissions (newest first). `onDownload(submission)` is provided by the page. */
export default function KycHistory({ submissions, onDownload }) {
  const [downloading, setDownloading] = useState(null);
  const [error, setError] = useState(null);

  async function download(sub) {
    setDownloading(sub.id);
    setError(null);
    try {
      await onDownload(sub);
    } catch (err) {
      setError(err);
    } finally {
      setDownloading(null);
    }
  }

  return (
    <section aria-labelledby="kyc-history" className="stack">
      <h3 id="kyc-history" style={{ margin: 0 }}>Your submissions</h3>
      <ul className="doc-list">
        {submissions.map((s, index) => (
          <li key={s.id} className="doc-item">
            <div className="row-between">
              <div>
                <strong className="doc-pick-name">{kycDocTypeLabel(s.doc_type)}</strong>
                <div className="small muted">
                  <span className="doc-pick-name">{s.filename}</span> · {formatBytes(s.size_bytes)} · submitted {formatDate(s.created_at)}
                  {s.extracted?.id_number_masked && <> · ID {s.extracted.id_number_masked}</>}
                </div>
              </div>
              <div className="row">
                <StatusBadge status={s.verification_status} />
                {s.review_decision && <StatusBadge status={s.review_decision} />}
                <Button variant="secondary" size="sm" onClick={() => download(s)} loading={downloading === s.id} aria-label={`Download ${s.filename}`}>
                  Download
                </Button>
              </div>
            </div>
            {/* the latest note is shown in the status summary above */}
            {index > 0 && s.review_decision === 'REJECTED' && s.review_note && (
              <p className="small doc-note">Verification team: {s.review_note}</p>
            )}
            {s.findings?.length > 0 && (
              <ul className="doc-findings small" aria-label={`Automatic check notes for ${s.filename}`}>
                {s.findings.map((f, i) => <li key={`${f.code}-${i}`}>{f.message}</li>)}
              </ul>
            )}
          </li>
        ))}
      </ul>
      <ErrorMessage error={error} />
    </section>
  );
}
