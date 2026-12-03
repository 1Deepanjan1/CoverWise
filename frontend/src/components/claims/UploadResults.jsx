const TEXT = { waiting: 'Waiting…', uploading: 'Uploading…', done: 'Uploaded', failed: 'Failed' };

/** Per-file upload progress/outcome. results: [{key, name, status, message}]. Announced politely. */
export default function UploadResults({ results }) {
  if (!results || results.length === 0) return null;
  return (
    <ul className="upload-results" aria-live="polite" aria-label="Document upload status">
      {results.map((r) => (
        <li key={r.key} className={`upload-result upload-${r.status}`}>
          <span className="doc-pick-name">{r.name}</span>
          <span>
            <strong>{TEXT[r.status] || r.status}</strong>
            {r.message && <span>: {r.message}</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}
