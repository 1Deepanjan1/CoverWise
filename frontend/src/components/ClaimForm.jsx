import { useState } from 'react';
import { formatCover, todayISO } from '../utils/format.js';
import { MAX_CLAIM_DOCUMENTS } from '../utils/claimDocuments.js';
import { hasErrors } from '../utils/validation.js';
import ClaimFilePicker from './claims/ClaimFilePicker.jsx';
import { Button, FormField } from './ui.jsx';

export const CLAIM_TYPES = ['hospitalization', 'accident', 'theft', 'death', 'trip_cancellation', 'baggage_loss', 'medical', 'other'];
const LABELS = {
  hospitalization: 'Hospitalisation',
  accident: 'Accident',
  theft: 'Theft',
  death: 'Death',
  trip_cancellation: 'Trip cancellation',
  baggage_loss: 'Baggage loss',
  medical: 'Medical',
  other: 'Other',
};

function validate(v, policies) {
  const policy = policies.find((p) => String(p.id) === String(v.policy_id));
  const amt = Number(v.amount_claimed);
  const errs = {
    policy_id: policy ? '' : 'Choose an active policy.',
    claim_type: CLAIM_TYPES.includes(v.claim_type) ? '' : 'Choose a claim type.',
    incident_date: '',
    amount_claimed: '',
    description: '',
  };
  if (!v.incident_date) errs.incident_date = 'Incident date is required.';
  else if (v.incident_date > todayISO()) errs.incident_date = 'Incident date cannot be in the future.';
  else if (policy?.start_date && v.incident_date < String(policy.start_date).slice(0, 10)) errs.incident_date = 'Incident date must be within the policy term.';
  if (!v.amount_claimed || Number.isNaN(amt) || amt <= 0) errs.amount_claimed = 'Enter the amount you are claiming.';
  else if (policy && amt > Number(policy.sum_insured)) errs.amount_claimed = `Amount cannot exceed the sum insured (${formatCover(policy.sum_insured)}).`;
  const len = v.description.trim().length;
  if (len < 10) errs.description = 'Describe what happened (at least 10 characters).';
  else if (len > 2000) errs.description = 'Description must be under 2000 characters.';
  return errs;
}

/** onSubmit(payload, files) where files is [{key, file, docType}] to upload after the claim is created. */
export default function ClaimForm({ policies, initialPolicyId, onSubmit, pending, pendingLabel = 'Submitting…' }) {
  const [v, setV] = useState({
    policy_id: initialPolicyId && policies.some((p) => String(p.id) === String(initialPolicyId)) ? String(initialPolicyId) : policies[0] ? String(policies[0].id) : '',
    claim_type: '',
    incident_date: '',
    amount_claimed: '',
    description: '',
  });
  const [errors, setErrors] = useState({});
  const [files, setFiles] = useState([]);
  const change = (e) => setV((cur) => ({ ...cur, [e.target.name]: e.target.value }));
  const blur = (e) => setErrors((er) => ({ ...er, [e.target.name]: validate(v, policies)[e.target.name] }));

  async function submit(e) {
    e.preventDefault();
    const errs = validate(v, policies);
    setErrors(errs);
    if (hasErrors(errs)) return;
    const ok = await onSubmit({
      policy_id: Number(v.policy_id),
      claim_type: v.claim_type,
      incident_date: v.incident_date,
      amount_claimed: Number(v.amount_claimed),
      description: v.description.trim(),
    }, files);
    if (ok) {
      setV((cur) => ({ ...cur, claim_type: '', incident_date: '', amount_claimed: '', description: '' }));
      setFiles([]);
    }
  }

  return (
    <form className="form" onSubmit={submit} noValidate>
      <FormField label="Policy" error={errors.policy_id}>
        <select name="policy_id" value={v.policy_id} onChange={change} onBlur={blur}>
          {policies.map((p) => (
            <option key={p.id} value={p.id}>
              {p.policy_number} — {p.plan_name}
            </option>
          ))}
        </select>
      </FormField>
      <div className="form-grid">
        <FormField label="Claim type" error={errors.claim_type}>
          <select name="claim_type" value={v.claim_type} onChange={change} onBlur={blur}>
            <option value="">Select…</option>
            {CLAIM_TYPES.map((t) => <option key={t} value={t}>{LABELS[t]}</option>)}
          </select>
        </FormField>
        <FormField label="Incident date" error={errors.incident_date}>
          <input name="incident_date" type="date" max={todayISO()} value={v.incident_date} onChange={change} onBlur={blur} />
        </FormField>
      </div>
      <FormField label="Amount claimed (₹)" error={errors.amount_claimed}>
        <input name="amount_claimed" type="number" min="1" inputMode="numeric" value={v.amount_claimed} onChange={change} onBlur={blur} />
      </FormField>
      <FormField label="What happened?" error={errors.description} hint={`${v.description.trim().length}/2000 characters`}>
        <textarea name="description" maxLength={2000} value={v.description} onChange={change} onBlur={blur} />
      </FormField>
      <ClaimFilePicker items={files} onChange={setFiles} max={MAX_CLAIM_DOCUMENTS} disabled={pending} />
      <Button type="submit" loading={pending}>{pending ? pendingLabel : 'Submit claim'}</Button>
    </form>
  );
}
