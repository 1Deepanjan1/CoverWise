import { Link, useParams } from 'react-router-dom';
import { getClaim } from '../api/client.js';
import ClaimTimeline from '../components/ClaimTimeline.jsx';
import StatusBadge from '../components/StatusBadge.jsx';
import { AsyncView, Card } from '../components/ui.jsx';
import { useAsync } from '../hooks/useAsync.js';
import { formatCurrency, formatDate, formatDateTime, humanize } from '../utils/format.js';

export default function ClaimDetail() {
  const { id } = useParams();
  const claim = useAsync(() => getClaim(id), [id]);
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
