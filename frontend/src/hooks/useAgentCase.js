import { useCallback, useEffect, useRef, useState } from 'react';
import * as api from '../api/client.js';

const POLL_MS = 1000;
const MAX_POLLS = 60;

/**
 * One advisory agent case for a subject (admin only): loads the latest run of `kind` for `subjectId`, starts a new
 * one on request and polls until it stops at human review. It never changes the subject.
 * kind: 'fraud_screen' (claim id) | 'kyc_review' (KYC submission id) | 'claim_review' (claim id).
 * Returns { run, loading, error, starting, start, close }.
 */
export function useAgentCase(kind, subjectId, { enabled = true, pollMs = POLL_MS } = {}) {
  const claimId = subjectId;
  const [state, setState] = useState({ run: null, loading: Boolean(claimId && enabled), error: null, starting: false });
  const timer = useRef(null);
  const alive = useRef(true);

  const poll = useCallback(
    async (runId, left = MAX_POLLS) => {
      try {
        const run = await api.getAgentRun(runId);
        if (!alive.current) return;
        if (run.status === 'RUNNING' && left > 0) {
          setState((s) => ({ ...s, run, starting: true }));
          timer.current = setTimeout(() => poll(runId, left - 1), pollMs);
          return;
        }
        setState((s) => ({ ...s, run, starting: false, loading: false }));
      } catch (error) {
        if (alive.current) setState((s) => ({ ...s, error, starting: false, loading: false }));
      }
    },
    [pollMs],
  );

  useEffect(() => {
    alive.current = true;
    if (!claimId || !enabled) return undefined;
    setState({ run: null, loading: true, error: null, starting: false });
    api
      .listAgentRuns({ kind, subjectId: claimId, limit: 1 })
      .then((runs) => {
        if (!alive.current) return;
        if (runs.length) poll(runs[0].id);
        else setState((s) => ({ ...s, loading: false }));
      })
      .catch((error) => {
        if (alive.current) setState((s) => ({ ...s, error, loading: false }));
      });
    return () => {
      alive.current = false;
      clearTimeout(timer.current);
    };
  }, [kind, claimId, enabled, poll]);

  const start = useCallback(async () => {
    setState((s) => ({ ...s, starting: true, error: null }));
    try {
      const run = await api.startAgentCase(kind, claimId);
      await poll(run.id);
    } catch (error) {
      setState((s) => ({ ...s, error, starting: false }));
    }
  }, [kind, claimId, poll]);

  // Close the advisory review: did the reviewer find the flagged signals relevant?
  const runId = state.run?.id;
  const close = useCallback(
    async (agreed, note) => {
      if (!runId) return;
      setState((s) => ({ ...s, error: null }));
      try {
        await api.resumeAgentRun(runId, { agreed, note });
        await poll(runId);
      } catch (error) {
        setState((s) => ({ ...s, error }));
      }
    },
    [runId, poll],
  );

  return { ...state, start, close };
}

/** Advisory fraud check for one claim (P1). */
export const useFraudCheck = (claimId, options) => useAgentCase('fraud_screen', claimId, options);

/** Advisory AI KYC note for one submission (P2). */
export const useKycNote = (submissionId, options) => useAgentCase('kyc_review', submissionId, options);

/** Advisory claim assessment for one claim (P3): rules, cited policy wording and the fraud screen. */
export const useClaimAssessment = (claimId, options) => useAgentCase('claim_review', claimId, options);
