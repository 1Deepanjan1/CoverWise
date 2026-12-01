import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { createClaim, listClaims, listPolicies } from '../api/client.js';
import ClaimForm from '../components/ClaimForm.jsx';
import ClaimTimeline from '../components/ClaimTimeline.jsx';
import StatusBadge from '../components/StatusBadge.jsx';
import { Alert, AsyncView, Card, EmptyState, ErrorMessage } from '../components/ui.jsx';
import { useAsync } from '../hooks/useAsync.js';
import { formatCurrency, formatDate, humanize } from '../utils/format.js';

export default function Claims() {
  const [params] = useSearchParams();
  const policies = useAsync(() => listPolicies().then((list) => list.filter((p) => p.status === 'ACTIVE')), []);
  const claims = useAsync(listClaims, []);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState(null);
  const [created, setCreated] = useState(null);

  async function submit(payload) {
    setPending(true);
    setError(null);
    setCreated(null);
    try {
      const claim = await createClaim(payload);
      setCreated(claim);
      claims.setData((list) => [claim, ...(list || [])]);
      return true;
    } catch (err) {
      setError(err);
      return false;
    } finally {
      setPending(false);
    }
  }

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
            {created && <div style={{ marginBottom: 16 }}><Alert tone="success"><p>Claim {created.claim_number} submitted. We&apos;ll notify you of every update.</p></Alert></div>}
            {error && <div style={{ marginBottom: 16 }}><ErrorMessage error={error} /></div>}
            <AsyncView
              state={policies}
              loadingLabel="Loading your policies…"
              empty={<EmptyState title="No active policies" message="You can claim only against an active policy." action={<Link to="/dashboard" className="btn btn-secondary">Go to dashboard</Link>} />}
            >
              {(list) => <ClaimForm policies={list} initialPolicyId={params.get('policy')} onSubmit={submit} pending={pending} />}
            </AsyncView>
          </Card>
        </aside>
      </div>
    </div>
  );
}
