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

  if (!res.ok) {
    const err = data && data.error ? data.error : {};
    const apiError = new ApiError({
      status: res.status,
      code: err.code || `HTTP_${res.status}`,
      message: err.message || defaultMessage(res.status),
      requestId: err.request_id,
      details: err.details,
    });
    if (res.status === 401 && token && unauthorizedHandler) unauthorizedHandler();
    throw apiError;
  }
  return data;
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

// ---- notifications ----
export const listNotifications = () => request('/notifications');
export const getUnreadCount = () => request('/notifications/unread-count');
export const markNotificationRead = (id) => request(`/notifications/${id}/read`, { method: 'POST' });
export const markAllNotificationsRead = () => request('/notifications/read-all', { method: 'POST' });
