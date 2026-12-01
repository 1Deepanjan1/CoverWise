import { useState } from 'react';
import { hasErrors } from '../../utils/validation.js';
import { Button, ErrorMessage, FormField, Modal } from '../ui.jsx';

const CATEGORIES = ['health', 'life', 'motor', 'travel'];

function toForm(plan) {
  return {
    provider_id: plan?.provider?.id ? String(plan.provider.id) : '',
    category_slug: plan?.category?.slug || 'health',
    name: plan?.name || '',
    base_premium: plan?.base_premium ?? '',
    sum_insured: plan?.sum_insured ?? '',
    term_years: plan?.term_years ?? 1,
    coverage_summary: plan?.coverage_summary || '',
    benefits: (plan?.benefits || []).join('\n'),
    exclusions: (plan?.exclusions || []).join('\n'),
    features: Object.entries(plan?.features || {}).map(([k, v]) => `${k}: ${v}`).join('\n'),
    min_age: plan?.min_age ?? 18,
    max_age: plan?.max_age ?? 65,
    is_popular: Boolean(plan?.is_popular),
    is_active: plan ? Boolean(plan.is_active) : true,
  };
}

const lines = (s) => s.split('\n').map((x) => x.trim()).filter(Boolean);

function parseFeatures(s) {
  const out = {};
  lines(s).forEach((line) => {
    const i = line.indexOf(':');
    if (i > 0) {
      const key = line.slice(0, i).trim();
      const raw = line.slice(i + 1).trim();
      out[key] = raw === 'true' ? true : raw === 'false' ? false : raw !== '' && !Number.isNaN(Number(raw)) ? Number(raw) : raw;
    }
  });
  return out;
}

function validate(f) {
  const num = (v) => v !== '' && !Number.isNaN(Number(v)) && Number(v) > 0;
  return {
    provider_id: f.provider_id ? '' : 'Choose a provider.',
    name: f.name.trim().length >= 3 ? '' : 'Name must be at least 3 characters.',
    base_premium: num(f.base_premium) ? '' : 'Enter a positive premium.',
    sum_insured: num(f.sum_insured) ? '' : 'Enter a positive sum insured.',
    term_years: num(f.term_years) ? '' : 'Enter the term in years.',
    coverage_summary: f.coverage_summary.trim().length >= 10 ? '' : 'Summary must be at least 10 characters.',
    max_age: Number(f.max_age) >= Number(f.min_age) ? '' : 'Max age must be ≥ min age.',
  };
}

export default function PlanEditor({ plan, providers, onSave, onClose }) {
  const [f, setF] = useState(() => toForm(plan));
  const [errors, setErrors] = useState({});
  const [pending, setPending] = useState(false);
  const [error, setError] = useState(null);

  const change = (e) => {
    const { name, type, checked, value } = e.target;
    setF((cur) => ({ ...cur, [name]: type === 'checkbox' ? checked : value }));
  };

  async function submit(e) {
    e.preventDefault();
    const errs = validate(f);
    setErrors(errs);
    if (hasErrors(errs)) return;
    const payload = {
      provider_id: Number(f.provider_id),
      category_slug: f.category_slug,
      name: f.name.trim(),
      base_premium: Number(f.base_premium),
      sum_insured: Number(f.sum_insured),
      term_years: Number(f.term_years),
      coverage_summary: f.coverage_summary.trim(),
      benefits: lines(f.benefits),
      exclusions: lines(f.exclusions),
      features: parseFeatures(f.features),
      min_age: Number(f.min_age),
      max_age: Number(f.max_age),
      is_popular: f.is_popular,
    };
    if (plan) payload.is_active = f.is_active;
    setPending(true);
    setError(null);
    try {
      await onSave(payload);
    } catch (err) {
      setError(err);
      setPending(false);
    }
  }

  const input = (name, label, props = {}) => (
    <FormField label={label} error={errors[name]}>
      <input name={name} value={f[name]} onChange={change} {...props} />
    </FormField>
  );
  const area = (name, label, hint) => (
    <FormField label={label} hint={hint} error={errors[name]}>
      <textarea name={name} value={f[name]} onChange={change} rows={3} />
    </FormField>
  );

  return (
    <Modal title={plan ? `Edit ${plan.name}` : 'Create plan'} onClose={onClose}>
      <form className="form" onSubmit={submit} noValidate>
        <div className="form-grid">
          <FormField label="Provider" error={errors.provider_id}>
            <select name="provider_id" value={f.provider_id} onChange={change}>
              <option value="">Select…</option>
              {providers.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </FormField>
          <FormField label="Category">
            <select name="category_slug" value={f.category_slug} onChange={change}>
              {CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </FormField>
        </div>
        {input('name', 'Plan name')}
        <div className="form-grid">
          {input('base_premium', 'Base premium (₹/yr)', { type: 'number', min: 1 })}
          {input('sum_insured', 'Sum insured (₹)', { type: 'number', min: 1 })}
          {input('term_years', 'Term (years)', { type: 'number', min: 1 })}
          {input('min_age', 'Min age', { type: 'number', min: 0 })}
          {input('max_age', 'Max age', { type: 'number', min: 0 })}
        </div>
        {area('coverage_summary', 'Coverage summary')}
        {area('benefits', 'Benefits', 'One per line')}
        {area('exclusions', 'Exclusions', 'One per line')}
        {area('features', 'Features', 'One "key: value" per line')}
        <label className="checkbox"><input type="checkbox" name="is_popular" checked={f.is_popular} onChange={change} /> Mark as popular</label>
        {plan && <label className="checkbox"><input type="checkbox" name="is_active" checked={f.is_active} onChange={change} /> Active (visible to customers)</label>}
        <ErrorMessage error={error} />
        <div className="row">
          <Button type="submit" loading={pending}>{plan ? 'Save changes' : 'Create plan'}</Button>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
        </div>
      </form>
    </Modal>
  );
}
