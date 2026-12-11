import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { clearSession, loadChat, saveSession } from '../api/session.js';
import AssistantLauncher from '../components/assistant/AssistantLauncher.jsx';
import { renderWithProviders } from './renderWithProviders.jsx';

const CONV = 'c'.repeat(32);
const ok = (body) => ({ ok: true, status: 200, text: () => Promise.resolve(JSON.stringify(body)) });
const notFound = { ok: false, status: 404, text: () => Promise.resolve(JSON.stringify({ error: { code: 'NOT_FOUND', message: 'Conversation not found' } })) };
const reply = (text, conversation_id = CONV) => ({ conversation_id, reply: { text, cards: [], intents: ['claim_status'], answered: true } });

function mockFetch(...responses) {
  const fn = vi.fn();
  responses.forEach((r) => fn.mockResolvedValueOnce(r));
  vi.stubGlobal('fetch', fn);
  return fn;
}

const bodyOf = (fetchFn, i) => JSON.parse(fetchFn.mock.calls[i][1].body);

function renderChat() {
  return renderWithProviders(<AssistantLauncher />, { route: '/dashboard', path: '/dashboard' });
}

async function open() {
  await userEvent.click(screen.getByRole('button', { name: /open ask coverwise/i }));
}

async function ask(text) {
  await userEvent.type(screen.getByLabelText('Your question'), text);
  await userEvent.click(screen.getByRole('button', { name: 'Send' }));
}

afterEach(() => {
  vi.unstubAllGlobals();
  clearSession();
});

describe('Ask CoverWise memory (P7)', () => {
  it('restores the open chat after a reload and continues the same conversation', async () => {
    saveSession({ token: 'tok', user: { id: 5, role: 'customer' } });
    let fetchFn = mockFetch(ok(reply('Your claim CLM-2612-AAAAAA is submitted.')));
    const first = renderChat();
    await open();
    await ask('Where is my claim?');
    expect(await screen.findByText('Your claim CLM-2612-AAAAAA is submitted.')).toBeInTheDocument();
    first.unmount(); // the page reloads

    fetchFn = mockFetch(ok(reply('Your claim CLM-2612-AAAAAA is under review. Timeline: submitted 2026-12-01.')));
    renderChat();
    await open();
    expect(screen.getByText('Where is my claim?')).toBeInTheDocument();
    expect(screen.getByText('Your claim CLM-2612-AAAAAA is submitted.')).toBeInTheDocument();
    await ask('and when was it submitted?');
    expect(await screen.findByText(/under review/)).toBeInTheDocument();
    expect(bodyOf(fetchFn, 0).conversation_id).toBe(CONV);
  });

  it('New chat starts over on screen and sends no conversation id', async () => {
    saveSession({ token: 'tok', user: { id: 5, role: 'customer' } });
    const fetchFn = mockFetch(ok(reply('First answer.')), ok(reply('Second answer.', 'd'.repeat(32))));
    renderChat();
    await open();
    expect(screen.getByRole('button', { name: 'New chat' })).toBeDisabled();
    await ask('Where is my claim?');
    await screen.findByText('First answer.');
    await userEvent.click(screen.getByRole('button', { name: 'New chat' }));
    expect(screen.queryByText('First answer.')).not.toBeInTheDocument();
    expect(loadChat('support.5')).toBeNull();
    await ask('What is my KYC status?');
    await screen.findByText('Second answer.');
    expect(bodyOf(fetchFn, 1).conversation_id).toBeUndefined();
  });

  it('Clear chat history asks first, deletes on the server and says what is kept', async () => {
    saveSession({ token: 'tok', user: { id: 5, role: 'customer' } });
    const fetchFn = mockFetch(
      ok(reply('First answer.')),
      ok({ conversations: 2, checkpoints: 3, assistant_threads: 1, kept_open_requests: ['ESC-00012'] }),
    );
    renderChat();
    await open();
    await ask('Where is my claim?');
    await screen.findByText('First answer.');
    await userEvent.click(screen.getByRole('button', { name: 'Clear chat history' }));
    expect(screen.getByRole('group', { name: 'Clear chat history?' })).toBeInTheDocument();
    expect(fetchFn).toHaveBeenCalledTimes(1); // nothing deleted until confirmed
    await userEvent.click(screen.getByRole('button', { name: 'Yes, clear history' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Your chat history has been cleared. Your open support request ESC-00012 stays with our team.');
    const [url, init] = fetchFn.mock.calls[1];
    expect(url).toMatch(/\/agents\/support\/history$/);
    expect(init.method).toBe('DELETE');
    expect(screen.queryByText('First answer.')).not.toBeInTheDocument();
    expect(loadChat('support.5')).toBeNull();
  });

  it('cancelling keeps the history, and a failed clear keeps the chat with an error', async () => {
    saveSession({ token: 'tok', user: { id: 5, role: 'customer' } });
    mockFetch(ok(reply('First answer.')), { ok: false, status: 503, text: () => Promise.resolve(JSON.stringify({ error: { code: 'UNAVAILABLE', message: 'Your chat history couldn’t be cleared right now. Please try again.' } })) });
    renderChat();
    await open();
    await ask('Where is my claim?');
    await screen.findByText('First answer.');
    await userEvent.click(screen.getByRole('button', { name: 'Clear chat history' }));
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('group', { name: 'Clear chat history?' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Clear chat history' }));
    await userEvent.click(screen.getByRole('button', { name: 'Yes, clear history' }));
    expect(await screen.findByRole('status')).toHaveTextContent(/couldn.t be cleared/);
    expect(screen.getByText('First answer.')).toBeInTheDocument();
  });

  it('continues in a new conversation when the saved one has expired', async () => {
    saveSession({ token: 'tok', user: { id: 5, role: 'customer' } });
    sessionStorage.setItem('coverwise.chat.support.5', JSON.stringify({ conversationId: 'e'.repeat(32), messages: [] }));
    const fetchFn = mockFetch(notFound, ok(reply('Your claim CLM-2612-AAAAAA is submitted.', 'f'.repeat(32))));
    renderChat();
    await open();
    await ask('Where is my claim?');
    expect(await screen.findByText('Your claim CLM-2612-AAAAAA is submitted.')).toBeInTheDocument();
    expect(bodyOf(fetchFn, 0).conversation_id).toBe('e'.repeat(32));
    expect(bodyOf(fetchFn, 1).conversation_id).toBeUndefined();
    await waitFor(() => expect(loadChat('support.5').conversationId).toBe('f'.repeat(32)));
  });

  it('keeps chats per customer and forgets them on sign-out', async () => {
    saveSession({ token: 'tok', user: { id: 5, role: 'customer' } });
    mockFetch(ok(reply('Alice answer.')));
    const first = renderChat();
    await open();
    await ask('Where is my claim?');
    await screen.findByText('Alice answer.');
    first.unmount();

    saveSession({ token: 'tok6', user: { id: 6, role: 'customer' } });
    renderChat();
    await open();
    expect(screen.queryByText('Alice answer.')).not.toBeInTheDocument();
    expect(loadChat('support.5')).not.toBeNull();
    clearSession(); // sign-out or a 401
    expect(loadChat('support.5')).toBeNull();
  });
});
