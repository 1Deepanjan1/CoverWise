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
};

export function statusTone(status) {
  return TONES[String(status || '').toUpperCase()] || 'neutral';
}

export default function StatusBadge({ status }) {
  if (!status) return null;
  return <span className={`badge badge-${statusTone(status)}`}>{humanize(status)}</span>;
}
