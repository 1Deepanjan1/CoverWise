// Session lives in sessionStorage so it is cleared when the tab closes (skills.md §7).
const KEY = 'coverwise.session';

export function loadSession() {
  try {
    const raw = sessionStorage.getItem(KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function saveSession(session) {
  sessionStorage.setItem(KEY, JSON.stringify(session));
}

export function clearSession() {
  sessionStorage.removeItem(KEY);
}

export function getToken() {
  return loadSession()?.token || null;
}
