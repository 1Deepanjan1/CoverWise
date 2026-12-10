// Labels and tones for the advisory agent screens (fraud check, AI KYC note, AI review).
export const BAND_TONES = { HIGH: 'danger', MEDIUM: 'warning', LOW: 'success' };
export const NOTE_TONES = { LOOKS_CONSISTENT: 'success', NEEDS_ATTENTION: 'warning', LIKELY_INVALID: 'danger' };
export const NOTE_LABELS = {
  LOOKS_CONSISTENT: 'Looks consistent',
  NEEDS_ATTENTION: 'Needs attention',
  LIKELY_INVALID: 'Likely invalid',
};
export const KIND_LABELS = { kyc_review: 'KYC review', claim_review: 'Claim review', fraud_screen: 'Fraud screen' };
export const OPEN_RUN = ['RUNNING', 'WAITING_REVIEW'];
export const REVIEW_KINDS = [['', 'All kinds'], ['kyc_review', 'KYC review'], ['claim_review', 'Claim review'], ['fraud_screen', 'Fraud screen']];
export const REVIEW_BANDS = [['', 'Any risk'], ['HIGH', 'High'], ['MEDIUM', 'Medium'], ['LOW', 'Low']];
export const REVIEW_STATUSES = [['OPEN', 'Pending review'], ['RESOLVED', 'Resolved']];

export function subjectLabel(task) {
  return task.subject_type === 'kyc_submission' ? `KYC submission #${task.subject_id}` : `Claim #${task.subject_id}`;
}
