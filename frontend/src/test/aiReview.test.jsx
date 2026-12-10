import { act, render, renderHook, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { clearSession, saveSession } from '../api/session.js';
import AiReviewDetail from '../components/admin/AiReviewDetail.jsx';
import AiReviewQueue, { AiReviewFilters } from '../components/admin/AiReviewQueue.jsx';
import KycAiNotePanel from '../components/admin/KycAiNotePanel.jsx';
import { useKycNote } from '../hooks/useAgentCase.js';
import { useAiReview } from '../hooks/useAiReview.js';

const reply = (status, body) => ({
  ok: status < 300,
  status,
  text: () => Promise.resolve(body == null ? '' : JSON.stringify(body)),
  json: () => Promise.resolve(body),
});

const KYC = {
  status: 'ASSESSED',
  note: 'NEEDS_ATTENTION',
  band: 'MEDIUM',
  priority: 'NORMAL',
  identity_reasons: ['ID number on 1 other account(s)'],
  reasons: [
    {
      code: 'ID_IN_USE',
      reason: "This ID number is on another account's KYC submission.",
      evidence: [{ type: 'finding', ref: 31, detail: 'ID_IN_USE' }],
    },
  ],
  missing_information: ['date of birth not readable'],
  recommended_actions: ['Confirm each listed item on the document image before deciding.'],
  explanation: { explained_by: 'template', text: 'template text' },
};
const run = (status, kyc = KYC) => ({ id: 'run-9', kind: 'kyc_review', status, state: { kyc } });
const check = (overrides = {}) => ({ run: null, loading: false, error: null, starting: false, start: vi.fn(), close: vi.fn(), ...overrides });

const TASK = {
  id: 4,
  run_id: 'run-9',
  kind: 'kyc_review',
  subject_type: 'kyc_submission',
  subject_id: 31,
  status: 'OPEN',
  risk_band: 'MEDIUM',
  kyc_note: 'NEEDS_ATTENTION',
  priority: 'HIGH',
  agreed: null,
  observed_outcome: null,
  created_at: '2026-12-10T09:00:00Z',
};
const RUN_DETAIL = {
  id: 'run-9',
  status: 'WAITING_REVIEW',
  state: {
    kyc: KYC,
    draft: {
      priority: 'HIGH',
      points: [{ text: 'AI KYC note (advisory): NEEDS_ATTENTION, identity risk MEDIUM, 1 finding(s).', evidence: 'kyc_assessment:31' }],
      next_steps: ['Identity risk: check this customer’s open claims with a fraud screen.'],
    },
    findings: [{ id: 'f1', code: 'ID_IN_USE', severity: 'high', message: "This ID number is on another account's KYC submission." }],
    tool_results: [
      { call_id: 'c1', tool: 'kyc_submission_summary', ok: true },
      { call_id: 'c2', tool: 'kyc_assessment', ok: true },
    ],
    trace: [{ id: 't1', from: 'kyc_agent', to: 'identity_risk', reason: 'duplicate identity indicators: band MEDIUM' }],
  },
};

afterEach(() => {
  vi.unstubAllGlobals();
  clearSession();
});

describe('KycAiNotePanel', () => {
  it('shows the note, identity risk, cited findings, missing information and next steps as advisory', () => {
    render(<KycAiNotePanel check={check({ run: run('WAITING_REVIEW') })} decided={false} />);
    expect(screen.getByText('AI suggestion · advisory')).toBeInTheDocument();
    expect(screen.getByText('Needs attention')).toBeInTheDocument();
    expect(screen.getByText('MEDIUM identity risk')).toBeInTheDocument();
    expect(screen.getByText(/ID number on 1 other account/)).toBeInTheDocument();
    expect(within(screen.getByLabelText('Evidence')).getByText('finding 31 — ID_IN_USE')).toBeInTheDocument();
    expect(screen.getByText(/date of birth not readable/)).toBeInTheDocument();
    expect(screen.getByText(/never verifies or rejects KYC/)).toBeInTheDocument();
    expect(screen.queryByText('template text')).not.toBeInTheDocument(); // the template repeats the list
    expect(screen.queryByRole('button', { name: /verify|reject/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /matched/i })).not.toBeInTheDocument(); // decide first
  });

  it('shows an unreadable ID number as "Not checked" with the reason, never as LOW', () => {
    const notChecked = {
      band: 'NOT_CHECKED',
      identity_reasons: ['identity check incomplete: the ID number could not be read'],
      reasons: [{ code: 'MISSING_ID_NUMBER', reason: 'The ID number could not be read.', evidence: [] }],
    };
    render(<KycAiNotePanel check={check({ run: run('WAITING_REVIEW', { ...KYC, ...notChecked }) })} decided={false} />);
    expect(screen.getByText('Identity risk: Not checked')).toBeInTheDocument();
    expect(screen.queryByText(/LOW identity risk/)).not.toBeInTheDocument();
    expect(screen.getByText('Identity check incomplete.')).toBeInTheDocument();
    expect(screen.getByText(/was not compared with\s+other accounts/)).toBeInTheDocument();
  });

  it('records whether the note matched only after the admin decided', async () => {
    const c = check({ run: run('WAITING_REVIEW') });
    render(<KycAiNotePanel check={c} decided />);
    await userEvent.click(screen.getByRole('button', { name: 'Note did not match' }));
    expect(c.close).toHaveBeenCalledWith(false, 'Decision differed from the AI note');
  });

  it('asks for a manual check when the automatic checks are pending or unreadable', () => {
    const { rerender } = render(<KycAiNotePanel check={check({ run: run('WAITING_REVIEW', { status: 'CHECKS_PENDING' }) })} />);
    expect(screen.getByText(/still running/)).toBeInTheDocument();
    rerender(<KycAiNotePanel check={check({ run: run('WAITING_REVIEW', { status: 'MANUAL_CHECK' }) })} />);
    expect(screen.getByText(/Check the document by hand/)).toBeInTheDocument();
  });

  it('an agent-service outage is a quiet note, never an alert in the KYC dialog', () => {
    render(<KycAiNotePanel check={check({ error: new Error('Service unavailable') })} />);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByText(/AI suggestion is unavailable right now/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Prepare AI review' })).toBeInTheDocument();
  });
});

describe('AI review queue', () => {
  it('lists tasks with kind, subject, AI suggestion, priority and outcome', async () => {
    const onOpen = vi.fn();
    const resolved = { ...TASK, id: 5, status: 'RESOLVED', kind: 'fraud_screen', subject_type: 'claim', subject_id: 11, kyc_note: null, risk_band: 'HIGH', agreed: true, observed_outcome: 'REJECTED', priority: 'NORMAL' };
    render(<AiReviewQueue tasks={[TASK, resolved]} onOpen={onOpen} />);
    const rows = screen.getAllByRole('row');
    expect(within(rows[1]).getByText('KYC review')).toBeInTheDocument();
    expect(within(rows[1]).getByText('KYC submission #31')).toBeInTheDocument();
    expect(within(rows[1]).getByText('Needs attention')).toBeInTheDocument();
    expect(within(rows[1]).getByText('High')).toBeInTheDocument();
    expect(within(rows[1]).getByText('Awaiting your decision')).toBeInTheDocument();
    expect(within(rows[2]).getByText('Claim #11')).toBeInTheDocument();
    expect(within(rows[2]).getByText('HIGH risk')).toBeInTheDocument();
    expect(within(rows[2]).getByText('agreed with AI')).toBeInTheDocument();
    await userEvent.click(within(rows[1]).getByRole('button', { name: /Open KYC review/ }));
    expect(onOpen).toHaveBeenCalledWith(TASK);
  });

  it('labels a "Not checked" identity risk in the queue and can filter on it', async () => {
    const onFilter = vi.fn();
    render(<AiReviewQueue tasks={[{ ...TASK, risk_band: 'NOT_CHECKED' }]} onOpen={vi.fn()} />);
    expect(within(screen.getAllByRole('row')[1]).getByText('Identity risk: Not checked')).toBeInTheDocument();
    render(<AiReviewFilters filters={{ status: 'OPEN', kind: '', band: '' }} onFilter={onFilter} />);
    await userEvent.selectOptions(screen.getByLabelText('Risk'), 'NOT_CHECKED');
    expect(onFilter).toHaveBeenCalledWith('band', 'NOT_CHECKED');
  });

  it('filters by status, kind and risk band', async () => {
    const onFilter = vi.fn();
    render(<AiReviewFilters filters={{ status: 'OPEN', kind: '', band: '' }} onFilter={onFilter} />);
    await userEvent.selectOptions(screen.getByLabelText('Kind'), 'kyc_review');
    await userEvent.selectOptions(screen.getByLabelText('Risk'), 'HIGH');
    expect(onFilter.mock.calls).toEqual([['kind', 'kyc_review'], ['band', 'HIGH']]);
  });

  it('shows findings, evidence (tool names only), routing and records the outcome', async () => {
    const onClose = vi.fn().mockResolvedValue();
    render(<AiReviewDetail task={TASK} detail={{ data: RUN_DETAIL, loading: false, error: null }} onClose={onClose} onDismiss={vi.fn()} />);
    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByText(/AI KYC note \(advisory\): NEEDS_ATTENTION/)).toBeInTheDocument();
    expect(within(dialog).getByText('ID_IN_USE · high')).toBeInTheDocument();
    expect(within(dialog).getByText('kyc_assessment')).toBeInTheDocument();
    expect(within(dialog).getByText(/duplicate identity indicators/)).toBeInTheDocument();
    expect(within(dialog).getByText(/Decide on the KYC tab first/)).toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText('Note (optional)'), 'Same person, two accounts');
    await userEvent.click(within(dialog).getByRole('button', { name: 'AI suggestion matched' }));
    expect(onClose).toHaveBeenCalledWith(true, 'Same person, two accounts');
  });

  it('shows the recorded outcome for a resolved task', () => {
    const done = { ...RUN_DETAIL, status: 'COMPLETED', state: { ...RUN_DETAIL.state, hitl: { agreed: false, observed_outcome: 'VERIFIED', note: 'Name change' } } };
    render(<AiReviewDetail task={{ ...TASK, status: 'RESOLVED' }} detail={{ data: done, loading: false, error: null }} onClose={vi.fn()} onDismiss={vi.fn()} />);
    expect(screen.getByText(/differed from the AI suggestion/)).toBeInTheDocument();
    expect(screen.getByText('Note: Name change')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /AI suggestion matched/ })).not.toBeInTheDocument();
  });
});

describe('hooks', () => {
  it('useAiReview loads nothing until the tab opens, then queries with the filters', async () => {
    saveSession({ token: 'tok', user: { id: 1, role: 'admin' } });
    const fetchFn = vi.fn().mockResolvedValue(reply(200, [TASK]));
    vi.stubGlobal('fetch', fetchFn);
    const { result, rerender } = renderHook(({ on }) => useAiReview(on), { initialProps: { on: false } });
    await waitFor(() => expect(result.current.list.loading).toBe(false));
    expect(fetchFn).not.toHaveBeenCalled();
    rerender({ on: true });
    await waitFor(() => expect(result.current.list.data).toEqual([TASK]));
    expect(fetchFn.mock.calls[0][0]).toMatch(/\/agents\/review-tasks\?status=OPEN$/);
    act(() => result.current.setFilter('band', 'HIGH'));
    await waitFor(() => expect(fetchFn.mock.calls.at(-1)[0]).toMatch(/status=OPEN&band=HIGH$/));
  });

  it('useAiReview closes a task by resuming its run', async () => {
    saveSession({ token: 'tok', user: { id: 1, role: 'admin' } });
    const fetchFn = vi.fn((url) => Promise.resolve(reply(200, url.includes('/runs/') ? RUN_DETAIL : [TASK])));
    vi.stubGlobal('fetch', fetchFn);
    const { result } = renderHook(() => useAiReview(true));
    act(() => result.current.open(TASK));
    await waitFor(() => expect(result.current.detail.data?.id).toBe('run-9'));
    await act(() => result.current.close(false, 'Name change'));
    const resume = fetchFn.mock.calls.find(([url]) => url.endsWith('/agents/runs/run-9/resume'));
    expect(JSON.parse(resume[1].body)).toEqual({ agreed: false, note: 'Name change' });
  });

  it('useKycNote reads the latest kyc_review run for the submission', async () => {
    saveSession({ token: 'tok', user: { id: 1, role: 'admin' } });
    const fetchFn = vi.fn((url) => Promise.resolve(reply(200, url.includes('/agents/runs?') ? [{ id: 'run-9' }] : run('WAITING_REVIEW'))));
    vi.stubGlobal('fetch', fetchFn);
    const { result } = renderHook(() => useKycNote(31, { pollMs: 0 }));
    await waitFor(() => expect(result.current.run?.state.kyc.note).toBe('NEEDS_ATTENTION'));
    expect(fetchFn.mock.calls[0][0]).toContain('/agents/runs?kind=kyc_review&subject_id=31&limit=1');
  });
});

describe('customer views', () => {
  it('customer KYC screens never show AI KYC notes or the review queue', () => {
    const sources = {
      ...import.meta.glob('../components/kyc/*.jsx', { query: '?raw', import: 'default', eager: true }),
      ...import.meta.glob('../pages/{Profile,Dashboard}.jsx', { query: '?raw', import: 'default', eager: true }),
    };
    expect(Object.keys(sources).length).toBeGreaterThanOrEqual(4);
    for (const [file, text] of Object.entries(sources)) {
      expect(text, file).not.toMatch(/LOOKS_CONSISTENT|NEEDS_ATTENTION|LIKELY_INVALID|identity risk|kyc_review|review-tasks|agents\//i);
    }
  });
});
