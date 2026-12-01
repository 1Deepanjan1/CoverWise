import { formatCover, formatCurrency, formatDate, humanize } from '../../utils/format.js';
import StatusBadge from '../StatusBadge.jsx';
import { Badge, Button } from '../ui.jsx';

export function PlansTable({ plans, onEdit, onDeactivate, busyId }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr><th>Plan</th><th>Category</th><th>Premium</th><th>Cover</th><th>Ages</th><th>Status</th><th>Actions</th></tr>
        </thead>
        <tbody>
          {plans.map((p) => (
            <tr key={p.id}>
              <td><strong>{p.name}</strong><div className="small muted">{p.provider?.name}</div></td>
              <td>{p.category?.name}</td>
              <td>{formatCurrency(p.base_premium)}</td>
              <td>{formatCover(p.sum_insured)}</td>
              <td>{p.min_age}–{p.max_age}</td>
              <td className="row">
                {p.is_active ? <Badge tone="success">Active</Badge> : <Badge>Inactive</Badge>}
                {p.is_popular && <Badge tone="accent">Popular</Badge>}
              </td>
              <td>
                <div className="row">
                  <Button size="sm" variant="secondary" onClick={() => onEdit(p)}>Edit</Button>
                  {p.is_active && <Button size="sm" variant="danger" loading={busyId === p.id} onClick={() => onDeactivate(p)}>Deactivate</Button>}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ClaimsTable({ claims, onReview }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr><th>Claim</th><th>Policy</th><th>Type</th><th>Claimed</th><th>Approved</th><th>Submitted</th><th>Status</th><th><span className="sr-only">Actions</span></th></tr>
        </thead>
        <tbody>
          {claims.map((c) => (
            <tr key={c.id}>
              <td className="mono">{c.claim_number}</td>
              <td>{c.plan_name}<div className="small muted mono">{c.policy_number}</div></td>
              <td>{humanize(c.claim_type)}</td>
              <td>{formatCurrency(c.amount_claimed)}</td>
              <td>{c.amount_approved != null ? formatCurrency(c.amount_approved) : '—'}</td>
              <td className="small">{formatDate(c.created_at)}</td>
              <td><StatusBadge status={c.status} /></td>
              <td><Button size="sm" variant={c.status === 'SUBMITTED' || c.status === 'UNDER_REVIEW' ? 'primary' : 'secondary'} onClick={() => onReview(c)}>{c.status === 'SUBMITTED' || c.status === 'UNDER_REVIEW' ? 'Review' : 'View'}</Button></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function PoliciesTable({ policies }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead><tr><th>Policy</th><th>Customer</th><th>Plan</th><th>Premium</th><th>Period</th><th>Status</th></tr></thead>
        <tbody>
          {policies.map((p) => (
            <tr key={p.id}>
              <td className="mono">{p.policy_number}</td>
              <td>{p.insured_name}<div className="small muted">User #{p.user_id}</div></td>
              <td>{p.plan_name}<div className="small muted">{p.provider_name}</div></td>
              <td>{formatCurrency(p.premium_amount)}</td>
              <td className="small">{p.start_date ? `${formatDate(p.start_date)} – ${formatDate(p.end_date)}` : '—'}</td>
              <td><StatusBadge status={p.status} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function PaymentsTable({ payments }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead><tr><th>Reference</th><th>User</th><th>Policy</th><th>Amount</th><th>Card</th><th>Date</th><th>Status</th></tr></thead>
        <tbody>
          {payments.map((p) => (
            <tr key={p.id}>
              <td className="mono">{p.transaction_ref}</td>
              <td>#{p.user_id}</td>
              <td>#{p.policy_id}</td>
              <td>{formatCurrency(p.amount, { precise: true })}</td>
              <td className="small">{p.card_brand} •••• {p.card_last4}</td>
              <td className="small">{formatDate(p.created_at)}</td>
              <td>
                <StatusBadge status={p.status} />
                {p.failure_reason && <div className="small muted">{p.failure_reason}</div>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
