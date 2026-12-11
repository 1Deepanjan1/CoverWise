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
  clearChats(); // a signed-out tab keeps no chat
}

// Ask CoverWise restores the open chat after a reload (P7). Same storage and lifetime as the session: the tab only.
const CHAT_PREFIX = 'coverwise.chat.';

export function loadChat(key) {
  if (!key) return null;
  try {
    const raw = sessionStorage.getItem(CHAT_PREFIX + key);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function saveChat(key, chat) {
  if (!key) return;
  try {
    if (chat) sessionStorage.setItem(CHAT_PREFIX + key, JSON.stringify(chat));
    else sessionStorage.removeItem(CHAT_PREFIX + key);
  } catch {
    // storage full or disabled: the chat simply isn't restored after a reload
  }
}

export function clearChats() {
  for (let i = sessionStorage.length - 1; i >= 0; i -= 1) {
    const k = sessionStorage.key(i);
    if (k && k.startsWith(CHAT_PREFIX)) sessionStorage.removeItem(k);
  }
}

export function getToken() {
  return loadSession()?.token || null;
}
