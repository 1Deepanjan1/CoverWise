// Digital KYC: shared constants and labels (mirrors the customer service).
export { validateClaimFile as validateKycFile, CLAIM_DOCUMENT_ACCEPT as KYC_DOCUMENT_ACCEPT } from './claimDocuments.js';

export const KYC_POLL_MS = 3000;

export const KYC_DOC_TYPES = [
  ['PAN', 'PAN card'],
  ['AADHAAR', 'Aadhaar card'],
  ['PASSPORT', 'Passport'],
  ['DRIVING_LICENCE', 'Driving licence'],
];
const TYPE_LABELS = Object.fromEntries(KYC_DOC_TYPES);

export function kycDocTypeLabel(type) {
  return TYPE_LABELS[type] || type || '—';
}

/** Admin queue filters: [value, label]. OPEN = not yet decided. */
export const KYC_FILTERS = [
  ['OPEN', 'Open (awaiting decision)'],
  ['PENDING', 'Checks running'],
  ['CHECKS_PASSED', 'Checks passed'],
  ['MANUAL_REVIEW', 'Manual review'],
  ['FLAGGED', 'Flagged'],
  ['VERIFIED', 'Verified'],
  ['REJECTED', 'Rejected'],
  ['', 'All submissions'],
];

/** Plain-language summary of the customer's overall KYC status. */
export const KYC_STATUS_TEXT = {
  NOT_SUBMITTED: 'You have not verified your identity yet.',
  PENDING: 'We are running automatic checks on your document. This usually takes a few seconds.',
  UNDER_REVIEW: 'Your document is waiting for a review by our team.',
  VERIFIED: 'Your identity has been verified by our team.',
  REJECTED: 'Your last document was not accepted. You can submit a new one.',
};

export const isKycChecking = (data) =>
  data?.status === 'PENDING' || (data?.submissions || []).some((s) => s.verification_status === 'PENDING');
