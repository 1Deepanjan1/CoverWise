import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { getCategories, getPlans, getProviders } from '../api/client.js';
import CompareBar from '../components/CompareBar.jsx';
import PlanCard from '../components/PlanCard.jsx';
import { AsyncView, Button, Card, EmptyState, FormField } from '../components/ui.jsx';
import { useCompare } from '../context/CompareContext.jsx';
import { useAsync } from '../hooks/useAsync.js';

import { CATEGORIES } from '../utils/categories.js';

const SORTS = [
  { value: '', label: 'Recommended' },
  { value: 'premium_asc', label: 'Premium: low to high' },
  { value: 'premium_desc', label: 'Premium: high to low' },
  { value: 'cover_desc', label: 'Highest cover' },
  { value: 'rating', label: 'Provider rating' },
];

export default function Plans() {
  const [params, setParams] = useSearchParams();
  const filters = {
    category: params.get('category') || '',
    provider: params.get('provider') || '',
    min_premium: params.get('min_premium') || '',
    max_premium: params.get('max_premium') || '',
    sort: params.get('sort') || '',
  };
  const key = JSON.stringify(filters);
  const plans = useAsync(() => getPlans(filters), [key]);
  const categories = useAsync(getCategories, []);
  const providers = useAsync(getProviders, []);
  const compare = useCompare();
  const [range, setRange] = useState({ min: filters.min_premium, max: filters.max_premium });

  function setFilter(name, value) {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value);
    else next.delete(name);
    setParams(next, { replace: true });
  }

  function applyRange(e) {
    e.preventDefault();
    const next = new URLSearchParams(params);
    ['min', 'max'].forEach((k) => {
      const v = range[k];
      if (v && Number(v) >= 0) next.set(`${k}_premium`, v);
      else next.delete(`${k}_premium`);
    });
    setParams(next, { replace: true });
  }

  function reset() {
    setRange({ min: '', max: '' });
    setParams(filters.category ? { category: filters.category } : {}, { replace: true });
  }

  const catList = categories.data?.length ? categories.data : CATEGORIES;
  const activeCat = catList.find((c) => c.slug === filters.category);

  return (
    <>
      <div className="container page">
        <div className="page-header">
          <div>
            <h1>{activeCat ? `${activeCat.name} plans` : 'All insurance plans'}</h1>
            <p>{activeCat?.description || 'Compare plans from trusted providers and pick the cover that fits you.'}</p>
          </div>
          <div className="field" style={{ minWidth: 220 }}>
            <label htmlFor="sort">Sort by</label>
            <select id="sort" value={filters.sort} onChange={(e) => setFilter('sort', e.target.value)}>
              {SORTS.map((s) => (
                <option key={s.value} value={s.value}>{s.label}</option>
              ))}
            </select>
          </div>
        </div>

        <div className="chips" role="group" aria-label="Category" style={{ marginBottom: 24 }}>
          <button type="button" className="chip" aria-pressed={!filters.category} onClick={() => setFilter('category', '')}>All</button>
          {catList.map((c) => (
            <button key={c.slug} type="button" className="chip" aria-pressed={filters.category === c.slug} onClick={() => setFilter('category', c.slug)}>
              {c.name}
            </button>
          ))}
        </div>

        <div className="plans-layout">
          <Card as="aside" className="filters" aria-label="Filters">
            <h2 style={{ fontSize: '1.1rem' }}>Filters</h2>
            <div className="form">
              <FormField label="Provider">
                <select value={filters.provider} onChange={(e) => setFilter('provider', e.target.value)}>
                  <option value="">All providers</option>
                  {(providers.data || []).map((p) => (
                    <option key={p.id} value={p.slug}>{p.name}</option>
                  ))}
                </select>
              </FormField>
              <form className="form" onSubmit={applyRange}>
                <FormField label="Min premium (₹/year)">
                  <input type="number" min="0" inputMode="numeric" value={range.min} onChange={(e) => setRange((r) => ({ ...r, min: e.target.value }))} />
                </FormField>
                <FormField label="Max premium (₹/year)">
                  <input type="number" min="0" inputMode="numeric" value={range.max} onChange={(e) => setRange((r) => ({ ...r, max: e.target.value }))} />
                </FormField>
                <Button type="submit" variant="secondary" block>Apply</Button>
              </form>
              <Button variant="ghost" onClick={reset}>Reset filters</Button>
            </div>
          </Card>

          <section aria-label="Plan results" aria-live="polite">
            <AsyncView
              state={plans}
              loadingLabel="Finding the best plans…"
              empty={<EmptyState title="No plans match your filters" message="Try widening the premium range or choosing another provider." action={<Button onClick={reset}>Reset filters</Button>} />}
            >
              {(list) => (
                <>
                  <p className="small muted">{list.length} plan{list.length === 1 ? '' : 's'} found · select up to 3 to compare</p>
                  <div className="grid-2">
                    {list.map((p) => (
                      <PlanCard key={p.id} plan={p} selected={compare.isSelected(p.id)} compareDisabled={compare.isFull} onToggleCompare={compare.toggle} />
                    ))}
                  </div>
                </>
              )}
            </AsyncView>
          </section>
        </div>
      </div>
      <CompareBar items={compare.items} onRemove={compare.remove} onClear={compare.clear} />
    </>
  );
}
