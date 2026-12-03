// Claim supporting documents: shared constants, client-side checks and the sequential upload loop.
import { errorText } from '../api/client.js';

export const MAX_CLAIM_DOCUMENTS = 5;
export const MAX_CLAIM_DOCUMENT_BYTES = 5 * 1024 * 1024;
export const CLAIM_DOCUMENT_ACCEPT = '.pdf,.jpg,.jpeg,.png';
const ALLOWED_EXTENSIONS = ['pdf', 'jpg', 'jpeg', 'png'];

/** Claim statuses that still accept new documents (mirrors the claims service). */
export const DOCUMENT_UPLOAD_STATUSES = ['SUBMITTED', 'UNDER_REVIEW'];
/** Verification outcomes that need a human look. */
export const ATTENTION_STATUSES = ['FLAGGED', 'MANUAL_REVIEW'];

export const CLAIM_DOC_TYPES = [
  ['invoice', 'Invoice'],
  ['hospital_bill', 'Hospital bill'],
  ['discharge_summary', 'Discharge summary'],
  ['prescription', 'Prescription'],
  ['repair_estimate', 'Repair estimate'],
  ['police_report', 'Police report'],
  ['other', 'Other'],
];
const TYPE_LABELS = Object.fromEntries(CLAIM_DOC_TYPES);

export function docTypeLabel(type) {
  return TYPE_LABELS[type] || type || '—';
}

/** Returns an error message for a file the server would refuse, or '' if it looks acceptable. */
export function validateClaimFile(file) {
  const name = String(file?.name || '');
  const ext = name.includes('.') ? name.split('.').pop().toLowerCase() : '';
  if (!ALLOWED_EXTENSIONS.includes(ext)) return `${name || 'This file'}: only PDF, JPG, JPEG and PNG files are accepted.`;
  if (file.size > MAX_CLAIM_DOCUMENT_BYTES) return `${name}: files are limited to 5 MB.`;
  if (file.size === 0) return `${name}: the file is empty.`;
  return '';
}

export function formatBytes(bytes) {
  const n = Number(bytes) || 0;
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

export function needsAttention(documents = []) {
  return documents.some((d) => ATTENTION_STATUSES.includes(d.verification_status));
}

/**
 * Uploads items ({key, file, docType}) one after another with `upload(file, docType)`.
 * Calls onUpdate(results) after every state change; resolves with the final results.
 * A failed file never stops the rest.
 */
export async function uploadSequentially(items, upload, onUpdate = () => {}) {
  const results = items.map((it) => ({ key: it.key, name: it.file.name, status: 'waiting', message: '' }));
  const set = (i, patch) => {
    results[i] = { ...results[i], ...patch };
    onUpdate(results.slice());
  };
  onUpdate(results.slice());
  for (let i = 0; i < items.length; i += 1) {
    set(i, { status: 'uploading' });
    try {
      await upload(items[i].file, items[i].docType);
      set(i, { status: 'done' });
    } catch (err) {
      set(i, { status: 'failed', message: errorText(err) });
    }
  }
  return results;
}
