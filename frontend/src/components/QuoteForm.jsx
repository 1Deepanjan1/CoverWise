import { useState } from 'react';
import { formatCurrency } from '../utils/format.js';
import { hasErrors, validateRange } from '../utils/validation.js';
import { Button, FormField } from './ui.jsx';

/** Which inputs each category asks for (mirrors the quote-service rules). */
export const CATEGORY_FIELDS = {
  health: ['age', 'sum_insured', 'term_years', 'members', 'smoker'],
  life: ['age', 'sum_insured', 'term_years', 'smoker'],
  motor: ['age', 'vehicle_age', 'sum_insured'],
  travel: ['age', 'trip_days', 'members'],
};

function termRange(category) {
  return category === 'life' ? [10, 40] : [1, 3];
}

function initialValues(plan) {
  const cat = plan.category?.slug;
  const [tMin, tMax] = termRange(cat);
  const term = Math.min(Math.max(plan.term_years || tMin, tMin), tMax);
  return { age: '30', sum_insured: String(plan.sum_insured || ''), term_years: String(term), members: '1', smoker: false, vehicle_age: '2', trip_days: '7' };
}

export function validateQuote(values, plan) {
  const cat = plan.category?.slug;
  const fields = CATEGORY_FIELDS[cat] || ['age'];
  const minAge = Math.max(18, plan.min_age || 18);
  const maxAge = Math.min(80, plan.max_age || 80);
  const [tMin, tMax] = termRange(cat);
  const errs = {};
  if (fields.includes('age')) errs.age = validateRange(values.age, minAge, maxAge, cat === 'motor' ? 'Owner age' : 'Age');
  if (fields.includes('sum_insured')) {
    const min = Math.round(plan.sum_insured * 0.5);
    const max = Math.round(plan.sum_insured * 2);
    errs.sum_insured = validateRange(values.sum_insured, min, max, cat === 'motor' ? 'IDV' : 'Sum insured');
  }
  if (fields.includes('term_years')) errs.term_years = validateRange(values.term_years, tMin, tMax, 'Term');
  if (fields.includes('members')) errs.members = validateRange(values.members, 1, 6, 'Members');
  if (fields.includes('vehicle_age')) errs.vehicle_age = validateRange(values.vehicle_age, 0, 15, 'Vehicle age');
  if (fields.includes('trip_days')) errs.trip_days = validateRange(values.trip_days, 1, 180, 'Trip duration');
  return errs;
}

export function buildQuotePayload(values, plan) {
  const fields = CATEGORY_FIELDS[plan.category?.slug] || ['age'];
  const payload = { plan_id: plan.id };
  fields.forEach((f) => {
    payload[f] = f === 'smoker' ? Boolean(values.smoker) : Number(values[f]);
  });
  return payload;
}

export default function QuoteForm({ plan, onSubmit, pending }) {
  const cat = plan.category?.slug;
  const fields = CATEGORY_FIELDS[cat] || ['age'];
  const [values, setValues] = useState(() => initialValues(plan));
  const [errors, setErrors] = useState({});
  const [tMin, tMax] = termRange(cat);

  const change = (e) => {
    const { name, type, checked, value } = e.target;
    setValues((v) => ({ ...v, [name]: type === 'checkbox' ? checked : value }));
  };
  const blur = (e) => setErrors((er) => ({ ...er, [e.target.name]: validateQuote(values, plan)[e.target.name] }));

  function submit(e) {
    e.preventDefault();
    const errs = validateQuote(values, plan);
    setErrors(errs);
    if (!hasErrors(errs)) onSubmit(buildQuotePayload(values, plan));
  }

  const num = (name, label, hint, extra = {}) => (
    <FormField key={name} label={label} error={errors[name]} hint={hint}>
      <input name={name} type="number" inputMode="numeric" value={values[name]} onChange={change} onBlur={blur} {...extra} />
    </FormField>
  );

  return (
    <form className="form" onSubmit={submit} noValidate>
      <div className="form-grid">
        {fields.includes('age') && num('age', cat === 'motor' ? 'Owner age' : cat === 'health' ? 'Age of eldest member' : 'Your age', `${Math.max(18, plan.min_age || 18)}–${Math.min(80, plan.max_age || 80)} years`)}
        {fields.includes('sum_insured') &&
          num('sum_insured', cat === 'motor' ? 'Insured declared value (IDV, ₹)' : 'Sum insured (₹)', `${formatCurrency(plan.sum_insured * 0.5)} – ${formatCurrency(plan.sum_insured * 2)}`, { step: 10000 })}
        {fields.includes('term_years') && num('term_years', 'Policy term (years)', `${tMin}–${tMax} years`)}
        {fields.includes('members') && num('members', cat === 'travel' ? 'Travellers' : 'Members covered', '1–6')}
        {fields.includes('vehicle_age') && num('vehicle_age', 'Vehicle age (years)', '0–15 years')}
        {fields.includes('trip_days') && num('trip_days', 'Trip duration (days)', '1–180 days')}
      </div>
      {fields.includes('smoker') && (
        <label className="checkbox">
          <input type="checkbox" name="smoker" checked={values.smoker} onChange={change} />
          I use tobacco / smoke
        </label>
      )}
      <Button type="submit" size="lg" loading={pending}>
        {pending ? 'Calculating…' : 'Get my quote'}
      </Button>
    </form>
  );
}
