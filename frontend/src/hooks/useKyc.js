import { useEffect } from 'react';
import { getMyKyc } from '../api/client.js';
import { isKycChecking, KYC_POLL_MS } from '../utils/kyc.js';
import { useAsync } from './useAsync.js';

/**
 * Loads the signed-in customer's KYC status and, while automatic checks are running (PENDING),
 * refreshes it every few seconds. Polling stops as soon as the checks finish.
 */
export function useKyc(interval = KYC_POLL_MS) {
  const state = useAsync(getMyKyc, []);
  const checking = isKycChecking(state.data);
  const { reload } = state;

  useEffect(() => {
    if (!checking) return undefined;
    const timer = setInterval(reload, interval);
    return () => clearInterval(timer);
  }, [checking, reload, interval]);

  return state;
}
