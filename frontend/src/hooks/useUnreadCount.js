import { useCallback, useEffect, useState } from 'react';
import { getUnreadCount } from '../api/client.js';

const POLL_MS = 30000;

/** Polls the unread notification count every 30s while enabled. */
export function useUnreadCount(enabled) {
  const [count, setCount] = useState(0);

  const refresh = useCallback(() => {
    if (!enabled) return;
    getUnreadCount()
      .then((res) => setCount(Number(res?.count) || 0))
      .catch(() => {
        /* the bell is non-critical; ignore transient errors */
      });
  }, [enabled]);

  useEffect(() => {
    if (!enabled) {
      setCount(0);
      return undefined;
    }
    refresh();
    const t = setInterval(refresh, POLL_MS);
    window.addEventListener('coverwise:notifications-changed', refresh);
    return () => {
      clearInterval(t);
      window.removeEventListener('coverwise:notifications-changed', refresh);
    };
  }, [enabled, refresh]);

  return count;
}

/** Lets pages tell the navbar bell to refresh after marking notifications read. */
export function notifyNotificationsChanged() {
  window.dispatchEvent(new Event('coverwise:notifications-changed'));
}
