import { formatCurrency } from '../../utils/format.js';
import StatusBadge from '../StatusBadge.jsx';
import { AsyncView } from '../ui.jsx';
import AdminDocumentItem from './AdminDocumentItem.jsx';

const OVERALL_TEXT = {
  NO_DOCUMENTS: 'No documents attached',
  PENDING: 'Checks still running',
  CHECKS_PASSED: 'All automated checks passed',
  MANUAL_REVIEW: 'Some documents need a manual look',
  FLAGGED: 'Some documents were flagged',
};

/**
 * Supporting documents inside the admin claim review dialog.
 * `state` is the useClaimDocuments() result owned by the page; `actions` = {review, recheck, download}.
 */
export default function ClaimDocumentsReview({ state, actions }) {
  return (
    <section aria-labelledby="review-docs" className="stack">
      <h3 id="review-docs" style={{ margin: 0 }}>Supporting documents</h3>
      <AsyncView state={state} loadingLabel="Loading documents…" isEmpty={(d) => !d}>
        {({ documents, summary }) => (
          <div className="stack">
            <div className="doc-summary">
              <div className="row-between">
                <span>{OVERALL_TEXT[summary.overall] || summary.overall}</span>
                {summary.overall !== 'NO_DOCUMENTS' && <StatusBadge status={summary.overall} />}
              </div>
              <p className="small" style={{ margin: '4px 0 0' }}>
                Billed total <strong>{summary.billed_total != null ? formatCurrency(summary.billed_total, { precise: true }) : '—'}</strong>
                {' '}vs claimed <strong>{formatCurrency(summary.amount_claimed, { precise: true })}</strong>
              </p>
              {summary.notes?.length > 0 && (
                <ul className="doc-findings small">
                  {summary.notes.map((n) => <li key={n}>{n}</li>)}
                </ul>
              )}
            </div>
            {documents.length > 0 && (
              <ul className="doc-list">
                {documents.map((d) => (
                  <AdminDocumentItem
                    key={d.id}
                    doc={d}
                    onReview={actions.review}
                    onRecheck={actions.recheck}
                    onDownload={actions.download}
                  />
                ))}
              </ul>
            )}
            {summary.disclaimer && <p className="small muted doc-disclaimer">{summary.disclaimer}</p>}
          </div>
        )}
      </AsyncView>
    </section>
  );
}
