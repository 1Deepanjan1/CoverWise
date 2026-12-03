import { useState } from 'react';
import { formatDate } from '../../utils/format.js';
import { ATTENTION_STATUSES, docTypeLabel, formatBytes } from '../../utils/claimDocuments.js';
import StatusBadge from '../StatusBadge.jsx';
import { Button, EmptyState, ErrorMessage } from '../ui.jsx';

/** Customer view of a claim's supporting documents. `onDownload(doc)` is provided by the page. */
export default function ClaimDocumentList({ documents, summary, onDownload, emptyMessage }) {
  const [downloading, setDownloading] = useState(null);
  const [error, setError] = useState(null);

  async function download(doc) {
    setDownloading(doc.id);
    setError(null);
    try {
      await onDownload(doc);
    } catch (err) {
      setError(err);
    } finally {
      setDownloading(null);
    }
  }

  return (
    <div className="stack">
      {documents.length === 0 ? (
        <EmptyState title="No documents yet" message={emptyMessage || 'Invoices, bills and reports you attach will appear here.'} />
      ) : (
        <ul className="doc-list">
          {documents.map((d) => (
            <li key={d.id} className="doc-item">
              <div className="row-between">
                <div>
                  <strong className="doc-pick-name">{d.filename}</strong>
                  <div className="small muted">
                    {docTypeLabel(d.doc_type)} · {formatBytes(d.size_bytes)} · uploaded {formatDate(d.created_at)}
                  </div>
                </div>
                <div className="row">
                  <StatusBadge status={d.verification_status} />
                  {d.review_decision && <StatusBadge status={d.review_decision} />}
                  <Button variant="secondary" size="sm" onClick={() => download(d)} loading={downloading === d.id} aria-label={`Download ${d.filename}`}>
                    Download
                  </Button>
                </div>
              </div>
              {d.review_decision === 'REJECTED' && d.review_note && (
                <p className="small doc-note">Claims team: {d.review_note}</p>
              )}
              {ATTENTION_STATUSES.includes(d.verification_status) && d.findings?.length > 0 && (
                <ul className="doc-findings small">
                  {d.findings.map((f, i) => <li key={`${f.code}-${i}`}>{f.message}</li>)}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
      <ErrorMessage error={error} />
      {summary?.disclaimer && <p className="small muted doc-disclaimer">{summary.disclaimer}</p>}
    </div>
  );
}
