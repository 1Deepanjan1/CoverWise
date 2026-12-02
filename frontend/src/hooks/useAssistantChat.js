import { useCallback, useRef, useState } from 'react';
import { askAssistant, fetchDocumentFile, sendAssistantFeedback } from '../api/client.js';

let localId = 0;
const nextId = () => `m${++localId}`;

/**
 * Chat state for the AI Policy Assistant. Streamed tokens are shown as they arrive, then replaced by
 * the server's validated answer (with citations) when the `done` event arrives.
 */
export function useAssistantChat() {
  const [messages, setMessages] = useState([]);
  const [busy, setBusy] = useState(false);
  const conversationId = useRef(null);

  const update = (id, patch) => setMessages((list) => list.map((m) => (m.id === id ? { ...m, ...patch } : m)));

  const send = useCallback(async (text, scope = {}) => {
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
  }, []);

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

  return { messages, busy, send, rate, openSource, reset };
}
