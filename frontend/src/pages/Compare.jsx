import { Link } from 'react-router-dom';
import { comparePlans } from '../api/client.js';
import CompareTable from '../components/CompareTable.jsx';
import { Button, EmptyState, ErrorMessage, Loading } from '../components/ui.jsx';
import { useCompare } from '../context/CompareContext.jsx';
import { useAsync } from '../hooks/useAsync.js';

const LEGEND = [
  ['lowest_premium', 'Lowest premium'],
  ['highest_cover', 'Highest cover'],
  ['best_claim_ratio', 'Best claim settlement'],
  ['best_rating', 'Best rated'],
];

export default function Compare() {
  const { ids, items, remove, clear } = useCompare();
  const key = ids.join(',');
  const result = useAsync(() => (ids.length >= 2 ? comparePlans(ids) : Promise.resolve(null)), [key]);

  let body;
  if (ids.length < 2) {
    body = (
      <EmptyState
        title="Pick at least two plans to compare"
        message={items.length === 1 ? `You have selected ${items[0].name}. Add one or two more.` : 'Use “Add to compare” on any plan card (up to 3 plans).'}
        action={<Link to="/plans" className="btn btn-primary">Browse plans</Link>}
      />
    );
  } else if (result.loading) {
    body = <Loading label="Comparing plans…" />;
  } else if (result.error) {
    body = <ErrorMessage error={result.error} onRetry={result.reload} />;
  } else if (!result.data?.plans?.length) {
    body = <EmptyState title="These plans are no longer available" action={<Button onClick={clear}>Clear selection</Button>} />;
  } else {
    const { plans, highlights = {} } = result.data;
    const nameOf = (id) => plans.find((p) => p.id === id)?.name;
    body = (
      <>
        <ul className="grid-4" style={{ listStyle: 'none', padding: 0, margin: '0 0 24px' }} aria-label="Comparison highlights">
          {LEGEND.filter(([k]) => highlights[k] != null).map(([k, label]) => (
            <li key={k} className="card" style={{ padding: 16 }}>
              <div className="small muted">{label}</div>
              <strong>{nameOf(highlights[k]) || '—'}</strong>
            </li>
          ))}
        </ul>
        <CompareTable plans={plans} highlights={highlights} />
      </>
    );
  }

  return (
    <div className="container page">
      <div className="page-header">
        <div>
          <h1>Compare plans</h1>
          <p>Side-by-side view with the best values highlighted.</p>
        </div>
        {items.length > 0 && (
          <div className="row">
            {items.map((p) => (
              <Button key={p.id} variant="secondary" size="sm" onClick={() => remove(p.id)} aria-label={`Remove ${p.name}`}>
                {p.name} ✕
              </Button>
            ))}
            <Button variant="ghost" size="sm" onClick={clear}>Clear all</Button>
          </div>
        )}
      </div>
      {body}
    </div>
  );
}
