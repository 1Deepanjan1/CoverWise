import { Link } from 'react-router-dom';
import { formatCover, formatCurrency } from '../utils/format.js';
import { Badge } from './ui.jsx';

/** Presentational plan summary. Compare state is passed in by the page. */
export default function PlanCard({ plan, selected = false, compareDisabled = false, onToggleCompare }) {
  const benefits = (plan.benefits || []).slice(0, 3);
  return (
    <article className="card plan-card" aria-labelledby={`plan-${plan.id}-title`}>
      <div className="plan-card-head">
        <div>
          <h3 id={`plan-${plan.id}-title`}>
            <Link to={`/plans/${plan.id}`}>{plan.name}</Link>
          </h3>
          <div className="provider-name">{plan.provider?.name}</div>
        </div>
        <div className="row" style={{ justifyContent: 'flex-end' }}>
          {plan.is_popular && <Badge tone="accent">Popular</Badge>}
          {plan.category?.name && <Badge tone="info">{plan.category.name}</Badge>}
        </div>
      </div>

      <div className="plan-metrics">
        <div>
          <div className="metric-label">Cover</div>
          <div className="metric-value">{formatCover(plan.sum_insured)}</div>
        </div>
        <div>
          <div className="metric-label">Claims settled</div>
          <div className="metric-value">{plan.provider?.claim_settlement_ratio != null ? `${plan.provider.claim_settlement_ratio}%` : '—'}</div>
        </div>
        <div>
          <div className="metric-label">Rating</div>
          <div className="metric-value">{plan.provider?.rating != null ? `★ ${plan.provider.rating}` : '—'}</div>
        </div>
      </div>

      {benefits.length > 0 && (
        <ul className="benefit-list">
          {benefits.map((b) => (
            <li key={b}>{b}</li>
          ))}
        </ul>
      )}

      <div className="plan-card-actions">
        <div className="premium" aria-label={`Premium ${formatCurrency(plan.base_premium)} per year`}>
          {formatCurrency(plan.base_premium)}
          <small>/year</small>
        </div>
        <div className="row">
          {onToggleCompare && (
            <label className="checkbox small">
              <input
                type="checkbox"
                checked={selected}
                disabled={!selected && compareDisabled}
                onChange={() => onToggleCompare(plan)}
              />
              {selected ? 'Added to compare' : 'Add to compare'}
            </label>
          )}
          <Link className="btn btn-primary btn-sm" to={`/quote/${plan.id}`}>
            Get quote
          </Link>
        </div>
      </div>
    </article>
  );
}
