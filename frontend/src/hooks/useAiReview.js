import { useCallback, useState } from 'react';
import * as api from '../api/client.js';
import { useAsync } from './useAsync.js';

/**
 * Admin › AI review: the queue of advisory review tasks (KYC, claim, fraud) and the selected task's run.
 * Loads nothing until `enabled` (the tab is opened). Closing a task records the reviewer's view and the
 * decision they made on the existing KYC or claim screen; it never makes that decision.
 */
export function useAiReview(enabled) {
  const [filters, setFilters] = useState({ status: 'OPEN', kind: '', band: '' });
  const list = useAsync(() => (enabled ? api.listReviewTasks(filters) : []), [enabled, filters.status, filters.kind, filters.band]);
  const [selected, setSelected] = useState(null);
  const detail = useAsync(() => (selected ? api.getAgentRun(selected.run_id) : null), [selected?.run_id]);
  const reloadList = list.reload;
  const reloadDetail = detail.reload;

  const setFilter = useCallback((key, value) => setFilters((f) => ({ ...f, [key]: value })), []);

  const close = useCallback(
    async (agreed, note) => {
      await api.resumeAgentRun(selected.run_id, { agreed, note: note || undefined });
      setSelected((t) => (t ? { ...t, status: 'RESOLVED' } : t));
      reloadDetail();
      reloadList();
    },
    [selected, reloadDetail, reloadList],
  );

  return { filters, setFilter, list, selected, open: setSelected, closeDialog: () => setSelected(null), detail, close };
}
