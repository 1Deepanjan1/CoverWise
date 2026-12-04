import { useId, useState } from 'react';
import { formatBytes } from '../../utils/claimDocuments.js';
import { KYC_DOC_TYPES, KYC_DOCUMENT_ACCEPT, validateKycFile } from '../../utils/kyc.js';
import { Button, ErrorMessage, FormField } from '../ui.jsx';

export const CONSENT_TEXT = 'I consent to CoverWise running a simulated KYC check on this document. I understand this is a demo, not an official identity verification, and I am using a fictional document.';

/** Upload form for one identity document. `onSubmit(file, docType, consent)` is owned by the page. */
export default function KycSubmitForm({ onSubmit }) {
  const id = useId();
  const [docType, setDocType] = useState('PAN');
  const [file, setFile] = useState(null);
  const [consent, setConsent] = useState(false);
  const [errors, setErrors] = useState({});
  const [pending, setPending] = useState(false);
  const [error, setError] = useState(null);
  const fileHint = `${id}-file-hint`;
  const fileErr = `${id}-file-err`;
  const consentErr = `${id}-consent-err`;

  function pick(e) {
    const chosen = e.target.files?.[0] || null;
    e.target.value = ''; // allow picking the same file again
    const msg = chosen ? validateKycFile(chosen) : '';
    setFile(msg ? null : chosen);
    setErrors((er) => ({ ...er, file: msg }));
  }

  async function submit(e) {
    e.preventDefault();
    const errs = {
      file: file ? '' : 'Choose a photo or scan of your document.',
      consent: consent ? '' : 'Please tick the consent box to continue.',
    };
    setErrors(errs);
    if (errs.file || errs.consent) return;
    setPending(true);
    setError(null);
    try {
      await onSubmit(file, docType, consent);
      setFile(null);
      setConsent(false);
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  return (
    <form className="doc-uploader" onSubmit={submit} noValidate aria-label="Submit identity document">
      <FormField label="Document type">
        <select value={docType} onChange={(e) => setDocType(e.target.value)} disabled={pending}>
          {KYC_DOC_TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </FormField>
      <div className="field">
        <label htmlFor={`${id}-file`}>Document file</label>
        <input
          id={`${id}-file`}
          type="file"
          accept={KYC_DOCUMENT_ACCEPT}
          onChange={pick}
          disabled={pending}
          aria-invalid={errors.file ? 'true' : undefined}
          aria-describedby={[fileHint, errors.file && fileErr].filter(Boolean).join(' ')}
        />
        <span id={fileHint} className="field-hint">
          PDF, JPG or PNG, up to 5 MB. Make sure your name and date of birth are readable.
          {file && <> Selected: <strong className="doc-pick-name">{file.name}</strong> ({formatBytes(file.size)})</>}
        </span>
        {errors.file && <span id={fileErr} className="field-error" role="alert">{errors.file}</span>}
      </div>
      <div>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={consent}
            onChange={(e) => setConsent(e.target.checked)}
            disabled={pending}
            required
            aria-invalid={errors.consent ? 'true' : undefined}
            aria-describedby={errors.consent ? consentErr : undefined}
          />
          {CONSENT_TEXT}
        </label>
        {errors.consent && <span id={consentErr} className="field-error" role="alert">{errors.consent}</span>}
      </div>
      <ErrorMessage error={error} />
      <div>
        <Button type="submit" size="sm" loading={pending}>{pending ? 'Submitting…' : 'Submit for verification'}</Button>
      </div>
    </form>
  );
}
