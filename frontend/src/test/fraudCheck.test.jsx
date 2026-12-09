import { act, render, renderHook, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { listReviewTasks } from '../api/client.js';
import { clearSession, saveSession } from '../api/session.js';
import ClaimReview from '../components/admin/ClaimReview.jsx';
import FraudCheckPanel from '../components/admin/FraudCheckPanel.jsx';
import { useFraudCheck } from '../hooks/useFraudCheck.js';

const reply = (status, body) => ({
  ok: status < 300,
  status,
  text: () => Promise.resolve(body == null ? '' : JSON.stringify(body)),
  json: () => Promise.resolve(body),
});

const HIGH = {
  status: 'SCORED',
  band: 'HIGH',
  score: 85,
  max_score: 100,
  escalated: true,
  explanation: { text: 'Fraud risk is HIGH (score 85 of 100), from 2 signals.', explained_by: 'template' },
  signals: [
    {
      code: 'DUPLICATE_INVOICE_OTHER_CUSTOMER',
      title: "Same invoice number in another customer's claim",
      points: 65,
      reason: "Invoice INV-77 on document #1 is also in another customer's claim (CLM-2611-ZZZZZZ).",
      evidence: [{ type: 'claim', ref: 'CLM-2611-ZZZZZZ', detail: 'same invoice number' }],
    },
    { code: 'CLAIM_EXCEEDS_BILLED', title: 'Claimed amount is higher than the bills', points: 20, reason: 'Bills total less.', evidence: [] },
  ],
  recommended_actions: ['Verify every flagged item before deciding.', 'Priority review: a second reviewer should check the flagged evidence before any decision.'],
};
const run = (status, fraud = HIGH) => ({ id: 'run-1', kind: 'fraud_screen', status, state: { fraud } });
const check = (overrides = {}) => ({ run: null, loading: false, error: null, starting: false, start: vi.fn(), close: vi.fn(), ...overrides });

afterEach(() => {
  vi.unstubAllGlobals();
  clearSession();
});

describe('FraudCheckPanel', () => {
  it('shows the band, score, signals with evidence and next steps, labelled as advisory', () => {
    render(<FraudCheckPanel check={check({ run: run('WAITING_REVIEW') })} />);
    expect(screen.getByText('AI suggestion · advisory')).toBeInTheDocument();
    expect(screen.getByText('HIGH risk')).toBeInTheDocument();
    expect(screen.getByText('Score 85 of 100')).toBeInTheDocument();
    expect(screen.getByText('Priority review')).toBeInTheDocument();
    expect(screen.getByText(/INV-77 on document #1/)).toBeInTheDocument();
    expect(screen.getByText('+65')).toBeInTheDocument();
    expect(within(screen.getAllByLabelText('Evidence')[0]).getByText(/claim CLM-2611-ZZZZZZ — same invoice number/)).toBeInTheDocument();
    expect(screen.getByText(/second reviewer/)).toBeInTheDocument();
    expect(screen.getByText(/never approves, rejects or delays a claim/)).toBeInTheDocument();
    // the panel offers no claim decision of its own
    expect(screen.queryByRole('button', { name: /approve|reject/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /run/i })).not.toBeInTheDocument(); // still open
  });

  it('falls back to a manual-review message when the score is unavailable', () => {
    render(<FraudCheckPanel check={check({ run: run('WAITING_REVIEW', { status: 'UNAVAILABLE', signals: [] }) })} />);
    expect(screen.getByText(/score is unavailable/)).toBeInTheDocument();
  });

  it('starts a check, and closes the advisory review with the reviewer’s view', async () => {
    const c = check();
    const { rerender } = render(<FraudCheckPanel check={c} />);
    await userEvent.click(screen.getByRole('button', { name: 'Run fraud check' }));
    expect(c.start).toHaveBeenCalled();
    rerender(<FraudCheckPanel check={{ ...c, run: run('WAITING_REVIEW') }} />);
    await userEvent.click(screen.getByRole('button', { name: 'Not a concern' }));
    expect(c.close).toHaveBeenCalledWith(false, 'Signals not a concern');
  });

  it('is shown in the claim review only when a check is passed in', () => {
    const claim = { id: 7, claim_number: 'CLM-1', status: 'SUBMITTED', amount_claimed: 1000, events: [] };
    const { rerender } = render(<ClaimReview claim={claim} onReview={vi.fn()} onClose={vi.fn()} />);
    expect(screen.queryByText('Fraud risk check')).not.toBeInTheDocument();
    rerender(<ClaimReview claim={claim} onReview={vi.fn()} onClose={vi.fn()} fraudCheck={check()} />);
    expect(screen.getByText('Fraud risk check')).toBeInTheDocument();
  });
});

describe('useFraudCheck', () => {
  it('loads the latest run for the claim', async () => {
    saveSession({ token: 'tok', user: { id: 1, role: 'admin' } });
    const fetchFn = vi.fn((url) =>
      Promise.resolve(url.includes('/agents/runs?') ? reply(200, [{ id: 'run-1' }]) : reply(200, run('WAITING_REVIEW'))),
    );
    vi.stubGlobal('fetch', fetchFn);
    const { result } = renderHook(() => useFraudCheck(7, { pollMs: 0 }));
    await waitFor(() => expect(result.current.run?.status).toBe('WAITING_REVIEW'));
    expect(fetchFn.mock.calls[0][0]).toContain('/agents/runs?kind=fraud_screen&subject_id=7&limit=1');
  });

  it('starts a fraud_screen case and polls until it waits for review', async () => {
    saveSession({ token: 'tok', user: { id: 1, role: 'admin' } });
    const fetchFn = vi
      .fn()
      .mockResolvedValueOnce(reply(200, [])) // no earlier run
      .mockResolvedValueOnce(reply(202, { id: 'run-1', status: 'RUNNING' }))
      .mockResolvedValueOnce(reply(200, run('RUNNING', null)))
      .mockResolvedValueOnce(reply(200, run('WAITING_REVIEW')));
    vi.stubGlobal('fetch', fetchFn);
    const { result } = renderHook(() => useFraudCheck(7, { pollMs: 0 }));
    await waitFor(() => expect(result.current.loading).toBe(false));
    await act(() => result.current.start());
    await waitFor(() => expect(result.current.run?.state.fraud.band).toBe('HIGH'));
    const [url, opts] = fetchFn.mock.calls[1];
    expect(url).toMatch(/\/agents\/cases$/);
    expect(JSON.parse(opts.body)).toEqual({ kind: 'fraud_screen', subject_id: 7 });
    expect(result.current.starting).toBe(false);
  });

  it('does nothing when AI features are off', () => {
    const fetchFn = vi.fn();
    vi.stubGlobal('fetch', fetchFn);
    renderHook(() => useFraudCheck(7, { enabled: false }));
    expect(fetchFn).not.toHaveBeenCalled();
  });
});

describe('high-risk filter and customer views', () => {
  it('asks the review queue for open HIGH-band tasks', async () => {
    saveSession({ token: 'tok', user: { id: 1, role: 'admin' } });
    const fetchFn = vi.fn().mockResolvedValue(reply(200, []));
    vi.stubGlobal('fetch', fetchFn);
    await listReviewTasks({ status: 'OPEN', band: 'HIGH' });
    expect(fetchFn.mock.calls[0][0]).toMatch(/\/agents\/review-tasks\?status=OPEN&band=HIGH$/);
  });

  it('customer-facing code never mentions fraud or the agent review endpoints', () => {
    const sources = {
      ...import.meta.glob('../pages/{Claims,ClaimDetail,Dashboard,Notifications,Profile}.jsx', { query: '?raw', import: 'default', eager: true }),
      ...import.meta.glob('../components/claims/*.jsx', { query: '?raw', import: 'default', eager: true }),
      ...import.meta.glob('../components/assistant/*.jsx', { query: '?raw', import: 'default', eager: true }),
    };
    expect(Object.keys(sources).length).toBeGreaterThan(4);
    for (const [file, text] of Object.entries(sources)) {
      expect(text, file).not.toMatch(/fraud|risk band|review-tasks|agents\/runs|agents\/cases/i);
    }
  });
});
