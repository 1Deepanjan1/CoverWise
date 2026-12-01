import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';

const KEY = 'coverwise.compare';
export const MAX_COMPARE = 3;

const CompareContext = createContext(null);

function load() {
  try {
    const raw = sessionStorage.getItem(KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.slice(0, MAX_COMPARE) : [];
  } catch {
    return [];
  }
}

/** Keeps up to 3 selected plans ({id, name, provider}) persisted in sessionStorage. */
export function CompareProvider({ children }) {
  const [items, setItems] = useState(load);

  useEffect(() => {
    sessionStorage.setItem(KEY, JSON.stringify(items));
  }, [items]);

  const isSelected = useCallback((id) => items.some((p) => p.id === id), [items]);

  const toggle = useCallback((plan) => {
    setItems((cur) => {
      if (cur.some((p) => p.id === plan.id)) return cur.filter((p) => p.id !== plan.id);
      if (cur.length >= MAX_COMPARE) return cur;
      return [...cur, { id: plan.id, name: plan.name, provider: plan.provider?.name || '' }];
    });
  }, []);

  const remove = useCallback((id) => setItems((cur) => cur.filter((p) => p.id !== id)), []);
  const clear = useCallback(() => setItems([]), []);

  const value = useMemo(
    () => ({ items, ids: items.map((p) => p.id), isSelected, toggle, remove, clear, isFull: items.length >= MAX_COMPARE }),
    [items, isSelected, toggle, remove, clear],
  );
  return <CompareContext.Provider value={value}>{children}</CompareContext.Provider>;
}

export function useCompare() {
  const ctx = useContext(CompareContext);
  if (!ctx) throw new Error('useCompare must be used inside CompareProvider');
  return ctx;
}
