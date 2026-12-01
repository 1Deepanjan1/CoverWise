import { Link } from 'react-router-dom';
import { formatCover, formatCurrency } from '../utils/format.js';

// Each row: label, how to render a plan value, and which highlight key marks the best plan.
const ROWS = [
  { label: 'Provider', render: (p) => p.provider?.name },
  { label: 'Category', render: (p) => p.category?.name },
  { label: 'Annual premium', render: (p) => formatCurrency(p.base_premium), highlight: 'lowest_premium' },
  { label: 'Sum insured', render: (p) => formatCover(p.sum_insured), highlight: 'highest_cover' },
  { label: 'Claim settlement ratio', render: (p) => (p.provider?.claim_settlement_ratio != null ? `${p.provider.claim_settlement_ratio}%` : '—'), highlight: 'best_claim_ratio' },
  { label: 'Provider rating', render: (p) => (p.provider?.rating != null ? `★ ${p.provider.rating}` : '—'), highlight: 'best_rating' },
  { label: 'Term', render: (p) => `${p.term_years} yr${p.term_years === 1 ? '' : 's'}` },
  { label: 'Eligible age', render: (p) => `${p.min_age}–${p.max_age} yrs` },
  { label: 'Coverage', render: (p) => p.coverage_summary },
  { label: 'Key benefits', render: (p) => <List items={p.benefits} /> },
  { label: 'Exclusions', render: (p) => <List items={p.exclusions} cls="exclusion-list" /> },
];

function List({ items = [], cls = 'benefit-list' }) {
  if (!items.length) return '—';
  return (
    <ul className={cls}>
      {items.map((b) => (
        <li key={b}>{b}</li>
      ))}
    </ul>
  );
}

export default function CompareTable({ plans, highlights = {} }) {
  const featureKeys = [...new Set(plans.flatMap((p) => Object.keys(p.features || {})))];
  return (
    <div className="table-wrap">
      <table className="table compare-table">
        <caption className="sr-only">Side-by-side plan comparison. Best values are marked.</caption>
        <thead>
          <tr>
            <th scope="col">Feature</th>
            {plans.map((p) => (
              <th scope="col" key={p.id}>
                <Link to={`/plans/${p.id}`}>{p.name}</Link>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {ROWS.map((row) => (
            <tr key={row.label}>
              <th scope="row">{row.label}</th>
              {plans.map((p) => {
                const best = row.highlight && highlights[row.highlight] === p.id;
                return (
                  <td key={p.id} className={best ? 'best' : undefined} data-testid={best ? `best-${row.highlight}` : undefined}>
                    {row.render(p)}
                    {best && <span className="badge badge-accent" style={{ marginLeft: 6 }}>Best</span>}
                  </td>
                );
              })}
            </tr>
          ))}
          {featureKeys.map((k) => (
            <tr key={`f-${k}`}>
              <th scope="row">{k.replace(/_/g, ' ')}</th>
              {plans.map((p) => (
                <td key={p.id}>{formatFeature(p.features?.[k])}</td>
              ))}
            </tr>
          ))}
          <tr>
            <th scope="row">
              <span className="sr-only">Actions</span>
            </th>
            {plans.map((p) => (
              <td key={p.id}>
                <Link to={`/quote/${p.id}`} className="btn btn-primary btn-sm">
                  Get quote
                </Link>
              </td>
            ))}
          </tr>
        </tbody>
      </table>
    </div>
  );
}

export function formatFeature(v) {
  if (v === true) return 'Yes';
  if (v === false) return 'No';
  if (v === null || v === undefined || v === '') return '—';
  return String(v);
}
