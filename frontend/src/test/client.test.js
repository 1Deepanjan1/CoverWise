import { describe, expect, it, vi } from 'vitest';
import { ApiError, createPayment, getPlans, getProfile, login, setUnauthorizedHandler } from '../api/client.js';
import { saveSession } from '../api/session.js';

function mockFetch(status, body) {
  const fn = vi.fn().mockResolvedValue({
    ok: status >= 200 && status < 300,
    status,
    text: () => Promise.resolve(body === undefined ? '' : JSON.stringify(body)),
  });
  vi.stubGlobal('fetch', fn);
  return fn;
}

describe('api client', () => {
  it('attaches the bearer token and JSON headers', async () => {
    saveSession({ token: 'tok-123', user: { id: 1 } });
    const fetchFn = mockFetch(200, { id: 1, full_name: 'Asha' });
    const data = await getProfile();
    expect(data.full_name).toBe('Asha');
    const [url, opts] = fetchFn.mock.calls[0];
    expect(url).toBe('http://localhost:8000/api/customers/me');
    expect(opts.headers.Authorization).toBe('Bearer tok-123');
  });

  it('does not send Authorization when logged out and builds query strings', async () => {
    const fetchFn = mockFetch(200, []);
    await getPlans({ category: 'health', sort: 'premium_asc', provider: '' });
    const [url, opts] = fetchFn.mock.calls[0];
    expect(url).toBe('http://localhost:8000/api/catalog/plans?category=health&sort=premium_asc');
    expect(opts.headers.Authorization).toBeUndefined();
  });

  it('parses the error envelope into an ApiError', async () => {
    mockFetch(409, { error: { code: 'EMAIL_TAKEN', message: 'Email already registered', request_id: 'req-1' } });
    const err = await login('a@b.co', 'x').catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(409);
    expect(err.code).toBe('EMAIL_TAKEN');
    expect(err.message).toBe('Email already registered');
    expect(err.requestId).toBe('req-1');
  });

  it('sends the Idempotency-Key header for payments', async () => {
    saveSession({ token: 't', user: { id: 1 } });
    const fetchFn = mockFetch(201, { id: 5, status: 'SUCCESS' });
    await createPayment({ policy_id: 3 }, 'key-abc');
    const [, opts] = fetchFn.mock.calls[0];
    expect(opts.method).toBe('POST');
    expect(opts.headers['Idempotency-Key']).toBe('key-abc');
    expect(JSON.parse(opts.body)).toEqual({ policy_id: 3 });
  });

  it('calls the unauthorized handler on 401 for authenticated requests', async () => {
    saveSession({ token: 'expired', user: { id: 1 } });
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    mockFetch(401, { error: { code: 'UNAUTHORIZED', message: 'Token expired' } });
    await expect(getProfile()).rejects.toMatchObject({ status: 401, code: 'UNAUTHORIZED' });
    expect(handler).toHaveBeenCalledTimes(1);
    setUnauthorizedHandler(null);
  });

  it('maps network failures to a NETWORK_ERROR ApiError', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    await expect(getPlans()).rejects.toMatchObject({ code: 'NETWORK_ERROR', status: 0 });
  });
});
