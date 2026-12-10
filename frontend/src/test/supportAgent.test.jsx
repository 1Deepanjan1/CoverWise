import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { clearSession, saveSession } from '../api/session.js';
import AssistantLauncher from '../components/assistant/AssistantLauncher.jsx';
import SupportEscalations from '../components/admin/SupportEscalations.jsx';
import { renderWithProviders } from './renderWithProviders.jsx';

const CONV = 'b'.repeat(32);
const ok = (body) => ({ ok: true, status: 200, text: () => Promise.resolve(JSON.stringify(body)) });

function mockReplies(...bodies) {
  const fn = vi.fn();
  bodies.forEach((b) => fn.mockResolvedValueOnce(ok(b)));
  vi.stubGlobal('fetch', fn);
  return fn;
}

async function openAndAsk(text) {
  await userEvent.click(screen.getByRole('button', { name: /open ask coverwise/i }));
  if (text) {
    await userEvent.type(screen.getByLabelText('Your question'), text);
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
  }
}

const MULTI = {
  conversation_id: CONV,
  pii_masked: false,
  reply: {
    text: 'Your claim CLM-2612-AAAAAA is submitted. The initial waiting period is 30 days [1].',
    intents: ['claim_status', 'policy_question'],
    answered: true,
    message_id: 7,
    cards: [{ type: 'claim', id: 11, label: 'CLM-2612-AAAAAA', status: 'SUBMITTED', detail: 'hospitalization · ₹45,000', href: '/claims/11' }],
    next_steps: ['Upload any missing bills or reports on the claim’s page so the review is not delayed.'],
    citations: [{ n: 1, document_id: 2, title: 'Aster Care Plus Policy Wording', section: '4. Waiting periods', page_from: 1, page_to: 1 }],
  },
};

afterEach(() => {
  vi.unstubAllGlobals();
  clearSession();
});

describe('Ask CoverWise support agent', () => {
  it('shows status cards, next steps and cited sources for a multi-intent question', async () => {
    saveSession({ token: 'tok', user: { id: 5, role: 'customer' } });
    mockReplies(MULTI);
    renderWithProviders(<AssistantLauncher />, { route: '/dashboard', path: '/dashboard' });
    await openAndAsk('Where is my claim and what is the waiting period?');
    expect(await screen.findByText(MULTI.reply.text)).toBeInTheDocument();
    const cards = within(screen.getByRole('list', { name: 'Your records' }));
    expect(cards.getByRole('link', { name: /CLM-2612-AAAAAA/ })).toHaveAttribute('href', '/claims/11');
    expect(cards.getByText('Submitted')).toBeInTheDocument();
    expect(screen.getByText(/Upload any missing bills/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /\[1\] Aster Care Plus Policy Wording/ })).toBeInTheDocument();
    const panel = screen.getByRole('dialog', { name: 'Ask CoverWise' });
    for (const word of ['fraud', 'risk band', 'assessment', 'payable']) expect(panel.textContent.toLowerCase()).not.toContain(word);
  });

  it('answers a clarifying question with one click, in the same conversation', async () => {
    saveSession({ token: 'tok', user: { id: 5, role: 'customer' } });
    const fetchFn = mockReplies(
      { conversation_id: CONV, reply: { text: 'You have more than one claim. Which one do you mean?', cards: [], intents: ['claim_status'], answered: false,
        clarification: { question: 'You have more than one claim. Which one do you mean?', options: ['CLM-2612-AAAAAA', 'CLM-2612-CCCCCC'] } } },
      { conversation_id: CONV, reply: { text: 'Your claim CLM-2612-CCCCCC is approved.', cards: [], intents: ['claim_status'], answered: true } },
    );
    renderWithProviders(<AssistantLauncher />, { route: '/dashboard', path: '/dashboard' });
    await openAndAsk('Where is my claim?');
    const options = await screen.findByRole('group', { name: /which one do you mean/i });
    await userEvent.click(within(options).getByRole('button', { name: 'CLM-2612-CCCCCC' }));
    expect(await screen.findByText('Your claim CLM-2612-CCCCCC is approved.')).toBeInTheDocument();
    expect(JSON.parse(fetchFn.mock.calls[1][1].body)).toMatchObject({ message: 'CLM-2612-CCCCCC', conversation_id: CONV });
    // a clarifying question is not shown as a refusal
    expect(screen.getAllByText(/which one do you mean/i)[0].closest('li')).not.toHaveClass('is-refused');
  });

  it('"Talk to a person" escalates and shows the reference', async () => {
    saveSession({ token: 'tok', user: { id: 5, role: 'customer' } });
    const fetchFn = mockReplies({
      conversation_id: CONV,
      reply: { text: 'I’ve passed this to our support team (reference ESC-00001).', intents: ['human'], answered: true,
        escalation: { id: 1, reference: 'ESC-00001', status: 'OPEN' },
        cards: [{ type: 'escalation', label: 'ESC-00001', status: 'OPEN', detail: 'Our team will contact you', href: null }] },
    });
    renderWithProviders(<AssistantLauncher />, { route: '/dashboard', path: '/dashboard' });
    await openAndAsk();
    await userEvent.click(screen.getByRole('button', { name: 'Talk to a person' }));
    expect(await screen.findByText(/reference ESC-00001/)).toBeInTheDocument();
    expect(JSON.parse(fetchFn.mock.calls[0][1].body)).toMatchObject({ escalate: true });
    expect(within(screen.getByRole('list', { name: 'Your records' })).getByText('Support request')).toBeInTheDocument();
  });

  it('signed-out visitors still only see the sign-in prompt (no account data, no support agent)', async () => {
    const fetchFn = vi.fn();
    vi.stubGlobal('fetch', fetchFn);
    renderWithProviders(<AssistantLauncher />, { route: '/plans', path: '/plans' });
    await openAndAsk();
    expect(screen.getByRole('link', { name: 'Sign in' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Talk to a person' })).not.toBeInTheDocument();
    expect(fetchFn).not.toHaveBeenCalled();
  });

  it('shows an error bubble when the support agent is unavailable', async () => {
    saveSession({ token: 'tok', user: { id: 5, role: 'customer' } });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 502, text: () => Promise.resolve(JSON.stringify({ error: { code: 'UPSTREAM', message: 'The support agent is unavailable right now' } })) }));
    renderWithProviders(<AssistantLauncher />, { route: '/dashboard', path: '/dashboard' });
    await openAndAsk('my claims');
    expect(await screen.findByText('The support agent is unavailable right now')).toBeInTheDocument();
  });
});

describe('Admin support escalations', () => {
  const ESC = {
    id: 3, reference: 'ESC-00003', status: 'OPEN', user_id: 5, reason: 'UNRESOLVED', topics: ['claim_status'],
    summary: '- where is my claim\n- call me on [PHONE]', created_at: '2026-12-10T10:00:00Z', resolution_note: null,
  };

  it('lists requests with the masked summary and resolves one with a note', async () => {
    const onResolve = vi.fn();
    render(<MemoryRouter><SupportEscalations escalations={[ESC]} onResolve={onResolve} busyId={null} /></MemoryRouter>);
    const row = within(screen.getByRole('table'));
    expect(row.getByText('ESC-00003')).toBeInTheDocument();
    expect(row.getByText('Not answered twice')).toBeInTheDocument();
    expect(row.getByText(/\[PHONE\]/)).toBeInTheDocument();
    expect(row.getByText('Claim status')).toBeInTheDocument();
    await userEvent.type(row.getByLabelText(/Resolution note for ESC-00003/), 'Called the customer');
    await userEvent.click(row.getByRole('button', { name: 'Mark resolved' }));
    await waitFor(() => expect(onResolve).toHaveBeenCalledWith(3, 'Called the customer'));
  });

  it('shows resolved requests with their note and no resolve form', () => {
    render(<SupportEscalations escalations={[{ ...ESC, status: 'RESOLVED', resolution_note: 'Done' }]} onResolve={vi.fn()} busyId={null} />);
    expect(screen.getByText('Resolved')).toBeInTheDocument();
    expect(screen.getByText('Done')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Mark resolved' })).not.toBeInTheDocument();
  });
});
