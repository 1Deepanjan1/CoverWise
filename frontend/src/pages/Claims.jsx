import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { createClaim, listClaims, listPolicies, uploadClaimDocument } from '../api/client.js';
import ClaimForm from '../components/ClaimForm.jsx';
import ClaimTimeline from '../components/ClaimTimeline.jsx';
import UploadResults from '../components/claims/UploadResults.jsx';
import StatusBadge from '../components/StatusBadge.jsx';
import { Alert, AsyncView, Card, EmptyState, ErrorMessage } from '../components/ui.jsx';
import { useAsync } from '../hooks/useAsync.js';
import { uploadSequentially } from '../utils/claimDocuments.js';
import { formatCurrency, formatDate, humanize } from '../utils/format.js';

export default function Claims() {
  const [params] = useSearchParams();
  const policies = useAsync(() => listPolicies().then((list) => list.filter((p) => p.status === 'ACTIVE')), []);
  const claims = useAsync(listClaims, []);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState(null);
  const [created, setCreated] = useState(null);
  const [uploads, setUploads] = useState([]);
  const [uploading, setUploading] = useState(false);

  async function submit(payload, files = []) {
    setPending(true);
    setError(null);
    setCreated(null);
    setUploads([]);
    let claim;
    try {
      claim = await createClaim(payload);
      setCreated(claim);
      claims.setData((list) => [claim, ...(list || [])]);
    } catch (err) {
      setError(err);
      setPending(false);
      return false;
    }
    // The claim exists now; documents are uploaded one by one and failures can be retried on the claim page.
    if (files.length) {
      setUploading(true);
      await uploadSequentially(files, (file, docType) => uploadClaimDocument(claim.id, file, docType), setUploads);
      setUploading(false);
      claims.reload(); // refresh the timeline with the upload events
    }
    setPending(false);
    return true;
  }
  const failedUploads = uploads.filter((u) => u.status === 'failed').length;

  return (
    <div className="container page">
      <div className="page-header">
        <div>
          <h1>Claims</h1>
          <p>Raise a claim against an active policy and track its progress.</p>
        </div>
      </div>
      <div className="two-col">
        <section aria-labelledby="my-claims">
          <h2 id="my-claims">My claims</h2>
          <AsyncView state={claims} loadingLabel="Loading claims…" empty={<EmptyState title="No claims yet" message="Claims you submit will appear here with a full status timeline." />}>
            {(rows) => (
              <div className="stack">
                {rows.map((c) => (
                  <Card key={c.id}>
                    <div className="row-between" style={{ marginBottom: 8 }}>
                      <div>
                        <Link to={`/claims/${c.id}`}><strong>{c.claim_number}</strong></Link>
                        <div className="small muted">
                          {c.plan_name} · {c.policy_number} · {humanize(c.claim_type)} · incident {formatDate(c.incident_date)}
                        </div>
                      </div>
                      <StatusBadge status={c.status} />
                    </div>
                    <p className="small" style={{ marginBottom: 8 }}>
                      Claimed <strong>{formatCurrency(c.amount_claimed)}</strong>
                      {c.amount_approved != null && <> · Approved <strong>{formatCurrency(c.amount_approved)}</strong></>}
                    </p>
                    <ClaimTimeline events={c.events} />
                  </Card>
                ))}
              </div>
            )}
          </AsyncView>
        </section>

        <aside>
          <Card>
            <h2 className="card-title" style={{ fontSize: '1.15rem' }}>Raise a new claim</h2>
            {created && (
              <div className="stack" style={{ marginBottom: 16 }}>
                <Alert tone="success"><p>Claim {created.claim_number} submitted. We&apos;ll notify you of every update.</p></Alert>
                <UploadResults results={uploads} />
                {!uploading && failedUploads > 0 && (
                  <Alert tone="warning">
                    <p>
                      {failedUploads === 1 ? '1 document' : `${failedUploads} documents`} could not be uploaded. Your claim is saved —{' '}
                      <Link to={`/claims/${created.id}`}>open the claim to try again</Link>.
                    </p>
                  </Alert>
                )}
                {!uploading && uploads.length > 0 && failedUploads === 0 && (
                  <p className="small"><Link to={`/claims/${created.id}`}>View the claim and document checks</Link></p>
                )}
              </div>
            )}
            {error && <div style={{ marginBottom: 16 }}><ErrorMessage error={error} /></div>}
            <AsyncView
              state={policies}
              loadingLabel="Loading your policies…"
              empty={<EmptyState title="No active policies" message="You can claim only against an active policy." action={<Link to="/dashboard" className="btn btn-secondary">Go to dashboard</Link>} />}
            >
              {(list) => <ClaimForm policies={list} initialPolicyId={params.get('policy')} onSubmit={submit} pending={pending} pendingLabel={uploading ? 'Uploading documents…' : 'Submitting…'} />}
            </AsyncView>
          </Card>
        </aside>
      </div>
    </div>
  );
}
