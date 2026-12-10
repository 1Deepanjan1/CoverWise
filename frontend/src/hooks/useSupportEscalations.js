import { useCallback, useState } from 'react';
import * as api from '../api/client.js';
import { useAsync } from './useAsync.js';

/** Admin › AI review › support escalations: customers who asked for a person. Only a person resolves one. */
export function useSupportEscalations(enabled) {
  const [status, setStatus] = useState('OPEN');
  const list = useAsync(() => (enabled ? api.listSupportEscalations(status) : []), [enabled, status]);
  const [busyId, setBusyId] = useState(null);
  const [error, setError] = useState('');
  const reload = list.reload;

  const resolve = useCallback(
    async (id, note) => {
      setBusyId(id);
      setError('');
      try {
        await api.resolveSupportEscalation(id, note);
        reload();
      } catch (err) {
        setError(err.message || 'Could not resolve the request.');
      } finally {
        setBusyId(null);
      }
    },
    [reload],
  );

  return { status, setStatus, list, resolve, busyId, error };
}
