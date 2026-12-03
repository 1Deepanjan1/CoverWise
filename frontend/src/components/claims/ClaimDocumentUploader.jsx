import { useState } from 'react';
import { uploadSequentially } from '../../utils/claimDocuments.js';
import { Button } from '../ui.jsx';
import ClaimFilePicker from './ClaimFilePicker.jsx';
import UploadResults from './UploadResults.jsx';

/**
 * "Add documents" panel on the claim detail page. `onUpload(file, docType)` performs one upload
 * (owned by the page); `onFinished()` runs once the batch is done so the page can refresh.
 */
export default function ClaimDocumentUploader({ remaining, onUpload, onFinished }) {
  const [items, setItems] = useState([]);
  const [results, setResults] = useState([]);
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    if (!items.length) return;
    setBusy(true);
    const final = await uploadSequentially(items, onUpload, setResults);
    const failed = new Set(final.filter((r) => r.status === 'failed').map((r) => r.key));
    setItems((cur) => cur.filter((it) => failed.has(it.key))); // keep failed files selected for a retry
    setBusy(false);
    onFinished?.();
  }

  return (
    <form className="doc-uploader" onSubmit={submit} noValidate aria-label="Add supporting documents">
      <ClaimFilePicker items={items} onChange={setItems} max={remaining} disabled={busy} label="Add documents" />
      <UploadResults results={results} />
      <div>
        <Button type="submit" size="sm" loading={busy} disabled={!items.length}>
          {busy ? 'Uploading…' : items.length === 1 ? 'Upload 1 file' : items.length ? `Upload ${items.length} files` : 'Upload files'}
        </Button>
      </div>
    </form>
  );
}
