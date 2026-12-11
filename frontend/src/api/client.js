// The only module that calls fetch. One function per gateway endpoint.
import { getToken } from './session.js';

export const API_URL = (import.meta.env.VITE_API_URL || 'http://localhost:8000/api').replace(/\/$/, '');

export class ApiError extends Error {
  constructor({ status, code, message, requestId, details }) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.details = details;
  }
}

let unauthorizedHandler = null;

/** Registered by AuthContext: called when an authenticated request gets 401. */
export function setUnauthorizedHandler(fn) {
  unauthorizedHandler = fn;
}

function buildQuery(params = {}) {
  const q = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') q.set(k, String(v));
  });
  const s = q.toString();
  return s ? `?${s}` : '';
}

export async function request(path, { method = 'GET', body, headers = {}, query } = {}) {
  const token = getToken();
  const finalHeaders = { Accept: 'application/json', ...headers };
  if (body !== undefined) finalHeaders['Content-Type'] = 'application/json';
  if (token) finalHeaders.Authorization = `Bearer ${token}`;

  let res;
  try {
    res = await fetch(`${API_URL}${path}${buildQuery(query)}`, {
      method,
      headers: finalHeaders,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError({
      status: 0,
      code: 'NETWORK_ERROR',
      message: 'Cannot reach the CoverWise servers. Please check your connection and try again.',
    });
  }

  if (res.status === 204) return null;

  let data = null;
  const text = await res.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }

  if (!res.ok) throw toApiError(res.status, data, token);
  return data;
}

/** Builds an ApiError from an error envelope and triggers the 401 handler for signed-in users. */
function toApiError(status, data, token) {
  const err = data && data.error ? data.error : {};
  if (status === 401 && token && unauthorizedHandler) unauthorizedHandler();
  return new ApiError({
    status,
    code: err.code || `HTTP_${status}`,
    message: err.message || defaultMessage(status),
    requestId: err.request_id,
    details: err.details,
  });
}

/** fetch with auth + network/error handling; returns the ok Response for non-JSON bodies. */
async function fetchOk(path, init = {}) {
  const token = getToken();
  const headers = { ...(init.headers || {}) };
  if (token) headers.Authorization = `Bearer ${token}`;
  let res;
  try {
    res = await fetch(`${API_URL}${path}`, { ...init, headers });
  } catch {
    throw new ApiError({
      status: 0,
      code: 'NETWORK_ERROR',
      message: 'Cannot reach the CoverWise servers. Please check your connection and try again.',
    });
  }
  if (!res.ok) {
    let data = null;
    try {
      data = JSON.parse(await res.text());
    } catch {
      data = null;
    }
    throw toApiError(res.status, data, token);
  }
  return res;
}

/** Splits server-sent-event text into [{event, data}] and returns the unparsed remainder. */
export function parseSSE(buffer) {
  const events = [];
  const blocks = buffer.split('\n\n');
  const rest = blocks.pop();
  blocks.forEach((block) => {
    let event = 'message';
    let data = '';
    block.split('\n').forEach((line) => {
      if (line.startsWith('event: ')) event = line.slice(7);
      else if (line.startsWith('data: ')) data += line.slice(6);
    });
    if (data) {
      try {
        events.push({ event, data: JSON.parse(data) });
      } catch {
        /* ignore malformed event */
      }
    }
  });
  return { events, rest };
}

function defaultMessage(status) {
  if (status === 401) return 'Please sign in to continue.';
  if (status === 403) return 'You do not have permission to do that.';
  if (status === 404) return 'We could not find what you were looking for.';
  if (status >= 500) return 'Something went wrong on our side. Please try again.';
  return 'Request failed.';
}

/** Turns a 422 details list into a readable message (falls back to the main message). */
export function errorText(err) {
  if (!err) return '';
  if (Array.isArray(err.details) && err.details.length) {
    const parts = err.details
      .map((d) => (typeof d === 'string' ? d : [d.field || d.loc?.slice(-1)[0], d.message || d.msg].filter(Boolean).join(': ')))
      .filter(Boolean);
    if (parts.length) return `${err.message} ${parts.join('; ')}`;
  }
  return err.message || 'Something went wrong.';
}

// ---- auth ----
export const register = (payload) => request('/auth/register', { method: 'POST', body: payload });
export const login = (email, password) => request('/auth/login', { method: 'POST', body: { email, password } });
export const getMe = () => request('/auth/me');
export const listUsers = () => request('/auth/users');

// ---- customers ----
export const getProfile = () => request('/customers/me');
export const updateProfile = (payload) => request('/customers/me', { method: 'PUT', body: payload });
export const listCustomers = () => request('/customers');

// ---- catalog ----
export const getCategories = () => request('/catalog/categories');
export const getProviders = () => request('/catalog/providers');
export const getPlans = (filters = {}) => request('/catalog/plans', { query: filters });
export const getPlan = (id) => request(`/catalog/plans/${encodeURIComponent(id)}`);
export const adminListPlans = () => request('/catalog/admin/plans');
export const createPlan = (payload) => request('/catalog/plans', { method: 'POST', body: payload });
export const updatePlan = (id, payload) => request(`/catalog/plans/${id}`, { method: 'PUT', body: payload });
export const deactivatePlan = (id) => request(`/catalog/plans/${id}`, { method: 'DELETE' });

// ---- quotes ----
export const comparePlans = (ids) => request('/quotes/compare', { query: { plan_ids: ids.join(',') } });
export const createQuote = (payload) => request('/quotes', { method: 'POST', body: payload });
export const listQuotes = () => request('/quotes');
export const getQuote = (id) => request(`/quotes/${id}`);

// ---- policies ----
export const createPolicy = (payload) => request('/policies', { method: 'POST', body: payload });
export const listPolicies = () => request('/policies');
export const getPolicy = (id) => request(`/policies/${encodeURIComponent(id)}`);
export const cancelPolicy = (id) => request(`/policies/${id}/cancel`, { method: 'POST' });
export const renewPolicy = (id) => request(`/policies/${id}/renew`, { method: 'POST' });
export const adminListPolicies = () => request('/policies/admin/all');

// ---- payments ----
export const createPayment = (payload, idempotencyKey) =>
  request('/payments', { method: 'POST', body: payload, headers: { 'Idempotency-Key': idempotencyKey } });
export const listPayments = () => request('/payments');
export const retryActivation = (id) => request(`/payments/${id}/retry-activation`, { method: 'POST' });
export const adminListPayments = () => request('/payments/admin/all');

// ---- claims ----
export const createClaim = (payload) => request('/claims', { method: 'POST', body: payload });
export const listClaims = () => request('/claims');
export const getClaim = (id) => request(`/claims/${encodeURIComponent(id)}`);
export const adminListClaims = (status) => request('/claims/admin/all', { query: { status } });
export const reviewClaim = (id, payload) => request(`/claims/${id}/review`, { method: 'POST', body: payload });

// ---- multi-agent (LangGraph, advisory only; admin endpoints) ----
export const startAgentCase = (kind, subjectId) =>
  request('/agents/cases', { method: 'POST', body: { kind, subject_id: subjectId } });
export const getAgentRun = (runId) => request(`/agents/runs/${encodeURIComponent(runId)}`);
export const listAgentRuns = ({ kind, subjectId, status, limit } = {}) =>
  request('/agents/runs', { query: { kind, subject_id: subjectId, status, limit } });
export const resumeAgentRun = (runId, { agreed, note } = {}) =>
  request(`/agents/runs/${encodeURIComponent(runId)}/resume`, { method: 'POST', body: { agreed, note } });
export const listReviewTasks = ({ status, kind, band } = {}) =>
  request('/agents/review-tasks', { query: { status, kind, band } });

// ---- Ask CoverWise support agent (customers: own records, cited policy answers, "Talk to a person") ----
/** payload: { message, conversation_id?, escalate?, plan_id?, category? } → { conversation_id, reply, pii_masked } */
export const supportChat = (payload) => request('/agents/support/chat', { method: 'POST', body: payload });
/** P7 memory: the customer's own recent chats (topics, numbers) and support requests; and Clear chat history. */
export const supportHistory = () => request('/agents/support/history');
export const clearSupportHistory = () => request('/agents/support/history', { method: 'DELETE' });
export const listSupportEscalations = (status = 'OPEN') => request('/agents/support/escalations', { query: { status } });
export const resolveSupportEscalation = (id, note) =>
  request(`/agents/support/escalations/${encodeURIComponent(id)}/resolve`, { method: 'POST', body: { note: note || null } });

// ---- claim supporting documents ----
const claimDocsPath = (claimId) => `/claims/${encodeURIComponent(claimId)}/documents`;
/** Uploads one supporting document (multipart: file + doc_type). Resolves with the Document. */
export async function uploadClaimDocument(claimId, file, docType = 'invoice') {
  const data = new FormData();
  data.append('file', file);
  data.append('doc_type', docType);
  const res = await fetchOk(claimDocsPath(claimId), { method: 'POST', body: data, headers: { Accept: 'application/json' } });
  return res.json();
}
/** Resolves with {documents, summary}. */
export const listClaimDocuments = (claimId) => request(claimDocsPath(claimId));
/** Downloads a claim document (auth required) and saves it via a temporary object URL. */
export async function downloadClaimDocument(claimId, doc) {
  const res = await fetchOk(`${claimDocsPath(claimId)}/${encodeURIComponent(doc.id)}/file`);
  const url = URL.createObjectURL(await res.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = doc.filename || `document-${doc.id}`;
  link.rel = 'noopener';
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
export const reviewClaimDocument = (claimId, docId, decision, note) =>
  request(`${claimDocsPath(claimId)}/${encodeURIComponent(docId)}/review`, {
    method: 'POST',
    body: note ? { decision, note } : { decision },
  });
export const recheckClaimDocument = (claimId, docId) =>
  request(`${claimDocsPath(claimId)}/${encodeURIComponent(docId)}/recheck`, { method: 'POST' });

// ---- digital KYC (identity verification) ----
/** Resolves with {status, can_submit, reason, submissions, disclaimer}. */
export const getMyKyc = () => request('/customers/me/kyc');
/** Submits one identity document (multipart: file, doc_type, consent). Resolves with the submission. */
export async function submitKyc(file, docType, consent) {
  const data = new FormData();
  data.append('file', file);
  data.append('doc_type', docType);
  data.append('consent', consent ? 'true' : 'false');
  const res = await fetchOk('/customers/me/kyc', { method: 'POST', body: data, headers: { Accept: 'application/json' } });
  return res.json();
}
/** Downloads a KYC document (owner or admin) and saves it via a temporary object URL. */
export async function downloadKycFile(id, filename) {
  const res = await fetchOk(`/customers/kyc/${encodeURIComponent(id)}/file`);
  const url = URL.createObjectURL(await res.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = filename || `kyc-document-${id}`;
  link.rel = 'noopener';
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
export const adminListKyc = (status) => request('/customers/kyc', { query: { status } });
export const adminGetKyc = (id) => request(`/customers/kyc/${encodeURIComponent(id)}`);
export const reviewKyc = (id, decision, note) =>
  request(`/customers/kyc/${encodeURIComponent(id)}/review`, {
    method: 'POST',
    body: note ? { decision, note } : { decision },
  });
export const recheckKyc = (id) => request(`/customers/kyc/${encodeURIComponent(id)}/recheck`, { method: 'POST' });

// ---- notifications ----
export const listNotifications = () => request('/notifications');
export const getUnreadCount = () => request('/notifications/unread-count');
export const markNotificationRead = (id) => request(`/notifications/${id}/read`, { method: 'POST' });
export const markAllNotificationsRead = () => request('/notifications/read-all', { method: 'POST' });

// ---- AI Policy Assistant ----
/**
 * Streams an answer. Calls onToken(text) for each streamed piece and resolves with the final,
 * validated payload ({answer, citations, refused, ...}). Always display the final `answer`.
 */
export async function askAssistant(payload, { onToken, onMeta, signal } = {}) {
  const res = await fetchOk('/assistant/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify({ ...payload, stream: true }),
    signal,
  });
  let buffer = '';
  let done = null;
  const handle = (text) => {
    const parsed = parseSSE(buffer + text);
    buffer = parsed.rest;
    parsed.events.forEach(({ event, data }) => {
      if (event === 'meta') onMeta?.(data);
      else if (event === 'token') onToken?.(data.text);
      else if (event === 'done') done = data;
      else if (event === 'error') throw new ApiError({ status: 503, code: data.code, message: data.message });
    });
  };
  if (res.body && res.body.getReader) {
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    for (;;) {
      const { value, done: finished } = await reader.read();
      if (finished) break;
      handle(decoder.decode(value, { stream: true }));
    }
  } else {
    handle(await res.text());
  }
  handle('\n\n');
  if (!done) throw new ApiError({ status: 502, code: 'STREAM_INCOMPLETE', message: 'The answer was interrupted. Please try again.' });
  return done;
}
export const getConversation = (id) => request(`/assistant/conversations/${encodeURIComponent(id)}`);
export const sendAssistantFeedback = (messageId, rating) =>
  request('/assistant/feedback', { method: 'POST', body: { message_id: messageId, rating } });

// ---- knowledge base documents ----
export const listDocuments = () => request('/documents');
export const reindexDocument = (id) => request(`/documents/${id}/reindex`, { method: 'POST' });
export const deactivateDocument = (id) => request(`/documents/${id}/deactivate`, { method: 'POST' });
/** formData: file, title, doc_type, visibility, category?, plan_id?, provider? */
export async function uploadDocument(formData) {
  const res = await fetchOk('/documents', { method: 'POST', body: formData, headers: { Accept: 'application/json' } });
  return res.json();
}
/** Downloads a document PDF (auth required) and returns a Blob for an object URL. */
export async function fetchDocumentFile(id) {
  const res = await fetchOk(`/documents/${encodeURIComponent(id)}/file`);
  return res.blob();
}
