import { renderHook, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { adminListKyc, downloadKycFile, recheckKyc, reviewKyc, submitKyc } from '../api/client.js';
import { clearSession, saveSession } from '../api/session.js';
import { useKyc } from '../hooks/useKyc.js';
import Admin from '../pages/Admin.jsx';
import Profile from '../pages/Profile.jsx';
import { renderWithProviders } from './renderWithProviders.jsx';

const user = () => userEvent.setup({ applyAccept: false });
const png = (name = 'pan.png') => new File(['\x89PNG test'], name, { type: 'image/png' });
const reply = (status, body) => ({
  ok: status < 300,
  status,
  text: () => Promise.resolve(body == null ? '' : JSON.stringify(body)),
  json: () => Promise.resolve(body),
  blob: () => Promise.resolve(new Blob(['file'])),
});
const DISCLAIMER = 'Automatic checks help our team but do not prove a document is genuine.';
const PROFILE = { id: 1, user_id: 1, email: 'asha@example.com', full_name: 'Asha Rao', date_of_birth: '1990-05-01', phone: '', gender: '', address: '', city: '', state: '', pincode: '' };

function makeSub(overrides = {}) {
  return {
    id: 11,
    doc_type: 'PAN',
    filename: 'pan.png',
    content_type: 'image/png',
    size_bytes: 40960,
    verification_status: 'CHECKS_PASSED',
    extracted: { id_number_masked: 'XXXXXX234F', name: 'ASHA RAO', date_of_birth: '1990-05-01', year_of_birth: null, expiry_date: null, other_id_types: [] },
    findings: [],
    checked_at: '2026-12-01T10:00:00Z',
    review_decision: null,
    review_note: null,
    reviewed_at: null,
    created_at: '2026-12-01T09:59:00Z',
    ...overrides,
  };
}
const status = (overrides = {}) => ({ status: 'NOT_SUBMITTED', can_submit: true, reason: null, submissions: [], disclaimer: DISCLAIMER, ...overrides });
const adminSub = (overrides = {}) => makeSub({
  user_id: 1,
  customer_name: 'Asha Rao',
  customer_email: 'asha@example.com',
  profile_date_of_birth: '1990-05-01',
  sha256: 'abc123',
  ocr_engine: 'tesseract',
  ocr_text_preview: null,
  ...overrides,
});

/** Routes fetch calls by "METHOD /path" (gateway prefix stripped); unknown routes get 404. */
function mockApi(routes) {
  const calls = [];
  const fetchFn = vi.fn((url, opts = {}) => {
    const path = url.replace(/^.*\/api/, '');
    const key = `${opts.method || 'GET'} ${path}`;
    calls.push({ key, opts });
    const handler = routes[key];
    if (handler) return Promise.resolve(typeof handler === 'function' ? handler(opts) : handler);
    return Promise.resolve(reply(404, null));
  });
  vi.stubGlobal('fetch', fetchFn);
  return calls;
}

afterEach(() => {
  clearSession();
});

describe('KYC API helpers', () => {
  it('submitKyc posts multipart file, doc_type and consent with the auth header', async () => {
    saveSession({ token: 'tok', user: { id: 1, role: 'customer' } });
    const calls = mockApi({ 'POST /customers/me/kyc': reply(201, makeSub({ verification_status: 'PENDING' })) });
    const sub = await submitKyc(png(), 'AADHAAR', true);
    expect(sub.verification_status).toBe('PENDING');
    const { opts } = calls[0];
    expect(opts.body).toBeInstanceOf(FormData);
    expect(opts.body.get('doc_type')).toBe('AADHAAR');
    expect(opts.body.get('consent')).toBe('true');
    expect(opts.body.get('file').name).toBe('pan.png');
    expect(opts.headers.Authorization).toBe('Bearer tok');
    expect(opts.headers['Content-Type']).toBeUndefined();
  });

  it('maps the error envelope (409 PROFILE_INCOMPLETE) to an ApiError', async () => {
    mockApi({ 'POST /customers/me/kyc': reply(409, { error: { code: 'PROFILE_INCOMPLETE', message: 'Add your full name and date of birth first.', request_id: 'r1' } }) });
    await expect(submitKyc(png(), 'PAN', true)).rejects.toMatchObject({
      status: 409, code: 'PROFILE_INCOMPLETE', message: 'Add your full name and date of birth first.', requestId: 'r1',
    });
  });

  it('admin helpers call the right endpoints', async () => {
    const calls = mockApi({
      'GET /customers/kyc?status=OPEN': reply(200, []),
      'POST /customers/kyc/11/review': reply(200, adminSub({ review_decision: 'REJECTED' })),
      'POST /customers/kyc/11/recheck': reply(200, adminSub({ verification_status: 'PENDING' })),
    });
    await adminListKyc('OPEN');
    await reviewKyc(11, 'REJECTED', 'Blurry photo');
    await recheckKyc(11);
    expect(calls.map((c) => c.key)).toEqual(['GET /customers/kyc?status=OPEN', 'POST /customers/kyc/11/review', 'POST /customers/kyc/11/recheck']);
    expect(JSON.parse(calls[1].opts.body)).toEqual({ decision: 'REJECTED', note: 'Blurry photo' });
  });

  it('downloadKycFile saves the blob under the original filename', async () => {
    const calls = mockApi({ 'GET /customers/kyc/11/file': reply(200, null) });
    const original = { create: URL.createObjectURL, revoke: URL.revokeObjectURL };
    URL.createObjectURL = vi.fn(() => 'blob:kyc');
    URL.revokeObjectURL = vi.fn();
    let downloaded = '';
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function click() {
      downloaded = this.download;
    });
    try {
      await downloadKycFile(11, 'passport.pdf');
    } finally {
      URL.createObjectURL = original.create;
      URL.revokeObjectURL = original.revoke;
    }
    expect(calls[0].key).toBe('GET /customers/kyc/11/file');
    expect(downloaded).toBe('passport.pdf');
  });
});

function renderProfile(kycReplies, extra = {}) {
  saveSession({ token: 'tok', user: { id: 1, role: 'customer', email: 'asha@example.com' } });
  const queue = [...kycReplies];
  const calls = mockApi({
    'GET /customers/me': reply(200, PROFILE),
    'GET /customers/me/kyc': () => reply(200, queue.length > 1 ? queue.shift() : queue[0]),
    'GET /auth/me': reply(200, { id: 1, role: 'customer' }),
    ...extra,
  });
  renderWithProviders(<Profile />, { route: '/profile', path: '/profile' });
  return calls;
}

describe('customer KYC section', () => {
  it('shows the form when not submitted and requires consent before submitting', async () => {
    const calls = renderProfile([status(), status({ status: 'PENDING', can_submit: false, reason: 'Your document is being checked.', submissions: [makeSub({ verification_status: 'PENDING', extracted: null })] }), status({ status: 'UNDER_REVIEW', can_submit: false, submissions: [makeSub()] })], {
      'POST /customers/me/kyc': reply(201, makeSub({ verification_status: 'PENDING' })),
    });
    expect(await screen.findByText('Not started')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Identity verification (KYC) — simulated' })).toBeInTheDocument();
    expect(screen.getByText(/not an official government identity verification/)).toBeInTheDocument();
    expect(screen.getByText(DISCLAIMER)).toBeInTheDocument();

    const u = user();
    await u.selectOptions(screen.getByLabelText('Document type'), 'PASSPORT');
    await u.upload(screen.getByLabelText('Document file'), png('passport.png'));
    await u.click(screen.getByRole('button', { name: 'Submit for verification' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Please tick the consent box to continue.');
    expect(calls.some((c) => c.key === 'POST /customers/me/kyc')).toBe(false);

    await u.click(screen.getByLabelText(/I consent to CoverWise running a simulated KYC check/));
    await u.click(screen.getByRole('button', { name: 'Submit for verification' }));
    await waitFor(() => expect(calls.some((c) => c.key === 'POST /customers/me/kyc')).toBe(true));
    const post = calls.find((c) => c.key === 'POST /customers/me/kyc');
    expect(post.opts.body.get('doc_type')).toBe('PASSPORT');
    expect(post.opts.body.get('consent')).toBe('true');
    expect(await screen.findByText('Your document is being checked.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Submit for verification' })).not.toBeInTheDocument();
  });

  it('rejects an unsupported file type on the client', async () => {
    renderProfile([status()]);
    await user().upload(await screen.findByLabelText('Document file'), new File(['MZ'], 'id.exe', { type: 'application/octet-stream' }));
    expect(screen.getByRole('alert')).toHaveTextContent('id.exe: only PDF, JPG, JPEG and PNG files are accepted.');
  });

  it('shows the reviewer note when rejected and allows a new submission', async () => {
    const rejected = makeSub({ verification_status: 'FLAGGED', review_decision: 'REJECTED', review_note: 'The photo is too blurry to read.', findings: [{ code: 'NAME_MISMATCH', severity: 'flag', message: 'The name on the document does not match your profile.' }] });
    renderProfile([status({ status: 'REJECTED', submissions: [rejected] })]);
    expect(await screen.findByText(/The photo is too blurry to read/)).toBeInTheDocument();
    expect(screen.getByText('The name on the document does not match your profile.')).toBeInTheDocument();
    expect(screen.getByText(/XXXXXX234F/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Download pan.png' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Submit for verification' })).toBeInTheDocument();
  });

  it('hides the form once verified and shows the reason', async () => {
    renderProfile([status({ status: 'VERIFIED', can_submit: false, reason: 'Your identity is already verified.', submissions: [makeSub({ review_decision: 'VERIFIED' })] })]);
    expect(await screen.findByText('Your identity is already verified.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Submit for verification' })).not.toBeInTheDocument();
    expect(screen.getAllByText('Verified').length).toBeGreaterThan(0);
  });

  it('explains KYC_LOCKED when the name is changed on the profile', async () => {
    renderProfile([status({ status: 'VERIFIED', can_submit: false, submissions: [makeSub({ review_decision: 'VERIFIED' })] })], {
      'PUT /customers/me': reply(409, { error: { code: 'KYC_LOCKED', message: "Name and date of birth can't be changed after KYC submission. Contact support." } }),
    });
    const name = await screen.findByLabelText('Full name');
    await waitFor(() => expect(screen.getAllByText(/cannot be changed while KYC is in progress or verified/).length).toBe(2));
    const u = user();
    await u.clear(name);
    await u.type(name, 'Asha R');
    await u.click(screen.getByRole('button', { name: 'Save changes' }));
    const alert = await screen.findByText(/can't be changed after KYC submission/);
    expect(alert.closest('[role="alert"]')).toHaveTextContent('Name and date of birth are locked.');
  });
});

describe('KYC status polling', () => {
  it('polls while PENDING and stops once checks finish', async () => {
    const fetchFn = vi.fn()
      .mockResolvedValueOnce(reply(200, status({ status: 'PENDING', can_submit: false, submissions: [makeSub({ verification_status: 'PENDING' })] })))
      .mockResolvedValue(reply(200, status({ status: 'UNDER_REVIEW', can_submit: false, submissions: [makeSub()] })));
    vi.stubGlobal('fetch', fetchFn);
    const { result, unmount } = renderHook(() => useKyc(30));
    await waitFor(() => expect(result.current.data?.status).toBe('UNDER_REVIEW'));
    await new Promise((r) => setTimeout(r, 150));
    expect(fetchFn).toHaveBeenCalledTimes(2);
    unmount();
  });
});

describe('admin KYC tab', () => {
  const listed = adminSub({ verification_status: 'FLAGGED', findings: [{ code: 'DOB_MISMATCH', severity: 'flag', message: 'Date of birth differs from the profile.', admin_message: 'Document DOB 1991-05-01 vs profile 1990-05-01.' }] });

  function renderAdmin(extra = {}) {
    saveSession({ token: 'tok', user: { id: 9, role: 'admin', email: 'admin@example.com' } });
    const detail = { ...listed, ocr_text_preview: 'INCOME TAX DEPARTMENT\nXXXXXX234F' };
    const empty = reply(200, []);
    const calls = mockApi({
      'GET /catalog/admin/plans': empty,
      'GET /catalog/providers': empty,
      'GET /claims/admin/all': empty,
      'GET /policies/admin/all': empty,
      'GET /payments/admin/all': empty,
      'GET /auth/users': empty,
      'GET /documents': empty,
      'GET /auth/me': reply(200, { id: 9, role: 'admin' }),
      'GET /customers/kyc?status=OPEN': reply(200, [listed]),
      'GET /customers/kyc/11': reply(200, detail),
      ...extra,
    });
    renderWithProviders(<Admin />, { route: '/admin', path: '/admin' });
    return { calls };
  }

  it('loads only when opened, shows the queue and the detail with admin messages', async () => {
    const { calls } = renderAdmin();
    await screen.findByRole('tab', { name: 'KYC' });
    expect(calls.some((c) => c.key.includes('/customers/kyc'))).toBe(false);

    const u = user();
    await u.click(screen.getByRole('tab', { name: 'KYC' }));
    const row = (await screen.findByText('Asha Rao')).closest('tr');
    expect(within(row).getByText('Flagged')).toBeInTheDocument();
    expect(within(row).getByText('PAN card')).toBeInTheDocument();

    await u.click(within(row).getByRole('button', { name: /Review KYC for Asha Rao/ }));
    const dialog = await screen.findByRole('dialog');
    expect(await within(dialog).findByText(/Document DOB 1991-05-01 vs profile 1990-05-01/)).toBeInTheDocument();
    expect(within(dialog).getByText(/This submission needs attention/)).toBeInTheDocument();
    expect(within(dialog).getByText('ASHA RAO')).toBeInTheDocument();
    expect(within(dialog).getByText(/INCOME TAX DEPARTMENT/).tagName).toBe('PRE');
    expect(within(dialog).getByRole('button', { name: 'Verify' })).toBeEnabled();
  });

  it('requires a note to reject, then sends it', async () => {
    const { calls } = renderAdmin({
      'POST /customers/kyc/11/review': reply(200, { ...listed, review_decision: 'REJECTED', review_note: 'Date of birth does not match.' }),
    });
    const u = user();
    await u.click(await screen.findByRole('tab', { name: 'KYC' }));
    await u.click(await screen.findByRole('button', { name: /Review KYC for Asha Rao/ }));
    const dialog = await screen.findByRole('dialog');
    await u.click(await within(dialog).findByRole('button', { name: 'Reject' }));
    await u.click(within(dialog).getByRole('button', { name: 'Confirm rejection' }));
    expect(within(dialog).getByRole('alert')).toHaveTextContent('A note is required to reject a KYC submission.');
    expect(calls.some((c) => c.key === 'POST /customers/kyc/11/review')).toBe(false);

    await u.type(within(dialog).getByLabelText('Reason for rejecting'), 'Date of birth does not match.');
    await u.click(within(dialog).getByRole('button', { name: 'Confirm rejection' }));
    await waitFor(() => expect(calls.some((c) => c.key === 'POST /customers/kyc/11/review')).toBe(true));
    const post = calls.find((c) => c.key === 'POST /customers/kyc/11/review');
    expect(JSON.parse(post.opts.body)).toEqual({ decision: 'REJECTED', note: 'Date of birth does not match.' });
    expect(await within(dialog).findByText(/Decision: rejected/)).toBeInTheDocument();
    expect(within(dialog).queryByRole('button', { name: 'Verify' })).not.toBeInTheDocument();
  });

  it('verifies a submission', async () => {
    const { calls } = renderAdmin({
      'POST /customers/kyc/11/review': reply(200, { ...listed, review_decision: 'VERIFIED' }),
    });
    const u = user();
    await u.click(await screen.findByRole('tab', { name: 'KYC' }));
    await u.click(await screen.findByRole('button', { name: /Review KYC for Asha Rao/ }));
    const dialog = await screen.findByRole('dialog');
    await u.click(await within(dialog).findByRole('button', { name: 'Verify' }));
    await waitFor(() => expect(calls.some((c) => c.key === 'POST /customers/kyc/11/review')).toBe(true));
    expect(JSON.parse(calls.find((c) => c.key === 'POST /customers/kyc/11/review').opts.body)).toEqual({ decision: 'VERIFIED' });
    expect(await within(dialog).findByText(/Decision: verified/)).toBeInTheDocument();
  });
});
