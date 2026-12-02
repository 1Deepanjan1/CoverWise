import { useState } from 'react';
import { Alert, Button, ErrorMessage, FormField } from '../ui.jsx';

const DOC_TYPES = [
  ['policy_wording', 'Policy wording'],
  ['brochure', 'Brochure'],
  ['claims_guide', 'Claims guide'],
  ['faq', 'FAQ'],
  ['internal_guideline', 'Internal guideline'],
];
const MAX_BYTES = 20 * 1024 * 1024;
const EMPTY = { title: '', doc_type: 'policy_wording', visibility: 'customer', category: '', plan_id: '', provider: '' };

export default function KnowledgeUploadForm({ plans = [], onUpload }) {
  const [form, setForm] = useState(EMPTY);
  const [file, setFile] = useState(null);
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const [serverError, setServerError] = useState(null);
  const [done, setDone] = useState('');
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const planOptions = plans.filter((p) => !form.category || p.category?.slug === form.category);

  function validate() {
    const e = {};
    if (!file) e.file = 'Choose a PDF file.';
    else if (!file.name.toLowerCase().endsWith('.pdf')) e.file = 'Only PDF files are accepted.';
    else if (file.size > MAX_BYTES) e.file = 'PDF files are limited to 20 MB.';
    if (form.title.trim().length < 3) e.title = 'Enter a title of at least 3 characters.';
    return e;
  }

  async function submit(ev) {
    ev.preventDefault();
    const e = validate();
    setErrors(e);
    setServerError(null);
    setDone('');
    if (Object.keys(e).length) return;
    const data = new FormData();
    data.append('file', file);
    Object.entries(form).forEach(([k, v]) => v && data.append(k, k === 'title' ? v.trim() : v));
    setBusy(true);
    try {
      await onUpload(data);
      setDone(`“${form.title.trim()}” uploaded. Indexing runs in the background.`);
      setForm(EMPTY);
      setFile(null);
      ev.target.reset();
    } catch (err) {
      setServerError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card kb-upload" onSubmit={submit} noValidate>
      <div className="kb-wide">
        <h3 style={{ margin: 0 }}>Upload a document</h3>
        <p className="small muted" style={{ margin: '4px 0 0' }}>PDF up to 20 MB. Customer-visible documents can be cited to any signed-in user; “Admins only” documents are never shown to customers.</p>
      </div>
      <FormField label="PDF file" error={errors.file}>
        <input type="file" accept="application/pdf,.pdf" onChange={(e) => setFile(e.target.files?.[0] || null)} />
      </FormField>
      <FormField label="Title" error={errors.title}>
        <input value={form.title} maxLength={200} onChange={set('title')} placeholder="e.g. Aster Care Plus Policy Wording" />
      </FormField>
      <FormField label="Document type">
        <select value={form.doc_type} onChange={set('doc_type')}>
          {DOC_TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </FormField>
      <FormField label="Visible to">
        <select value={form.visibility} onChange={set('visibility')}>
          <option value="customer">Customers and admins</option>
          <option value="admin">Admins only</option>
        </select>
      </FormField>
      <FormField label="Category (optional)">
        <select value={form.category} onChange={(e) => setForm((f) => ({ ...f, category: e.target.value, plan_id: '' }))}>
          <option value="">All categories</option>
          {['health', 'life', 'motor', 'travel'].map((c) => <option key={c} value={c}>{c[0].toUpperCase() + c.slice(1)}</option>)}
        </select>
      </FormField>
      <FormField label="Plan (optional)">
        <select value={form.plan_id} onChange={set('plan_id')}>
          <option value="">Not plan-specific</option>
          {planOptions.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </FormField>
      <FormField label="Provider (optional)">
        <input value={form.provider} maxLength={100} onChange={set('provider')} />
      </FormField>
      <div className="kb-wide row-between">
        <div aria-live="polite">{done && <Alert tone="success">{done}</Alert>}</div>
        <Button type="submit" loading={busy}>Upload and index</Button>
      </div>
      {serverError && <div className="kb-wide"><ErrorMessage error={serverError} /></div>}
    </form>
  );
}
