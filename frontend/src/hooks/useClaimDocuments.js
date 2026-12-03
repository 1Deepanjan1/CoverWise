import { useEffect } from 'react';
import { listClaimDocuments } from '../api/client.js';
import { useAsync } from './useAsync.js';

export const DOCUMENT_POLL_MS = 3000;

/**
 * Loads a claim's supporting documents ({documents, summary}) and, while any document is still
 * being checked (PENDING), refreshes the list every few seconds. Pass a falsy id to load nothing.
 */
export function useClaimDocuments(claimId, interval = DOCUMENT_POLL_MS) {
  const state = useAsync(() => (claimId ? listClaimDocuments(claimId) : Promise.resolve(null)), [claimId]);
  const checking = (state.data?.documents || []).some((d) => d.verification_status === 'PENDING');
  const { reload } = state;

  useEffect(() => {
    if (!checking) return undefined;
    const timer = setInterval(reload, interval);
    return () => clearInterval(timer);
  }, [checking, reload, interval]);

  return state;
}
