import { useCallback, useEffect, useState } from 'react';
import { adminGetKyc, adminListKyc, downloadKycFile, recheckKyc, reviewKyc } from '../api/client.js';
import { KYC_POLL_MS } from '../utils/kyc.js';
import { useAsync } from './useAsync.js';

/**
 * Admin KYC queue + detail. Nothing is requested until `enabled` becomes true (the KYC tab was opened).
 * The open submission is refreshed every few seconds while its automatic checks are running.
 */
export function useAdminKyc(enabled, interval = KYC_POLL_MS) {
  const [filter, setFilter] = useState('OPEN');
  const [selectedId, setSelectedId] = useState(null);
  const list = useAsync(() => (enabled ? adminListKyc(filter) : Promise.resolve(null)), [enabled, filter]);
  const detail = useAsync(() => (selectedId ? adminGetKyc(selectedId) : Promise.resolve(null)), [selectedId]);
  const checking = detail.data?.verification_status === 'PENDING';
  const reloadDetail = detail.reload;
  const { setData: setDetail } = detail;
  const reloadList = list.reload;

  useEffect(() => {
    if (!checking) return undefined;
    const timer = setInterval(reloadDetail, interval);
    return () => clearInterval(timer);
  }, [checking, reloadDetail, interval]);

  // Review/recheck responses may omit the text preview; keep the one already loaded.
  const merge = useCallback(
    (updated) => setDetail((cur) => ({ ...(cur || {}), ...updated, ocr_text_preview: updated.ocr_text_preview || cur?.ocr_text_preview })),
    [setDetail],
  );

  const actions = {
    review: async (sub, decision, note) => {
      merge(await reviewKyc(sub.id, decision, note));
      reloadList();
    },
    recheck: async (sub) => {
      merge(await recheckKyc(sub.id)); // PENDING again: polled until the checks finish
      reloadList();
    },
    download: (sub) => downloadKycFile(sub.id, sub.filename),
  };

  const close = () => {
    setSelectedId(null);
    reloadList(); // statuses may have changed while the panel was open
  };

  // The first render after opening the tab happens before the request starts: report it as loading.
  const listState = enabled && list.data === null && !list.error ? { ...list, loading: true } : list;
  const detailState = selectedId && detail.data === null && !detail.error ? { ...detail, loading: true } : detail;

  const open = (id) => {
    setDetail(null); // never show the previously opened submission while the next one loads
    setSelectedId(id);
  };

  return { list: listState, filter, setFilter, detail: detailState, selectedId, open, close, actions };
}
