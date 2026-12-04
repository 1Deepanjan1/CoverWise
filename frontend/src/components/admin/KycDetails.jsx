import { formatDate } from '../../utils/format.js';

const SEVERITY_LABEL = { flag: 'Flag', review: 'Review', info: 'Info' };

/** Document vs profile comparison, automated findings and the masked OCR preview for one KYC submission. */
export default function KycDetails({ sub }) {
  const x = sub.extracted || {};
  const docDob = x.date_of_birth ? formatDate(x.date_of_birth) : x.year_of_birth ? `Year ${x.year_of_birth}` : '—';

  return (
    <div className="stack">
      <div className="table-wrap">
        <table className="table">
          <caption className="sr-only">Document details compared with the customer profile</caption>
          <thead>
            <tr><th scope="col">Field</th><th scope="col">On document</th><th scope="col">In profile</th></tr>
          </thead>
          <tbody>
            <tr><th scope="row">Name</th><td>{x.name || '—'}</td><td>{sub.customer_name || '—'}</td></tr>
            <tr><th scope="row">Date of birth</th><td>{docDob}</td><td>{sub.profile_date_of_birth ? formatDate(sub.profile_date_of_birth) : '—'}</td></tr>
            <tr><th scope="row">ID number</th><td>{x.id_number_masked || '—'}</td><td>—</td></tr>
            <tr><th scope="row">Expiry date</th><td>{x.expiry_date ? formatDate(x.expiry_date) : '—'}</td><td>—</td></tr>
          </tbody>
        </table>
      </div>
      {x.other_id_types?.length > 0 && (
        <p className="small doc-note">Other ID types mentioned in the document: {x.other_id_types.join(', ')}</p>
      )}
      {!sub.extracted && sub.verification_status !== 'PENDING' && (
        <p className="small doc-note">No details could be read from this document automatically.</p>
      )}

      {sub.findings?.length > 0 && (
        <ul className="doc-findings small" aria-label="Automated findings">
          {sub.findings.map((f, i) => (
            <li key={`${f.code}-${i}`} className={`finding finding-${f.severity}`}>
              <span className="finding-tag">{SEVERITY_LABEL[f.severity] || f.severity}</span> {f.message}
              {f.admin_message && <div className="muted">Admin note: {f.admin_message}</div>}
            </li>
          ))}
        </ul>
      )}

      <details className="doc-ocr" open>
        <summary className="small">Extracted text preview (masked){sub.ocr_engine ? ` — ${sub.ocr_engine}` : ''}</summary>
        <pre>{sub.ocr_text_preview || 'No text preview available.'}</pre>
      </details>
      {sub.sha256 && <p className="small muted doc-pick-name" style={{ margin: 0 }}>SHA-256: {sub.sha256}</p>}
    </div>
  );
}
