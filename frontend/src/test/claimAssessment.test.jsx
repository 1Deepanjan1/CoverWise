import { act, render, renderHook, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { clearSession, saveSession } from '../api/session.js';
import AiReviewDetail from '../components/admin/AiReviewDetail.jsx';
import AiReviewQueue from '../components/admin/AiReviewQueue.jsx';
import ClaimAssessmentPanel from '../components/admin/ClaimAssessmentPanel.jsx';
import ClaimReview from '../components/admin/ClaimReview.jsx';
import { useClaimAssessment } from '../hooks/useAgentCase.js';

const reply = (status, body) => ({
  ok: status < 300,
  status,
  text: () => Promise.resolve(body == null ? '' : JSON.stringify(body)),
  json: () => Promise.resolve(body),
});

const CITE = {
  ref: 'policy_wording_search:3:claims#chunk-7',
  topic: 'claims',
  title: 'Aster Care Plus Policy Wording',
  section: '7. How to make a claim',
  pages: '3',
  quote: 'Submit the discharge summary and final bill within 30 days.',
};
const CLAIM = {
  status: 'ASSESSED',
  suggestion: 'NEEDS_INFORMATION',
  rules_suggestion: 'NEEDS_INFORMATION',
  fraud_band: 'LOW',
  priority: 'NORMAL',
  payable_range: {
    low: 38000,
    high: 38000,
    steps: [
      { step: 'Amount claimed', low: 45000, high: 45000 },
      { step: 'Capped at the billed documents total', low: 38000, high: 38000 },
    ],
  },
  missing_evidence: ['discharge summary'],
  inconsistencies: ['document #2: the name does not match the insured'],
  reasons: [
    {
      code: 'MISSING_REQUIRED_DOCUMENT',
      reason: 'No discharge summary was uploaded.',
      next_step: 'Ask the customer for the discharge summary.',
      evidence: [{ type: 'claim', ref: 'CLM-1', detail: 'no discharge summary' }],
      wording_topic: 'claims',
      citations: [CITE],
    },
    {
      code: 'POSSIBLE_EXCLUSION',
      reason: 'The description mentions a possibly excluded treatment.',
      next_step: 'Confirm the treatment.',
      evidence: [],
      wording_topic: 'exclusions',
      citations: [],
    },
  ],
  quality_gate: [],
  coverage: { cover_cited: true },
  recommended_actions: ['Obtain or confirm each listed item before deciding.'],
  explanation: { explained_by: 'template', text: 'template text' },
};
const run = (status, claim = CLAIM) => ({ id: 'run-5', kind: 'claim_review', status, state: { claim } });
const check = (overrides = {}) => ({ run: null, loading: false, error: null, starting: false, start: vi.fn(), close: vi.fn(), ...overrides });

afterEach(() => {
  vi.unstubAllGlobals();
  clearSession();
});

describe('ClaimAssessmentPanel', () => {
  it('shows the suggestion, payable range, cited wording, missing evidence and next steps as advisory', () => {
    render(<ClaimAssessmentPanel assessment={check({ run: run('WAITING_REVIEW') })} />);
    expect(screen.getByText('AI suggestion · advisory')).toBeInTheDocument();
    expect(screen.getByText('Needs information')).toBeInTheDocument();
    expect(screen.getByText('Fraud screen: LOW')).toBeInTheDocument();
    expect(screen.getByText(/If admissible, payable:/).parentElement).toHaveTextContent('₹38,000');
    expect(screen.getByText(/Capped at the billed documents total/)).toBeInTheDocument();
    expect(screen.getByText('Missing evidence:').parentElement).toHaveTextContent('Missing evidence: discharge summary.');
    expect(screen.getByText(/name does not match the insured/)).toBeInTheDocument();
    const wording = screen.getByLabelText('Policy wording');
    expect(within(wording).getByText(/7\. How to make a claim, p\. 3/)).toBeInTheDocument();
    expect(within(wording).getByText(/within 30 days/)).toBeInTheDocument();
    expect(screen.getByText(/No matching policy wording was found for this point/)).toBeInTheDocument();
    expect(screen.getByText(/never approves, rejects or pays a claim/)).toBeInTheDocument();
    // the panel offers no claim decision or payment of its own
    expect(screen.queryByRole('button', { name: /approve|reject|pay/i })).not.toBeInTheDocument();
  });

  it('explains when the quality checks lowered the rules suggestion', () => {
    const lowered = {
      ...CLAIM,
      suggestion: 'NEEDS_INFORMATION',
      rules_suggestion: 'LIKELY_PAYABLE',
      fraud_band: 'HIGH',
      priority: 'HIGH',
      quality_gate: [{ rule: 'FRAUD_REVIEW_REQUIRED', reason: 'The fraud screen is HIGH.' }],
    };
    render(<ClaimAssessmentPanel assessment={check({ run: run('WAITING_REVIEW', lowered) })} />);
    expect(screen.getByText(/The rules suggested/)).toHaveTextContent('LIKELY_PAYABLE');
    expect(screen.getByText(/Fraud screen HIGH: The fraud screen is HIGH\./)).toBeInTheDocument();
    expect(screen.getByText('Priority review')).toBeInTheDocument();
  });

  it('shows pending and unavailable states, and says when no cover wording was found', () => {
    const { rerender } = render(<ClaimAssessmentPanel assessment={check({ run: run('WAITING_REVIEW', { status: 'DOCUMENTS_PENDING' }) })} />);
    expect(screen.getByText(/Document checks are still running/)).toBeInTheDocument();
    rerender(<ClaimAssessmentPanel assessment={check({ run: run('WAITING_REVIEW', { status: 'UNAVAILABLE' }) })} />);
    expect(screen.getByText(/Review the claim, documents and policy manually/)).toBeInTheDocument();
    rerender(<ClaimAssessmentPanel assessment={check({ run: run('WAITING_REVIEW', { ...CLAIM, coverage: { cover_cited: false } }) })} />);
    expect(screen.getByText(/does not assume cover/)).toBeInTheDocument();
  });

  it('prepares an assessment, and records whether it matched the decision', async () => {
    const user = userEvent.setup();
    const start = vi.fn();
    const { rerender } = render(<ClaimAssessmentPanel assessment={check({ start })} />);
    await user.click(screen.getByRole('button', { name: 'Prepare AI assessment' }));
    expect(start).toHaveBeenCalled();
    const close = vi.fn();
    rerender(<ClaimAssessmentPanel assessment={check({ run: run('WAITING_REVIEW'), close })} />);
    await user.click(screen.getByRole('button', { name: 'AI suggestion differed' }));
    expect(close).toHaveBeenCalledWith(false, 'Assessment differed from the decision');
  });

  it('is shown in the claim review only when an assessment is passed in', () => {
    const claim = { id: 7, claim_number: 'CLM-1', status: 'SUBMITTED', amount_claimed: 1000, events: [] };
    const { rerender } = render(<ClaimReview claim={claim} onReview={vi.fn()} onClose={vi.fn()} />);
    expect(screen.queryByText('AI claim assessment')).not.toBeInTheDocument();
    rerender(<ClaimReview claim={claim} onReview={vi.fn()} onClose={vi.fn()} claimAssessment={check()} />);
    expect(screen.getByText('AI claim assessment')).toBeInTheDocument();
  });
});

describe('useClaimAssessment', () => {
  it('starts a claim_review case and polls until it waits for review', async () => {
    saveSession({ token: 'tok', user: { id: 1, role: 'admin' } });
    const fetchFn = vi
      .fn()
      .mockResolvedValueOnce(reply(200, []))
      .mockResolvedValueOnce(reply(202, { id: 'run-5', status: 'RUNNING' }))
      .mockResolvedValueOnce(reply(200, run('WAITING_REVIEW')));
    vi.stubGlobal('fetch', fetchFn);
    const { result } = renderHook(() => useClaimAssessment(7, { pollMs: 0 }));
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(fetchFn.mock.calls[0][0]).toContain('/agents/runs?kind=claim_review&subject_id=7&limit=1');
    await act(() => result.current.start());
    await waitFor(() => expect(result.current.run?.state.claim.suggestion).toBe('NEEDS_INFORMATION'));
    expect(JSON.parse(fetchFn.mock.calls[1][1].body)).toEqual({ kind: 'claim_review', subject_id: 7 });
  });
});

describe('AI review', () => {
  const TASK = {
    id: 8, run_id: 'run-5', kind: 'claim_review', subject_type: 'claim', subject_id: 7, status: 'OPEN',
    risk_band: 'LOW', kyc_note: null, claim_suggestion: 'LIKELY_PAYABLE', priority: 'NORMAL',
    agreed: null, observed_outcome: null, created_at: '2026-12-10T09:00:00Z',
  };

  it('lists the claim suggestion in the queue', () => {
    render(<AiReviewQueue tasks={[TASK]} onOpen={vi.fn()} />);
    expect(screen.getByText('Likely payable')).toBeInTheDocument();
    expect(screen.getByText('LOW risk')).toBeInTheDocument();
  });

  it('shows the claim assessment in the review detail', () => {
    const detail = { data: run('WAITING_REVIEW'), loading: false, error: null };
    render(<AiReviewDetail task={TASK} detail={detail} onClose={vi.fn()} onDismiss={vi.fn()} />);
    expect(screen.getByText('Claim assessment')).toBeInTheDocument();
    expect(screen.getByText(/7\. How to make a claim/)).toBeInTheDocument();
    expect(screen.getByText(/Decide on the Claims review tab first/)).toBeInTheDocument();
  });
});

describe('customer views', () => {
  it('customer-facing code never shows claim assessments', () => {
    const sources = {
      ...import.meta.glob('../pages/{Claims,ClaimDetail,Dashboard,Notifications,Profile}.jsx', { query: '?raw', import: 'default', eager: true }),
      ...import.meta.glob('../components/claims/*.jsx', { query: '?raw', import: 'default', eager: true }),
      ...import.meta.glob('../components/assistant/*.jsx', { query: '?raw', import: 'default', eager: true }),
    };
    expect(Object.keys(sources).length).toBeGreaterThan(4);
    for (const [file, text] of Object.entries(sources)) {
      expect(text, file).not.toMatch(/claim_review|likely payable|payable_range|claim assessment|ClaimAssessment|claim_suggestion/i);
    }
  });
});
