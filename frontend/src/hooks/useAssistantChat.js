import { useCallback, useRef, useState } from 'react';
import { askAssistant, fetchDocumentFile, sendAssistantFeedback, supportChat } from '../api/client.js';

let localId = 0;
const nextId = () => `m${++localId}`;
export const TALK_TO_PERSON = 'I would like to talk to a person.';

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

/**
 * Chat state for Ask CoverWise.
 * - `support` (signed-in customers): the Customer Support Agent answers about the customer's own claims, policies,
 *   payments and KYC, answers policy questions from the documents with sources, asks clarifying questions and can
 *   pass the conversation to a person. It never changes anything.
 * - otherwise: the policy assistant, streamed; tokens are replaced by the validated answer when `done` arrives.
 */
export function useAssistantChat({ support = false } = {}) {
  const [messages, setMessages] = useState([]);
  const [busy, setBusy] = useState(false);
  const conversationId = useRef(null);

  const update = (id, patch) => setMessages((list) => list.map((m) => (m.id === id ? { ...m, ...patch } : m)));

  const send = useCallback(async (text, scope = {}, { escalate = false } = {}) => {
    const question = text.trim();
    if (!question) return;
    const replyId = nextId();
    setMessages((list) => [
      ...list,
      { id: nextId(), role: 'user', text: question },
      { id: replyId, role: 'assistant', text: '', pending: true, citations: [] },
    ]);
    setBusy(true);
    try {
      if (support) {
        const done = await supportChat({ message: question, conversation_id: conversationId.current || undefined, escalate, ...scope });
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

  const reset = useCallback(() => {
    conversationId.current = null;
    setMessages([]);
  }, []);

  return { messages, busy, send, rate, openSource, reset, support };
}
