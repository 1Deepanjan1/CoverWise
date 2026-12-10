import { humanize } from '../utils/format.js';

const TONES = {
  ACTIVE: 'success',
  SUCCESS: 'success',
  APPROVED: 'success',
  ACTIVATED: 'success',
  PENDING_PAYMENT: 'warning',
  PENDING_ACTIVATION: 'warning',
  SUBMITTED: 'info',
  UNDER_REVIEW: 'warning',
  CANCELLED: 'neutral',
  EXPIRED: 'neutral',
  USED: 'neutral',
  NOT_APPLICABLE: 'neutral',
  INDEXED: 'success',
  QUEUED: 'info',
  PROCESSING: 'warning',
  FAILED: 'danger',
  REJECTED: 'danger',
  // claim supporting documents
  PENDING: 'info',
  CHECKS_PASSED: 'accent',
  MANUAL_REVIEW: 'warning',
  FLAGGED: 'danger',
  VERIFIED: 'success',
  // digital KYC
  NOT_SUBMITTED: 'neutral',
  // support requests (Ask CoverWise escalations)
  OPEN: 'warning',
  RESOLVED: 'success',
};

const LABELS = {
  NOT_SUBMITTED: 'Not started',
  UNDER_REVIEW: 'Under review',
  REJECTED: 'Rejected',
  PENDING: 'Checking…',
  CHECKS_PASSED: 'Checks passed',
  MANUAL_REVIEW: 'Manual review',
  FLAGGED: 'Flagged',
  VERIFIED: 'Verified',
};

function statusLabel(status) {
  return LABELS[String(status || '').toUpperCase()] || humanize(status);
}

export function statusTone(status) {
  return TONES[String(status || '').toUpperCase()] || 'neutral';
}

export default function StatusBadge({ status }) {
  if (!status) return null;
  return <span className={`badge badge-${statusTone(status)}`}>{statusLabel(status)}</span>;
}
