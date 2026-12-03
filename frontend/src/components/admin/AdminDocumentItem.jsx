import { useState } from 'react';
import { docTypeLabel, formatBytes } from '../../utils/claimDocuments.js';
import { formatCurrency, formatDate, formatDateTime } from '../../utils/format.js';
import StatusBadge from '../StatusBadge.jsx';
import { Button, ErrorMessage, FormField } from '../ui.jsx';

const SEVERITY_LABEL = { flag: 'Flag', review: 'Review', info: 'Info' };

/** One claim document in the admin review dialog. Actions: onReview(doc, decision, note), onRecheck(doc), onDownload(doc). */
export default function AdminDocumentItem({ doc, onReview, onRecheck, onDownload }) {
  const [busy, setBusy] = useState('');
  const [error, setError] = useState(null);
  const [rejecting, setRejecting] = useState(false);
  const [note, setNote] = useState('');
  const [noteError, setNoteError] = useState('');
  const x = doc.extracted || {};

  async function run(kind, fn) {
    setBusy(kind);
    setError(null);
    try {
      await fn();
      return true;
    } catch (err) {
      setError(err);
      return false;
    } finally {
      setBusy('');
    }
  }

  async function reject(e) {
    e.preventDefault();
    const text = note.trim();
    if (!text) return setNoteError('A note is required to reject a document.');
    if (text.length > 500) return setNoteError('Keep the note under 500 characters.');
    setNoteError('');
    if (await run('reject', () => onReview(doc, 'REJECTED', text))) {
      setRejecting(false);
      setNote('');
    }
  }

  return (
    <li className="doc-item">
      <div className="row-between">
        <div>
          <strong className="doc-pick-name">{doc.filename}</strong>
          <div className="small muted">
            {docTypeLabel(doc.doc_type)} · {formatBytes(doc.size_bytes)} · uploaded {formatDate(doc.created_at)}
            {doc.checked_at && <> · checked {formatDateTime(doc.checked_at)}</>}
          </div>
        </div>
        <div className="row">
          <StatusBadge status={doc.verification_status} />
          {doc.review_decision && <StatusBadge status={doc.review_decision} />}
        </div>
      </div>

      {doc.extracted && (
        <dl className="dl small doc-extracted">
          <dt>Name</dt><dd>{x.name || '—'}</dd>
          <dt>Invoice no.</dt><dd>{x.invoice_number || '—'}</dd>
          <dt>Date</dt><dd>{x.date ? formatDate(x.date) : '—'}</dd>
          <dt>Amount</dt><dd>{x.amount != null ? formatCurrency(x.amount, { precise: true }) : '—'}</dd>
          <dt>Provider</dt><dd>{x.provider || '—'}</dd>
        </dl>
      )}

      {doc.findings?.length > 0 && (
        <ul className="doc-findings small" aria-label={`Automated findings for ${doc.filename}`}>
          {doc.findings.map((f, i) => (
            <li key={`${f.code}-${i}`} className={`finding finding-${f.severity}`}>
              <span className="finding-tag">{SEVERITY_LABEL[f.severity] || f.severity}</span> {f.message}
            </li>
          ))}
        </ul>
      )}

      {doc.review_decision && (
        <p className="small doc-note">
          Decision: {doc.review_decision === 'VERIFIED' ? 'verified' : 'rejected'}
          {doc.reviewed_at && <> on {formatDateTime(doc.reviewed_at)}</>}
          {doc.review_note && <> — {doc.review_note}</>}
        </p>
      )}

      {doc.ocr_text_preview && (
        <details className="doc-ocr">
          <summary className="small">Extracted text preview{doc.ocr_engine ? ` (${doc.ocr_engine})` : ''}</summary>
          <pre>{doc.ocr_text_preview}</pre>
        </details>
      )}

      <div className="row">
        <Button variant="secondary" size="sm" onClick={() => run('download', () => onDownload(doc))} loading={busy === 'download'} aria-label={`Download ${doc.filename}`}>Download</Button>
        <Button variant="accent" size="sm" onClick={() => run('verify', () => onReview(doc, 'VERIFIED'))} loading={busy === 'verify'} disabled={Boolean(busy)}>Mark verified</Button>
        <Button variant="danger" size="sm" onClick={() => setRejecting((r) => !r)} disabled={Boolean(busy)} aria-expanded={rejecting}>Reject document</Button>
        <Button variant="ghost" size="sm" onClick={() => run('recheck', () => onRecheck(doc))} loading={busy === 'recheck'} disabled={Boolean(busy) || doc.verification_status === 'PENDING'}>Re-run checks</Button>
      </div>

      {rejecting && (
        <form className="doc-reject" onSubmit={reject} noValidate>
          <FormField label={`Reason for rejecting ${doc.filename}`} error={noteError} hint="Shown to the customer. Max 500 characters.">
            <textarea rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
          </FormField>
          <div className="row">
            <Button type="submit" variant="danger" size="sm" loading={busy === 'reject'}>Confirm rejection</Button>
            <Button variant="ghost" size="sm" onClick={() => { setRejecting(false); setNoteError(''); }}>Cancel</Button>
          </div>
        </form>
      )}
      <ErrorMessage error={error} />
    </li>
  );
}
