import { Link, useParams } from 'react-router-dom';
import { downloadClaimDocument, getClaim, uploadClaimDocument } from '../api/client.js';
import ClaimTimeline from '../components/ClaimTimeline.jsx';
import ClaimDocumentList from '../components/claims/ClaimDocumentList.jsx';
import ClaimDocumentUploader from '../components/claims/ClaimDocumentUploader.jsx';
import StatusBadge from '../components/StatusBadge.jsx';
import { AsyncView, Card } from '../components/ui.jsx';
import { useAsync } from '../hooks/useAsync.js';
import { useClaimDocuments } from '../hooks/useClaimDocuments.js';
import { DOCUMENT_UPLOAD_STATUSES, MAX_CLAIM_DOCUMENTS } from '../utils/claimDocuments.js';
import { formatCurrency, formatDate, formatDateTime, humanize } from '../utils/format.js';

function DocumentsSection({ claim, docs, onUploaded }) {
  return (
    <section aria-labelledby="claim-docs" style={{ marginTop: 24 }}>
      <h2 id="claim-docs" style={{ fontSize: '1.05rem' }}>Supporting documents</h2>
      <AsyncView state={docs} loadingLabel="Loading documents…" isEmpty={(d) => !d}>
        {({ documents, summary }) => {
          const remaining = MAX_CLAIM_DOCUMENTS - documents.length;
          const canUpload = DOCUMENT_UPLOAD_STATUSES.includes(claim.status) && remaining > 0;
          return (
            <div className="stack">
              <ClaimDocumentList
                documents={documents}
                summary={summary}
                onDownload={(doc) => downloadClaimDocument(claim.id, doc)}
                emptyMessage={canUpload ? 'Attach invoices, bills or reports to help us process your claim faster.' : 'No documents were attached to this claim.'}
              />
              {canUpload && (
                <ClaimDocumentUploader
                  remaining={remaining}
                  onUpload={(file, docType) => uploadClaimDocument(claim.id, file, docType)}
                  onFinished={onUploaded}
                />
              )}
            </div>
          );
        }}
      </AsyncView>
    </section>
  );
}

export default function ClaimDetail() {
  const { id } = useParams();
  const claim = useAsync(() => getClaim(id), [id]);
  const docs = useClaimDocuments(id);
  return (
    <div className="container page">
      <p className="small"><Link to="/claims">← All claims</Link></p>
      <AsyncView state={claim} loadingLabel="Loading claim…" isEmpty={(d) => !d}>
        {(c) => (
          <div className="two-col">
            <Card>
              <div className="row-between" style={{ marginBottom: 16 }}>
                <div>
                  <h1 style={{ margin: 0 }}>Claim {c.claim_number}</h1>
                  <div className="muted">{c.plan_name} · {c.policy_number}</div>
                </div>
                <StatusBadge status={c.status} />
              </div>
              <dl className="dl">
                <dt>Claim type</dt><dd>{humanize(c.claim_type)}</dd>
                <dt>Incident date</dt><dd>{formatDate(c.incident_date)}</dd>
                <dt>Amount claimed</dt><dd>{formatCurrency(c.amount_claimed)}</dd>
                <dt>Amount approved</dt><dd>{c.amount_approved != null ? formatCurrency(c.amount_approved) : '—'}</dd>
                <dt>Submitted</dt><dd>{formatDateTime(c.created_at)}</dd>
                <dt>Last update</dt><dd>{formatDateTime(c.updated_at)}</dd>
              </dl>
              <h2 style={{ fontSize: '1.05rem', marginTop: 24 }}>Description</h2>
              <p style={{ whiteSpace: 'pre-wrap' }}>{c.description}</p>
              {c.admin_remarks && (
                <>
                  <h2 style={{ fontSize: '1.05rem' }}>Reviewer remarks</h2>
                  <p>{c.admin_remarks}</p>
                </>
              )}
              <DocumentsSection claim={c} docs={docs} onUploaded={() => { docs.reload(); claim.reload(); }} />
            </Card>
            <Card as="aside">
              <h2 className="card-title" style={{ fontSize: '1.1rem' }}>Status timeline</h2>
              <ClaimTimeline events={c.events} />
            </Card>
          </div>
        )}
      </AsyncView>
    </div>
  );
}
