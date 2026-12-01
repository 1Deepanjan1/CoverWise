import { useState } from 'react';
import { hasErrors } from '../utils/validation.js';
import { Button, FormField } from './ui.jsx';

const EMPTY = { card_holder: '', card_number: '', card_expiry: '', card_cvv: '' };

function formatCardNumber(v) {
  return v.replace(/\D/g, '').slice(0, 19).replace(/(.{4})/g, '$1 ').trim();
}

function formatExpiry(v) {
  const d = v.replace(/\D/g, '').slice(0, 4);
  return d.length > 2 ? `${d.slice(0, 2)}/${d.slice(2)}` : d;
}

export function validateCard(v) {
  const digits = v.card_number.replace(/\s/g, '');
  const errs = {
    card_holder: v.card_holder.trim().length >= 2 ? '' : 'Name on card is required.',
    card_number: /^\d{13,19}$/.test(digits) ? '' : 'Enter a valid card number.',
    card_expiry: '',
    card_cvv: /^\d{3,4}$/.test(v.card_cvv) ? '' : 'Enter the 3 or 4 digit CVV.',
  };
  const m = /^(\d{2})\/(\d{2})$/.exec(v.card_expiry);
  if (!m || Number(m[1]) < 1 || Number(m[1]) > 12) errs.card_expiry = 'Use MM/YY format.';
  else {
    const now = new Date();
    const exp = new Date(2000 + Number(m[2]), Number(m[1]), 1); // first day after expiry month
    if (exp <= now) errs.card_expiry = 'This card has expired.';
  }
  return errs;
}

/** Simulated card form. Card data lives only in this component's state and is cleared after each submit. */
export default function CardForm({ amountLabel, onPay, pending }) {
  const [v, setV] = useState(EMPTY);
  const [errors, setErrors] = useState({});

  const set = (name, value) => setV((cur) => ({ ...cur, [name]: value }));
  const blur = (e) => setErrors((er) => ({ ...er, [e.target.name]: validateCard(v)[e.target.name] }));

  async function submit(e) {
    e.preventDefault();
    const errs = validateCard(v);
    setErrors(errs);
    if (hasErrors(errs)) return;
    const payload = { ...v, card_number: v.card_number.replace(/\s/g, ''), card_holder: v.card_holder.trim() };
    // Clear sensitive fields right away; the payload is only held for this single request.
    setV((cur) => ({ ...EMPTY, card_holder: cur.card_holder }));
    await onPay(payload);
  }

  return (
    <form className="form" onSubmit={submit} noValidate autoComplete="off">
      <FormField label="Name on card" error={errors.card_holder}>
        <input name="card_holder" value={v.card_holder} onChange={(e) => set('card_holder', e.target.value)} onBlur={blur} autoComplete="cc-name" />
      </FormField>
      <FormField label="Card number" error={errors.card_number}>
        <input name="card_number" inputMode="numeric" value={v.card_number} onChange={(e) => set('card_number', formatCardNumber(e.target.value))} onBlur={blur} autoComplete="cc-number" placeholder="4111 1111 1111 1111" />
      </FormField>
      <div className="form-grid">
        <FormField label="Expiry (MM/YY)" error={errors.card_expiry}>
          <input name="card_expiry" inputMode="numeric" value={v.card_expiry} onChange={(e) => set('card_expiry', formatExpiry(e.target.value))} onBlur={blur} autoComplete="cc-exp" placeholder="12/29" />
        </FormField>
        <FormField label="CVV" error={errors.card_cvv}>
          <input name="card_cvv" type="password" inputMode="numeric" maxLength={4} value={v.card_cvv} onChange={(e) => set('card_cvv', e.target.value.replace(/\D/g, ''))} onBlur={blur} autoComplete="cc-csc" />
        </FormField>
      </div>
      <Button type="submit" size="lg" variant="accent" loading={pending}>
        {pending ? 'Processing payment…' : `Pay ${amountLabel}`}
      </Button>
    </form>
  );
}
