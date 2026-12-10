// Labels and tones for the advisory agent screens (fraud check, AI KYC note, AI review).
export const BAND_TONES = { HIGH: 'danger', MEDIUM: 'warning', LOW: 'success', NOT_CHECKED: 'neutral' };
// NOT_CHECKED (KYC only): the ID number could not be read, so it was never compared with other accounts.
export const BAND_LABELS = { NOT_CHECKED: 'Not checked' };
export const NOTE_TONES = { LOOKS_CONSISTENT: 'success', NEEDS_ATTENTION: 'warning', LIKELY_INVALID: 'danger' };
export const NOTE_LABELS = {
  LOOKS_CONSISTENT: 'Looks consistent',
  NEEDS_ATTENTION: 'Needs attention',
  LIKELY_INVALID: 'Likely invalid',
};
// P3 claim assessment: an advisory suggestion only, never a decision.
export const SUGGESTION_TONES = { LIKELY_PAYABLE: 'success', NEEDS_INFORMATION: 'warning', LIKELY_NOT_PAYABLE: 'danger' };
export const SUGGESTION_LABELS = {
  LIKELY_PAYABLE: 'Likely payable',
  NEEDS_INFORMATION: 'Needs information',
  LIKELY_NOT_PAYABLE: 'Likely not payable',
};
export const GATE_LABELS = {
  FRAUD_REVIEW_REQUIRED: 'Fraud screen HIGH',
  FRAUD_SCREEN_UNAVAILABLE: 'Fraud screen unavailable',
  COVERAGE_EVIDENCE_MISSING: 'Cover wording not found',
  HARD_RULE_NOT_IN_WORDING: 'Rule not confirmed in the wording',
};
export const KIND_LABELS = { kyc_review: 'KYC review', claim_review: 'Claim review', fraud_screen: 'Fraud screen' };
export const OPEN_RUN = ['RUNNING', 'WAITING_REVIEW'];
export const REVIEW_KINDS = [['', 'All kinds'], ['kyc_review', 'KYC review'], ['claim_review', 'Claim review'], ['fraud_screen', 'Fraud screen']];
export const REVIEW_BANDS = [['', 'Any risk'], ['HIGH', 'High'], ['MEDIUM', 'Medium'], ['LOW', 'Low'], ['NOT_CHECKED', 'Not checked']];
export const REVIEW_STATUSES = [['OPEN', 'Pending review'], ['RESOLVED', 'Resolved']];

export function subjectLabel(task) {
  return task.subject_type === 'kyc_submission' ? `KYC submission #${task.subject_id}` : `Claim #${task.subject_id}`;
}
