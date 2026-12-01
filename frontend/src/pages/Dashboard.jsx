import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { cancelPolicy, listClaims, listPayments, listPolicies, renewPolicy } from '../api/client.js';
import StatusBadge from '../components/StatusBadge.jsx';
import { AsyncView, Button, Card, EmptyState, ErrorMessage } from '../components/ui.jsx';
import { useAuth } from '../context/AuthContext.jsx';
import { useAsync } from '../hooks/useAsync.js';
import { formatCover, formatCurrency, formatDate, humanize } from '../utils/format.js';

function Summary({ label, value }) {
  return (
    <Card className="summary-card">
      <div className="label">{label}</div>
      <div className="value">{value}</div>
    </Card>
  );
}

function PolicyActions({ policy, busy, onCancel, onRenew }) {
  return (
    <div className="row">
      {policy.status === 'PENDING_PAYMENT' && (
        <>
          <Link to={`/checkout/${policy.id}`} className="btn btn-accent btn-sm">Pay now</Link>
          <Button size="sm" variant="secondary" loading={busy === `cancel-${policy.id}`} onClick={() => onCancel(policy)}>Cancel</Button>
        </>
      )}
      {(policy.status === 'ACTIVE' || policy.status === 'EXPIRED') && (
        <Button size="sm" variant="secondary" loading={busy === `renew-${policy.id}`} onClick={() => onRenew(policy)}>Renew</Button>
      )}
      {policy.status === 'ACTIVE' && <Link to={`/claims?policy=${policy.id}`} className="btn btn-ghost btn-sm">Claim</Link>}
    </div>
  );
}

export default function Dashboard() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const policies = useAsync(listPolicies, []);
  const payments = useAsync(listPayments, []);
  const claims = useAsync(listClaims, []);
  const [busy, setBusy] = useState('');
  const [actionError, setActionError] = useState(null);

  async function onCancel(p) {
    if (!window.confirm(`Cancel policy ${p.policy_number}? This cannot be undone.`)) return;
    setBusy(`cancel-${p.id}`);
    setActionError(null);
    try {
      const updated = await cancelPolicy(p.id);
      policies.setData((list) => list.map((x) => (x.id === p.id ? updated : x)));
    } catch (err) {
      setActionError(err);
    } finally {
      setBusy('');
    }
  }

  async function onRenew(p) {
    setBusy(`renew-${p.id}`);
    setActionError(null);
    try {
      const renewal = await renewPolicy(p.id);
      navigate(`/checkout/${renewal.id}`);
    } catch (err) {
      setActionError(err);
      setBusy('');
    }
  }

  const list = policies.data || [];
  const active = list.filter((p) => p.status === 'ACTIVE');
  const pending = list.filter((p) => p.status === 'PENDING_PAYMENT');
  const totalCover = active.reduce((s, p) => s + Number(p.sum_insured || 0), 0);
  const openClaims = (claims.data || []).filter((c) => c.status === 'SUBMITTED' || c.status === 'UNDER_REVIEW').length;

  return (
    <div className="container page">
      <div className="page-header">
        <div>
          <h1>Hi {user?.full_name?.split(' ')[0] || 'there'} 👋</h1>
          <p>Your policies, payments and claims at a glance.</p>
        </div>
        <Link to="/plans" className="btn btn-primary">Buy a new plan</Link>
      </div>

      <div className="grid-4" style={{ marginBottom: 24 }}>
        <Summary label="Active policies" value={policies.loading ? '…' : active.length} />
        <Summary label="Total active cover" value={policies.loading ? '…' : formatCover(totalCover)} />
        <Summary label="Pending payment" value={policies.loading ? '…' : pending.length} />
        <Summary label="Open claims" value={claims.loading ? '…' : openClaims} />
      </div>

      {actionError && <div style={{ marginBottom: 16 }}><ErrorMessage error={actionError} /></div>}

      <section aria-labelledby="pol-title" style={{ marginBottom: 32 }}>
        <h2 id="pol-title">My policies</h2>
        <AsyncView
          state={policies}
          loadingLabel="Loading policies…"
          empty={<EmptyState title="No policies yet" message="Compare plans and buy your first policy in minutes." action={<Link to="/plans" className="btn btn-primary">Browse plans</Link>} />}
        >
          {(rows) => (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr><th>Policy</th><th>Plan</th><th>Cover</th><th>Premium</th><th>Period</th><th>Status</th><th>Actions</th></tr>
                </thead>
                <tbody>
                  {rows.map((p) => (
                    <tr key={p.id}>
                      <td className="mono">{p.policy_number}</td>
                      <td>
                        <strong>{p.plan_name}</strong>
                        <div className="small muted">{p.provider_name} · {humanize(p.category)}</div>
                      </td>
                      <td>{formatCover(p.sum_insured)}</td>
                      <td>{formatCurrency(p.premium_amount)}</td>
                      <td className="small">{p.start_date ? `${formatDate(p.start_date)} – ${formatDate(p.end_date)}` : '—'}</td>
                      <td><StatusBadge status={p.status} /></td>
                      <td><PolicyActions policy={p} busy={busy} onCancel={onCancel} onRenew={onRenew} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </AsyncView>
      </section>

      <div className="grid-2">
        <section aria-labelledby="pay-title">
          <h2 id="pay-title">Payment history</h2>
          <AsyncView state={payments} loadingLabel="Loading payments…" empty={<EmptyState title="No payments yet" message="Payments appear here after checkout." />}>
            {(rows) => (
              <div className="table-wrap">
                <table className="table">
                  <thead><tr><th>Date</th><th>Amount</th><th>Card</th><th>Status</th></tr></thead>
                  <tbody>
                    {rows.map((p) => (
                      <tr key={p.id}>
                        <td className="small">{formatDate(p.created_at)}<div className="mono muted">{p.transaction_ref}</div></td>
                        <td>{formatCurrency(p.amount, { precise: true })}</td>
                        <td className="small">{p.card_brand} •••• {p.card_last4}</td>
                        <td>
                          <StatusBadge status={p.status} />
                          {p.activation_status === 'PENDING_ACTIVATION' && <div style={{ marginTop: 4 }}><StatusBadge status="PENDING_ACTIVATION" /></div>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </AsyncView>
        </section>

        <section aria-labelledby="claims-title">
          <div className="row-between">
            <h2 id="claims-title">Recent claims</h2>
            <Link to="/claims" className="small">View all</Link>
          </div>
          <AsyncView state={claims} loadingLabel="Loading claims…" empty={<EmptyState title="No claims" message="Need to claim? You can raise one against any active policy." action={<Link to="/claims" className="btn btn-secondary">Raise a claim</Link>} />}>
            {(rows) => (
              <div className="stack">
                {rows.slice(0, 4).map((c) => (
                  <Card key={c.id} style={{ padding: 16 }}>
                    <div className="row-between">
                      <div>
                        <Link to={`/claims/${c.id}`}><strong>{c.claim_number}</strong></Link>
                        <div className="small muted">{c.plan_name} · {humanize(c.claim_type)} · {formatCurrency(c.amount_claimed)}</div>
                      </div>
                      <StatusBadge status={c.status} />
                    </div>
                  </Card>
                ))}
              </div>
            )}
          </AsyncView>
        </section>
      </div>
    </div>
  );
}
