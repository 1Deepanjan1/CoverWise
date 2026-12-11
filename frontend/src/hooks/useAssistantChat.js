import { useCallback, useEffect, useRef, useState } from 'react';
import { askAssistant, clearSupportHistory, fetchDocumentFile, sendAssistantFeedback, supportChat } from '../api/client.js';
import { loadChat, saveChat } from '../api/session.js';

let localId = 0;
const nextId = () => `m${Date.now().toString(36)}-${++localId}`; // unique also next to restored messages
export const TALK_TO_PERSON = 'I would like to talk to a person.';
const KEEP_MESSAGES = 40;

/** A support-agent reply as a chat bubble: text, cited sources, status cards, next steps, a clarifying question. */
function supportPatch(done) {
  const reply = done.reply || {};
  return {
    text: reply.text,
    citations: reply.citations || [],
    cards: reply.cards || [],
    nextSteps: reply.next_steps || [],
    clarification: reply.clarification || null,
    escalation: reply.escalation || null,
    refused: !reply.answered && !reply.clarification,
    piiMasked: done.pii_masked,
    messageId: reply.message_id,
    pending: false,
  };
}

function restored(key) {
  const saved = loadChat(key);
  return {
    conversationId: saved?.conversationId || null,
    messages: Array.isArray(saved?.messages) ? saved.messages.filter((m) => m && !m.pending) : [],
  };
}

/**
 * Chat state for Ask CoverWise.
 * - `support` (signed-in customers): the Customer Support Agent answers about the customer's own claims, policies,
 *   payments and KYC, answers policy questions from the documents with sources, asks clarifying questions and can
 *   pass the conversation to a person. It never changes anything. It remembers the conversation (follow-ups) and,
 *   in a new chat, the numbers from the last one; "Clear chat history" deletes that memory on the server.
 * - otherwise: the policy assistant, streamed; tokens are replaced by the validated answer when `done` arrives.
 * The open chat is kept in sessionStorage per user, so a reload restores it; New chat, sign-out or closing the tab
 * clears it.
 */
export function useAssistantChat({ support = false, userId = null } = {}) {
  const storageKey = userId ? `${support ? 'support' : 'assistant'}.${userId}` : null;
  const [messages, setMessages] = useState(() => restored(storageKey).messages);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(null);
  const conversationId = useRef(restored(storageKey).conversationId);
  const loadedKey = useRef(storageKey);

  useEffect(() => {
    if (loadedKey.current === storageKey) return; // another user signed in (or out): show their chat, not this one
    loadedKey.current = storageKey;
    const saved = restored(storageKey);
    conversationId.current = saved.conversationId;
    setMessages(saved.messages);
    setNotice(null);
  }, [storageKey]);

  useEffect(() => {
    if (loadedKey.current !== storageKey) return;
    const kept = messages.filter((m) => !m.pending).slice(-KEEP_MESSAGES);
    saveChat(storageKey, kept.length || conversationId.current ? { conversationId: conversationId.current, messages: kept } : null);
  }, [messages, storageKey]);

  const update = (id, patch) => setMessages((list) => list.map((m) => (m.id === id ? { ...m, ...patch } : m)));

  const send = useCallback(async (text, scope = {}, { escalate = false } = {}) => {
    const question = text.trim();
    if (!question) return;
    const replyId = nextId();
    setNotice(null);
    setMessages((list) => [
      ...list,
      { id: nextId(), role: 'user', text: question },
      { id: replyId, role: 'assistant', text: '', pending: true, citations: [] },
    ]);
    setBusy(true);
    try {
      if (support) {
        const ask = () => supportChat({ message: question, conversation_id: conversationId.current || undefined, escalate, ...scope });
        let done;
        try {
          done = await ask();
        } catch (err) {
          // the saved conversation expired (retention) or was cleared elsewhere: continue in a new one
          if (err.status !== 404 || !conversationId.current) throw err;
          conversationId.current = null;
          done = await ask();
        }
        conversationId.current = done.conversation_id;
        update(replyId, supportPatch(done));
        return;
      }
      let streamed = '';
      const done = await askAssistant(
        { message: question, conversation_id: conversationId.current || undefined, ...scope },
        {
          onMeta: (meta) => {
            conversationId.current = meta.conversation_id;
          },
          onToken: (t) => {
            streamed += t;
            update(replyId, { text: streamed });
          },
        },
      );
      conversationId.current = done.conversation_id;
      update(replyId, {
        text: done.answer,
        citations: done.citations || [],
        refused: done.refused,
        reason: done.reason,
        piiMasked: done.pii_masked,
        messageId: done.message_id,
        pending: false,
      });
    } catch (err) {
      update(replyId, { text: err.message || 'Something went wrong.', error: true, pending: false });
    } finally {
      setBusy(false);
    }
  }, [support]);

  const rate = useCallback(async (message, rating) => {
    update(message.id, { rating });
    try {
      await sendAssistantFeedback(message.messageId, rating);
    } catch {
      update(message.id, { rating: undefined });
    }
  }, []);

  const openSource = useCallback(async (documentId) => {
    const blob = await fetchDocumentFile(documentId);
    const url = URL.createObjectURL(blob);
    window.open(url, '_blank', 'noopener');
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  }, []);

  /** New chat: start over on screen. Earlier chats stay remembered on the server (until cleared or expired). */
  const reset = useCallback(() => {
    conversationId.current = null;
    setMessages([]);
    setNotice(null);
    saveChat(storageKey, null);
  }, [storageKey]);

  /** Clear chat history: deletes the customer's saved conversations on the server, then starts over. */
  const clearHistory = useCallback(async () => {
    setBusy(true);
    try {
      const done = await clearSupportHistory();
      conversationId.current = null;
      setMessages([]);
      saveChat(storageKey, null);
      const kept = done?.kept_open_requests || [];
      setNotice({
        text: kept.length
          ? `Your chat history has been cleared. Your open support request ${kept.join(', ')} stays with our team.`
          : 'Your chat history has been cleared.',
      });
    } catch (err) {
      setNotice({ text: err.message || 'Your chat history couldn’t be cleared. Please try again.', error: true });
    } finally {
      setBusy(false);
    }
  }, [storageKey]);

  return { messages, busy, send, rate, openSource, reset, clearHistory, notice, support };
}
