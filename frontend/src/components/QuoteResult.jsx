import { formatCover, formatCurrency, formatDate } from '../utils/format.js';
import { Card } from './ui.jsx';

// The quote-service tags each breakdown line as an "amount" (₹) or a "factor" (multiplier).
function formatBreakdownValue(b) {
  if (typeof b.value !== 'number') return b.value;
  if (b.kind === 'factor') return `× ${b.value.toFixed(2)}`;
  return formatCurrency(b.value, { precise: true });
}

export default function QuoteResult({ quote, children }) {
  return (
    <Card aria-live="polite">
      <div className="row-between">
        <div>
          <div className="small muted">Quote {quote.quote_number}</div>
          <h2 style={{ margin: 0 }}>{quote.plan_name}</h2>
          <div className="muted small">{quote.provider_name}</div>
        </div>
        <div style={{ textAlign: 'right' }}>
          <div className="premium">{formatCurrency(quote.total_premium)}<small> payable</small></div>
          <div className="small muted">incl. taxes · valid until {formatDate(quote.valid_until)}</div>
        </div>
      </div>
      <div className="plan-metrics" style={{ margin: '16px 0' }}>
        <div><div className="metric-label">Cover</div><div className="metric-value">{formatCover(quote.sum_insured)}</div></div>
        <div><div className="metric-label">Term</div><div className="metric-value">{quote.term_years ?? '—'} yr</div></div>
        <div><div className="metric-label">Category</div><div className="metric-value" style={{ textTransform: 'capitalize' }}>{quote.category}</div></div>
      </div>
      <h3 style={{ fontSize: '1rem' }}>Premium breakdown</h3>
      <ul className="breakdown">
        {(quote.breakdown || []).map((b, i, all) => (
          <li key={`${b.label}-${i}`} className={i === all.length - 1 ? 'total' : undefined}>
            <span>{b.label}</span>
            <span>{formatBreakdownValue(b)}</span>
          </li>
        ))}
      </ul>
      {children && <div style={{ marginTop: 16 }}>{children}</div>}
    </Card>
  );
}
