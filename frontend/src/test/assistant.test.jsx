import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { askAssistant, parseSSE } from '../api/client.js';
import { clearSession, saveSession } from '../api/session.js';
import AssistantLauncher from '../components/assistant/AssistantLauncher.jsx';
import KnowledgeBase from '../components/admin/KnowledgeBase.jsx';
import KnowledgeUploadForm from '../components/admin/KnowledgeUploadForm.jsx';
import { scopeFromLocation } from '../utils/assistantScope.js';
import { renderWithProviders } from './renderWithProviders.jsx';

const sse = (events) => events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join('');

function mockStream(text, status = 200) {
  const fn = vi.fn().mockResolvedValue({ ok: status < 300, status, body: null, text: () => Promise.resolve(text) });
  vi.stubGlobal('fetch', fn);
  return fn;
}

const DONE = {
  conversation_id: 'c-1',
  message_id: 7,
  answer: 'Pre-existing diseases are covered after 2 years [1].',
  citations: [{ n: 1, document_id: 3, title: 'Aster Care Plus Policy Wording', section: '4. Waiting periods', page_from: 1, page_to: 1 }],
  refused: false,
  reason: null,
  cached: false,
  pii_masked: false,
};

const SUPPORT_DONE = {
  conversation_id: 'a'.repeat(32),
  run_id: 'r1',
  pii_masked: false,
  reply: { text: DONE.answer, citations: DONE.citations, cards: [], intents: ['policy_question'], answered: true, message_id: 7 },
};

function mockJson(body, status = 200) {
  const fn = vi.fn().mockResolvedValue({ ok: status < 300, status, text: () => Promise.resolve(JSON.stringify(body)) });
  vi.stubGlobal('fetch', fn);
  return fn;
}

afterEach(() => {
  vi.unstubAllGlobals();
  clearSession();
});

describe('assistant API helpers', () => {
  it('parseSSE splits complete events and keeps the remainder', () => {
    const { events, rest } = parseSSE('event: token\ndata: {"text":"Hi"}\n\nevent: done\ndata: {"a"');
    expect(events).toEqual([{ event: 'token', data: { text: 'Hi' } }]);
    expect(rest).toBe('event: done\ndata: {"a"');
  });

  it('askAssistant streams tokens and resolves with the validated answer', async () => {
    saveSession({ token: 'tok', user: { id: 1, role: 'customer' } });
    const fetchFn = mockStream(sse([['meta', { conversation_id: 'c-1' }], ['token', { text: 'Pre-existing' }], ['done', DONE]]));
    const tokens = [];
    const done = await askAssistant({ message: 'waiting period?', plan_id: 1 }, { onToken: (t) => tokens.push(t) });
    expect(tokens).toEqual(['Pre-existing']);
    expect(done.citations[0].document_id).toBe(3);
    const [url, opts] = fetchFn.mock.calls[0];
    expect(url).toMatch(/\/assistant\/chat$/);
    expect(opts.headers.Authorization).toBe('Bearer tok');
    expect(JSON.parse(opts.body)).toMatchObject({ message: 'waiting period?', plan_id: 1, stream: true });
  });

  it('askAssistant surfaces stream errors and HTTP errors', async () => {
    mockStream(sse([['meta', {}], ['error', { code: 'MODEL_UNAVAILABLE', message: 'Try again later' }]]));
    await expect(askAssistant({ message: 'x' })).rejects.toMatchObject({ code: 'MODEL_UNAVAILABLE' });
    mockStream(JSON.stringify({ error: { code: 'NOT_FOUND', message: 'Conversation not found' } }), 404);
    await expect(askAssistant({ message: 'x' })).rejects.toMatchObject({ status: 404, message: 'Conversation not found' });
  });

  it('scopeFromLocation narrows to the plan or category on the current page', () => {
    expect(scopeFromLocation('/plans/4', '').scope).toEqual({ plan_id: 4 });
    expect(scopeFromLocation('/quote/9', '').scope).toEqual({ plan_id: 9 });
    expect(scopeFromLocation('/plans', '?category=travel').scope).toEqual({ category: 'travel' });
    expect(scopeFromLocation('/plans', '?category=<x>').scope).toEqual({});
    expect(scopeFromLocation('/dashboard', '').scope).toEqual({});
  });
});

describe('AssistantLauncher', () => {
  it('asks signed-out visitors to sign in', async () => {
    renderWithProviders(<AssistantLauncher />, { route: '/plans/1', path: '/plans/:id' });
    await userEvent.click(screen.getByRole('button', { name: /open ask coverwise/i }));
    expect(screen.getByRole('dialog', { name: 'Ask CoverWise' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/login?next=%2Fplans%2F1');
  });

  it('is hidden on the admin page', () => {
    renderWithProviders(<AssistantLauncher />, { route: '/admin', path: '/admin' });
    expect(screen.queryByRole('button', { name: /ask coverwise/i })).not.toBeInTheDocument();
  });

  it('sends a signed-in customer\'s question to the support agent with the plan scope and shows the cited answer', async () => {
    saveSession({ token: 'tok', user: { id: 1, role: 'customer', full_name: 'Asha' } });
    const fetchFn = mockJson(SUPPORT_DONE);
    renderWithProviders(<AssistantLauncher />, { route: '/plans/1', path: '/plans/:id' });
    await userEvent.click(screen.getByRole('button', { name: /open ask coverwise/i }));
    await userEvent.type(screen.getByLabelText('Your question'), 'What is the waiting period?');
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText(DONE.answer)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /\[1\] Aster Care Plus Policy Wording/ })).toBeInTheDocument();
    const [url, opts] = fetchFn.mock.calls[0];
    expect(url).toMatch(/\/agents\/support\/chat$/);
    expect(JSON.parse(opts.body)).toMatchObject({ message: 'What is the waiting period?', plan_id: 1, escalate: false });
    expect(screen.getByRole('button', { name: 'Helpful' })).toBeInTheDocument();
  });

  it('shows refusals and the privacy note', async () => {
    saveSession({ token: 'tok', user: { id: 1, role: 'customer' } });
    mockJson({ conversation_id: 'a'.repeat(32), pii_masked: true, reply: { text: 'I couldn’t find this.', cards: [], intents: ['policy_question'], answered: false } });
    renderWithProviders(<AssistantLauncher />, { route: '/dashboard', path: '/dashboard' });
    await userEvent.click(screen.getByRole('button', { name: /open ask coverwise/i }));
    await userEvent.type(screen.getByLabelText('Your question'), 'My PAN is ABCDE1234F, am I covered?');
    await userEvent.keyboard('{Enter}');
    expect(await screen.findByText('I couldn’t find this.')).toBeInTheDocument();
    expect(screen.getByText(/personal details you typed were removed/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Helpful' })).not.toBeInTheDocument();
  });

  it('admins keep the streamed policy assistant with sources (existing RAG path)', async () => {
    saveSession({ token: 'tok', user: { id: 9, role: 'admin' } });
    const fetchFn = mockStream(sse([['meta', { conversation_id: 'c-1' }], ['token', { text: 'Pre' }], ['done', DONE]]));
    renderWithProviders(<AssistantLauncher />, { route: '/plans/1', path: '/plans/:id' });
    await userEvent.click(screen.getByRole('button', { name: /open ask coverwise/i }));
    await userEvent.type(screen.getByLabelText('Your question'), 'What is the waiting period?');
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText(DONE.answer)).toBeInTheDocument();
    expect(fetchFn.mock.calls[0][0]).toMatch(/\/assistant\/chat$/);
    expect(JSON.parse(fetchFn.mock.calls[0][1].body).plan_id).toBe(1);
    expect(screen.queryByRole('button', { name: 'Talk to a person' })).not.toBeInTheDocument();
  });
});

describe('Knowledge base admin', () => {
  it('validates the upload form before sending', async () => {
    const onUpload = vi.fn().mockResolvedValue({});
    render(<KnowledgeUploadForm plans={[]} onUpload={onUpload} />);
    await userEvent.click(screen.getByRole('button', { name: /upload and index/i }));
    expect(screen.getByText('Choose a PDF file.')).toBeInTheDocument();
    expect(screen.getByText(/at least 3 characters/)).toBeInTheDocument();
    expect(onUpload).not.toHaveBeenCalled();
  });

  it('uploads a PDF with its metadata', async () => {
    const onUpload = vi.fn().mockResolvedValue({});
    render(<KnowledgeUploadForm plans={[{ id: 1, name: 'Aster Care Plus', category: { slug: 'health' } }]} onUpload={onUpload} />);
    const file = new File(['%PDF-1.4'], 'wording.pdf', { type: 'application/pdf' });
    await userEvent.upload(screen.getByLabelText('PDF file'), file);
    await userEvent.type(screen.getByLabelText('Title'), 'Aster Care Plus Wording');
    await userEvent.selectOptions(screen.getByLabelText('Visible to'), 'admin');
    await userEvent.selectOptions(screen.getByLabelText('Plan (optional)'), '1');
    await userEvent.click(screen.getByRole('button', { name: /upload and index/i }));
    await waitFor(() => expect(onUpload).toHaveBeenCalledTimes(1));
    const data = onUpload.mock.calls[0][0];
    expect(data.get('title')).toBe('Aster Care Plus Wording');
    expect(data.get('visibility')).toBe('admin');
    expect(data.get('plan_id')).toBe('1');
    expect(data.get('file').name).toBe('wording.pdf');
    expect(await screen.findByText(/uploaded\. Indexing runs in the background/)).toBeInTheDocument();
  });

  it('lists documents with status and visibility', () => {
    const doc = (id, status, visibility, extra = {}) => ({
      id, title: `Doc ${id}`, doc_type: 'policy_wording', category: 'health', provider: 'Aster', visibility, is_active: true,
      current_version: 1, versions: [{ version: 1, status, chunk_count: 5, flagged_chunks: 0, error: null, ...extra }],
    });
    render(
      <KnowledgeBase
        documents={[doc(1, 'INDEXED', 'customer'), doc(2, 'FAILED', 'admin', { error: 'No extractable text', chunk_count: 0 })]}
        plans={[]} onUpload={vi.fn()} onReindex={vi.fn()} onDeactivate={vi.fn()} onOpen={vi.fn()}
      />,
    );
    const table = within(screen.getByRole('table'));
    expect(table.getByText('Indexed')).toBeInTheDocument();
    expect(table.getByText('Admins only')).toBeInTheDocument();
    expect(table.getByText('No extractable text')).toBeInTheDocument();
    expect(screen.getByText(/2 active · 5 searchable chunks/)).toBeInTheDocument();
  });
});
