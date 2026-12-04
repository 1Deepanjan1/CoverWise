import { useState } from 'react';
import { downloadKycFile, getProfile, submitKyc, updateProfile } from '../api/client.js';
import KycSection from '../components/kyc/KycSection.jsx';
import { Alert, AsyncView, Button, Card, ErrorMessage, FormField } from '../components/ui.jsx';
import { useAsync } from '../hooks/useAsync.js';
import { useKyc } from '../hooks/useKyc.js';
import { todayISO } from '../utils/format.js';
import { hasErrors } from '../utils/validation.js';

// While KYC is open or verified the service refuses name / date-of-birth changes (409 KYC_LOCKED).
const KYC_LOCKING = ['PENDING', 'UNDER_REVIEW', 'VERIFIED'];
const LOCK_HINT = 'Used for identity verification; it cannot be changed while KYC is in progress or verified.';

const FIELDS = ['full_name', 'phone', 'date_of_birth', 'gender', 'address', 'city', 'state', 'pincode'];

function validate(v) {
  return {
    full_name: v.full_name.trim().length >= 2 ? '' : 'Full name is required.',
    phone: !v.phone || /^[0-9+\-\s]{7,15}$/.test(v.phone) ? '' : 'Enter a valid phone number.',
    date_of_birth: v.date_of_birth && v.date_of_birth > todayISO() ? 'Date of birth cannot be in the future.' : '',
    pincode: !v.pincode || /^\d{6}$/.test(v.pincode) ? '' : 'Pincode must be 6 digits.',
  };
}

function ProfileForm({ profile, identityLocked }) {
  const [v, setV] = useState(() => Object.fromEntries(FIELDS.map((f) => [f, profile[f] ?? ''])));
  const [errors, setErrors] = useState({});
  const [pending, setPending] = useState(false);
  const [error, setError] = useState(null);
  const [saved, setSaved] = useState(false);

  const change = (e) => {
    setSaved(false);
    setV((cur) => ({ ...cur, [e.target.name]: e.target.value }));
  };
  const blur = (e) => setErrors((er) => ({ ...er, [e.target.name]: validate(v)[e.target.name] }));

  async function submit(e) {
    e.preventDefault();
    const errs = validate(v);
    setErrors(errs);
    if (hasErrors(errs)) return;
    // Send only non-empty values so optional fields are not overwritten with invalid blanks.
    const body = {};
    FIELDS.forEach((f) => {
      const val = typeof v[f] === 'string' ? v[f].trim() : v[f];
      if (val !== '' && val !== null) body[f] = val;
    });
    setPending(true);
    setError(null);
    try {
      const updated = await updateProfile(body);
      setV(Object.fromEntries(FIELDS.map((f) => [f, updated?.[f] ?? body[f] ?? ''])));
      setSaved(true);
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  const input = (name, label, props = {}, hint) => (
    <FormField label={label} error={errors[name]} hint={hint}>
      <input name={name} value={v[name]} onChange={change} onBlur={blur} {...props} />
    </FormField>
  );

  return (
    <form className="form" onSubmit={submit} noValidate>
      <div className="form-grid">
        {input('full_name', 'Full name', { autoComplete: 'name' }, identityLocked ? LOCK_HINT : undefined)}
        <FormField label="Email" hint="Email cannot be changed.">
          <input value={profile.email || ''} readOnly disabled />
        </FormField>
        {input('phone', 'Phone', { type: 'tel', autoComplete: 'tel' })}
        {input('date_of_birth', 'Date of birth', { type: 'date', max: todayISO() }, identityLocked ? LOCK_HINT : undefined)}
        <FormField label="Gender">
          <select name="gender" value={v.gender} onChange={change}>
            <option value="">Prefer not to say</option>
            <option value="male">Male</option>
            <option value="female">Female</option>
            <option value="other">Other</option>
          </select>
        </FormField>
        {input('pincode', 'Pincode', { inputMode: 'numeric', maxLength: 6, autoComplete: 'postal-code' })}
      </div>
      {input('address', 'Address', { autoComplete: 'street-address' })}
      <div className="form-grid">
        {input('city', 'City', { autoComplete: 'address-level2' })}
        {input('state', 'State', { autoComplete: 'address-level1' })}
      </div>
      {saved && <Alert tone="success"><p>Profile saved.</p></Alert>}
      {error?.code === 'KYC_LOCKED' ? (
        <div className="alert alert-warning" role="alert">
          <p><strong>Name and date of birth are locked. </strong>{error.message}</p>
        </div>
      ) : (
        <ErrorMessage error={error} />
      )}
      <div>
        <Button type="submit" loading={pending}>{pending ? 'Saving…' : 'Save changes'}</Button>
      </div>
    </form>
  );
}

export default function Profile() {
  const profile = useAsync(getProfile, []);
  const kyc = useKyc();
  const identityLocked = KYC_LOCKING.includes(kyc.data?.status);

  async function sendKyc(file, docType, consent) {
    await submitKyc(file, docType, consent);
    kyc.reload(); // the new submission is PENDING, so the hook polls until the checks finish
  }
  return (
    <div className="container page" style={{ maxWidth: 860 }}>
      <div className="page-header">
        <div>
          <h1>My profile</h1>
          <p>Keep your details up to date for faster quotes and claims.</p>
        </div>
      </div>
      <Card>
        <AsyncView state={profile} loadingLabel="Loading profile…" isEmpty={(d) => !d}>
          {(p) => <ProfileForm profile={p} identityLocked={identityLocked} />}
        </AsyncView>
      </Card>
      <Card as="section" aria-labelledby="kyc-title" style={{ marginTop: 'var(--space-4)' }}>
        <h2 id="kyc-title" className="card-title">Identity verification (KYC) — simulated</h2>
        <p className="small muted" style={{ marginTop: 0 }}>
          Verify your identity once with a government ID. Your name and date of birth must be saved in your profile first.
        </p>
        <AsyncView state={kyc} loadingLabel="Loading verification status…" isEmpty={(d) => !d}>
          {(k) => <KycSection kyc={k} onSubmit={sendKyc} onDownload={(s) => downloadKycFile(s.id, s.filename)} />}
        </AsyncView>
      </Card>
    </div>
  );
}
