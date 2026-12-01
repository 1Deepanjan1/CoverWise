import { Link, useParams } from 'react-router-dom';
import { getPlan } from '../api/client.js';
import CompareBar from '../components/CompareBar.jsx';
import { formatFeature } from '../components/CompareTable.jsx';
import { CategoryIcon } from '../components/Icons.jsx';
import { AsyncView, Badge, Button, Card } from '../components/ui.jsx';
import { useCompare } from '../context/CompareContext.jsx';
import { useAsync } from '../hooks/useAsync.js';
import { formatCover, formatCurrency } from '../utils/format.js';

export default function PlanDetail() {
  const { id } = useParams();
  const plan = useAsync(() => getPlan(id), [id]);
  const compare = useCompare();

  return (
    <>
      <div className="container page">
        <AsyncView state={plan} loadingLabel="Loading plan details…" isEmpty={(d) => !d}>
          {(p) => (
            <>
              <nav aria-label="Breadcrumb" className="small" style={{ marginBottom: 16 }}>
                <Link to="/plans">Plans</Link> / <Link to={`/plans?category=${p.category?.slug}`}>{p.category?.name}</Link> / <span aria-current="page">{p.name}</span>
              </nav>
              <div className="two-col">
                <div className="stack">
                  <Card>
                    <div className="row" style={{ marginBottom: 8 }}>
                      <span className="tile-icon"><CategoryIcon slug={p.category?.slug} /></span>
                      <div>
                        <h1 style={{ margin: 0 }}>{p.name}</h1>
                        <div className="muted">{p.provider?.name}</div>
                      </div>
                    </div>
                    <div className="row" style={{ marginBottom: 16 }}>
                      {p.is_popular && <Badge tone="accent">Popular</Badge>}
                      {!p.is_active && <Badge tone="danger">Not available</Badge>}
                      <Badge tone="info">{p.category?.name}</Badge>
                    </div>
                    <p>{p.coverage_summary}</p>
                    <div className="plan-metrics" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))' }}>
                      <div><div className="metric-label">Sum insured</div><div className="metric-value">{formatCover(p.sum_insured)}</div></div>
                      <div><div className="metric-label">Term</div><div className="metric-value">{p.term_years} yr{p.term_years === 1 ? '' : 's'}</div></div>
                      <div><div className="metric-label">Eligible age</div><div className="metric-value">{p.min_age}–{p.max_age}</div></div>
                      <div><div className="metric-label">Claims settled</div><div className="metric-value">{p.provider?.claim_settlement_ratio}%</div></div>
                      <div><div className="metric-label">Rating</div><div className="metric-value">★ {p.provider?.rating}</div></div>
                    </div>
                  </Card>
                  <div className="grid-2">
                    <Card>
                      <h2 className="card-title" style={{ fontSize: '1.1rem' }}>What&apos;s covered</h2>
                      <ul className="benefit-list">{(p.benefits || []).map((b) => <li key={b}>{b}</li>)}</ul>
                    </Card>
                    <Card>
                      <h2 className="card-title" style={{ fontSize: '1.1rem' }}>What&apos;s not covered</h2>
                      <ul className="exclusion-list">{(p.exclusions || []).map((b) => <li key={b}>{b}</li>)}</ul>
                    </Card>
                  </div>
                  {Object.keys(p.features || {}).length > 0 && (
                    <Card>
                      <h2 className="card-title" style={{ fontSize: '1.1rem' }}>Plan features</h2>
                      <dl className="dl">
                        {Object.entries(p.features).map(([k, v]) => (
                          <div key={k} style={{ display: 'contents' }}>
                            <dt>{k.replace(/_/g, ' ')}</dt>
                            <dd>{formatFeature(v)}</dd>
                          </div>
                        ))}
                      </dl>
                    </Card>
                  )}
                </div>
                <div>
                  <Card style={{ position: 'sticky', top: 84 }}>
                    <div className="muted small">Starting from</div>
                    <div className="premium" style={{ fontSize: '2rem' }}>
                      {formatCurrency(p.base_premium)}<small>/year</small>
                    </div>
                    <p className="small muted">Final premium depends on age, cover and other details. Taxes extra.</p>
                    <div className="stack">
                      <Link to={`/quote/${p.id}`} className="btn btn-primary btn-block btn-lg">Get my quote</Link>
                      <Button
                        variant="secondary"
                        block
                        disabled={!compare.isSelected(p.id) && compare.isFull}
                        onClick={() => compare.toggle(p)}
                        aria-pressed={compare.isSelected(p.id)}
                      >
                        {compare.isSelected(p.id) ? 'Remove from compare' : 'Add to compare'}
                      </Button>
                    </div>
                    <p className="small muted" style={{ marginTop: 16 }}>{p.provider?.name} · claim settlement ratio {p.provider?.claim_settlement_ratio}%</p>
                  </Card>
                </div>
              </div>
            </>
          )}
        </AsyncView>
      </div>
      <CompareBar items={compare.items} onRemove={compare.remove} onClear={compare.clear} />
    </>
  );
}
