import { useId, useState } from 'react';
import { CLAIM_DOC_TYPES, CLAIM_DOCUMENT_ACCEPT, formatBytes, validateClaimFile } from '../../utils/claimDocuments.js';
import { Button } from '../ui.jsx';

let nextKey = 0;

/**
 * File input for claim supporting documents. `items` is [{key, file, docType}] (controlled).
 * Files that fail the client-side checks (type, 5 MB, count) are not added; the reasons are shown inline.
 */
export default function ClaimFilePicker({ items, onChange, max, disabled, label = 'Supporting documents (optional)' }) {
  const id = useId();
  const [error, setError] = useState('');
  const room = Math.max(0, max - items.length);
  const hintId = `${id}-hint`;
  const errId = `${id}-err`;

  function pick(e) {
    const chosen = Array.from(e.target.files || []);
    e.target.value = ''; // allow picking the same file again after removing it
    const problems = [];
    const added = [];
    chosen.forEach((file) => {
      const msg = validateClaimFile(file);
      if (msg) problems.push(msg);
      else if (added.length >= room) problems.push(`${file.name}: you can attach up to ${max} files in total.`);
      else added.push({ key: `f${(nextKey += 1)}`, file, docType: 'invoice' });
    });
    setError(problems.join(' '));
    if (added.length) onChange([...items, ...added]);
  }

  const setType = (key, docType) => onChange(items.map((it) => (it.key === key ? { ...it, docType } : it)));
  const remove = (key) => {
    onChange(items.filter((it) => it.key !== key));
    setError('');
  };

  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="file"
        multiple
        accept={CLAIM_DOCUMENT_ACCEPT}
        onChange={pick}
        disabled={disabled || room === 0}
        aria-invalid={error ? 'true' : undefined}
        aria-describedby={[hintId, error && errId].filter(Boolean).join(' ')}
      />
      <span id={hintId} className="field-hint">
        PDF, JPG or PNG, up to 5 MB each. {room === 0 ? `Maximum of ${max} files reached.` : `You can add ${room} more.`}
      </span>
      {error && <span id={errId} className="field-error" role="alert">{error}</span>}
      {items.length > 0 && (
        <ul className="doc-picks">
          {items.map((it) => (
            <li key={it.key} className="doc-pick">
              <span className="doc-pick-name">
                {it.file.name} <span className="small muted">({formatBytes(it.file.size)})</span>
              </span>
              <label className="sr-only" htmlFor={`${id}-${it.key}`}>Document type for {it.file.name}</label>
              <select id={`${id}-${it.key}`} value={it.docType} onChange={(e) => setType(it.key, e.target.value)} disabled={disabled}>
                {CLAIM_DOC_TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
              <Button variant="ghost" size="sm" onClick={() => remove(it.key)} disabled={disabled} aria-label={`Remove ${it.file.name}`}>
                Remove
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
