import { Link } from 'react-router-dom';
import { getCategories, getPlans } from '../api/client.js';
import { CategoryIcon, ShieldIcon } from '../components/Icons.jsx';
import PlanCard from '../components/PlanCard.jsx';
import { AsyncView, EmptyState } from '../components/ui.jsx';
import { useCompare } from '../context/CompareContext.jsx';
import { useAsync } from '../hooks/useAsync.js';
import { CATEGORIES } from '../utils/categories.js';

const STATS = [
  { value: '2.4M+', label: 'Customers protected' },
  { value: '40+', label: 'Partner insurers' },
  { value: '98.2%', label: 'Avg. claims settled' },
  { value: '4.8★', label: 'Customer rating' },
];

const STEPS = [
  { title: 'Compare', text: 'Browse plans across providers and compare cover, premiums and claim ratios side by side.' },
  { title: 'Get a quote', text: 'Answer a few quick questions for a personalised premium with a transparent breakdown.' },
  { title: 'Buy securely', text: 'Pay online and your policy is activated instantly — documents in your dashboard.' },
  { title: 'Claim easily', text: 'Raise claims in minutes and track every status update in real time.' },
];

export default function Landing() {
  const categories = useAsync(getCategories, []);
  const popular = useAsync(() => getPlans({ sort: 'rating' }).then((plans) => plans.filter((p) => p.is_popular).slice(0, 6)), []);
  const compare = useCompare();
  const cats = categories.data?.length ? categories.data : CATEGORIES;

  return (
    <>
      <section className="hero">
        <div className="container hero-grid">
          <div>
            <h1>
              Insurance made <span className="accent">simple</span>, smart and transparent.
            </h1>
            <p className="lead">
              Compare health, life, motor and travel plans from leading providers. Get instant quotes, buy online and track claims — all in one place.
            </p>
            <div className="hero-cta">
              <Link to="/plans" className="btn btn-accent btn-lg">
                Compare plans
              </Link>
              <Link to="/register" className="btn btn-secondary btn-lg">
                Create free account
              </Link>
            </div>
          </div>
          <div className="hero-art" aria-hidden="true">
            <svg viewBox="0 0 320 260" width="100%">
              <circle cx="160" cy="130" r="120" fill="rgba(255,255,255,0.06)" />
              <circle cx="160" cy="130" r="85" fill="rgba(255,255,255,0.08)" />
              <path d="M160 40 95 66v50c0 42 28 79 65 92 37-13 65-50 65-92V66l-65-26z" fill="#ffffff" opacity="0.95" />
              <path d="M160 40v168c37-13 65-50 65-92V66l-65-26z" fill="#dbe6fb" />
              <path d="m128 124 22 22 42-46" fill="none" stroke="#0d9488" strokeWidth="14" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </div>
        </div>
      </section>

      <section className="container category-tiles" aria-label="Insurance categories">
        <div className="grid-4">
          {cats.map((c) => (
            <Link key={c.slug} to={`/plans?category=${c.slug}`} className="tile">
              <span className="tile-icon">
                <CategoryIcon slug={c.slug} />
              </span>
              <h3>{c.name}</h3>
              <p>{c.description}</p>
              {c.plan_count != null && <span className="small" style={{ color: 'var(--color-primary)', fontWeight: 600 }}>{c.plan_count} plans →</span>}
            </Link>
          ))}
        </div>
      </section>

      <section className="container section" aria-labelledby="popular-title">
        <div className="section-title">
          <h2 id="popular-title">Popular plans</h2>
          <p>Top-rated plans our customers are choosing right now.</p>
        </div>
        <AsyncView
          state={popular}
          loadingLabel="Loading popular plans…"
          empty={<EmptyState title="No popular plans yet" message="Browse all plans to find the right cover." action={<Link to="/plans" className="btn btn-primary">Browse plans</Link>} />}
        >
          {(plans) => (
            <div className="grid-3">
              {plans.map((p) => (
                <PlanCard key={p.id} plan={p} selected={compare.isSelected(p.id)} compareDisabled={compare.isFull} onToggleCompare={compare.toggle} />
              ))}
            </div>
          )}
        </AsyncView>
      </section>

      <section className="container section" aria-label="Why customers trust CoverWise">
        <div className="trust-strip">
          {STATS.map((s) => (
            <div key={s.label}>
              <div className="stat-value">{s.value}</div>
              <div className="stat-label">{s.label}</div>
            </div>
          ))}
        </div>
        <p className="small muted" style={{ textAlign: 'center', marginTop: 8 }}>
          Illustrative figures for this fictional demo.
        </p>
      </section>

      <section className="container section" aria-labelledby="how-title">
        <div className="section-title">
          <h2 id="how-title">How CoverWise works</h2>
          <p>From comparison to claim in four simple steps.</p>
        </div>
        <ol className="grid-4" style={{ listStyle: 'none', padding: 0, margin: 0 }}>
          {STEPS.map((s, i) => (
            <li key={s.title} className="card">
              <span className="step-num" aria-hidden="true">{i + 1}</span>
              <h3>{s.title}</h3>
              <p className="muted small" style={{ margin: 0 }}>{s.text}</p>
            </li>
          ))}
        </ol>
      </section>

      <section className="container section">
        <div className="card row-between" style={{ background: 'var(--color-primary-light)', borderColor: 'transparent' }}>
          <div className="row">
            <ShieldIcon style={{ color: 'var(--color-primary)' }} width={36} height={36} />
            <div>
              <h3 style={{ margin: 0 }}>Already have a policy with us?</h3>
              <p className="muted" style={{ margin: 0 }}>Track payments, renew and raise claims from your dashboard.</p>
            </div>
          </div>
          <Link to="/dashboard" className="btn btn-primary">
            Go to dashboard
          </Link>
        </div>
      </section>
    </>
  );
}
