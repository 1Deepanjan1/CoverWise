import { render, renderHook, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, downloadClaimDocument, reviewClaimDocument, uploadClaimDocument } from '../api/client.js';
import { clearSession, saveSession } from '../api/session.js';
import AdminDocumentItem from '../components/admin/AdminDocumentItem.jsx';
import ClaimReview from '../components/admin/ClaimReview.jsx';
import ClaimDocumentList from '../components/claims/ClaimDocumentList.jsx';
import ClaimDocumentUploader from '../components/claims/ClaimDocumentUploader.jsx';
import StatusBadge from '../components/StatusBadge.jsx';
import { useClaimDocuments } from '../hooks/useClaimDocuments.js';
import Claims from '../pages/Claims.jsx';
import { renderWithProviders } from './renderWithProviders.jsx';

const user = () => userEvent.setup({ applyAccept: false });
const pdf = (name = 'bill.pdf') => new File(['%PDF-1.4 test'], name, { type: 'application/pdf' });
const reply = (status, body) => ({
  ok: status < 300,
  status,
  text: () => Promise.resolve(body == null ? '' : JSON.stringify(body)),
  json: () => Promise.resolve(body),
  blob: () => Promise.resolve(new Blob(['file'])),
});

function makeDoc(overrides = {}) {
  return {
    id: 1,
    claim_id: 7,
    doc_type: 'invoice',
    filename: 'invoice.pdf',
    content_type: 'application/pdf',
    size_bytes: 20480,
    verification_status: 'CHECKS_PASSED',
    extracted: null,
    findings: [],
    checked_at: '2026-11-30T10:00:00Z',
    review_decision: null,
    review_note: null,
    reviewed_at: null,
    created_at: '2026-11-30T09:59:00Z',
    ...overrides,
  };
}
const SUMMARY = { overall: 'CHECKS_PASSED', documents: 1, billed_total: 5000, amount_claimed: 5000, notes: [], disclaimer: 'Automated checks are not proof of authenticity.' };

afterEach(() => {
  clearSession();
});

describe('claim document upload (client-side checks)', () => {
  it('rejects a .exe and an oversize file without uploading', async () => {
    const onUpload = vi.fn();
    render(<ClaimDocumentUploader remaining={5} onUpload={onUpload} />);
    const input = screen.getByLabelText('Add documents');
    await user().upload(input, new File(['MZ'], 'virus.exe', { type: 'application/octet-stream' }));
    expect(screen.getByRole('alert')).toHaveTextContent('virus.exe: only PDF, JPG, JPEG and PNG files are accepted.');

    const big = pdf('huge.pdf');
    Object.defineProperty(big, 'size', { value: 6 * 1024 * 1024 });
    await user().upload(input, big);
    expect(screen.getByRole('alert')).toHaveTextContent('huge.pdf: files are limited to 5 MB.');
    expect(input).toHaveAttribute('aria-invalid', 'true');
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Upload files' })).toBeDisabled();
    expect(onUpload).not.toHaveBeenCalled();
  });

  it('limits the selection to the remaining slots', async () => {
    render(<ClaimDocumentUploader remaining={1} onUpload={vi.fn()} />);
    await user().upload(screen.getByLabelText('Add documents'), [pdf('a.pdf'), pdf('b.pdf')]);
    expect(screen.getByText('a.pdf')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('b.pdf: you can attach up to 1 files in total.');
  });

  it('uploads files one by one and keeps failed files for a retry', async () => {
    const onUpload = vi.fn()
      .mockResolvedValueOnce(makeDoc())
      .mockRejectedValueOnce(new ApiError({ status: 409, code: 'CONFLICT', message: 'This file is already attached to the claim' }));
    const onFinished = vi.fn();
    render(<ClaimDocumentUploader remaining={5} onUpload={onUpload} onFinished={onFinished} />);
    const u = user();
    await u.upload(screen.getByLabelText('Add documents'), [pdf('bill.pdf'), pdf('copy.pdf')]);
    await u.selectOptions(screen.getByLabelText('Document type for bill.pdf'), 'hospital_bill');
    await u.click(screen.getByRole('button', { name: 'Upload 2 files' }));

    const status = await screen.findByRole('list', { name: 'Document upload status' });
    await waitFor(() => expect(onFinished).toHaveBeenCalled());
    expect(onUpload).toHaveBeenNthCalledWith(1, expect.objectContaining({ name: 'bill.pdf' }), 'hospital_bill');
    expect(onUpload).toHaveBeenNthCalledWith(2, expect.objectContaining({ name: 'copy.pdf' }), 'invoice');
    expect(status).toHaveAttribute('aria-live', 'polite');
    expect(within(status).getByText('Uploaded')).toBeInTheDocument();
    expect(within(status).getByText(/This file is already attached/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Upload 1 file' })).toBeInTheDocument(); // copy.pdf still selected
  });
});

describe('claim document API helpers', () => {
  it('uploadClaimDocument posts multipart FormData with the auth header', async () => {
    saveSession({ token: 'tok', user: { id: 1, role: 'customer' } });
    const fetchFn = vi.fn().mockResolvedValue(reply(201, makeDoc({ verification_status: 'PENDING' })));
    vi.stubGlobal('fetch', fetchFn);
    const doc = await uploadClaimDocument(7, pdf(), 'hospital_bill');
    expect(doc.verification_status).toBe('PENDING');
    const [url, opts] = fetchFn.mock.calls[0];
    expect(url).toMatch(/\/claims\/7\/documents$/);
    expect(opts.method).toBe('POST');
    expect(opts.body).toBeInstanceOf(FormData);
    expect(opts.body.get('doc_type')).toBe('hospital_bill');
    expect(opts.body.get('file').name).toBe('bill.pdf');
    expect(opts.headers.Authorization).toBe('Bearer tok');
    expect(opts.headers['Content-Type']).toBeUndefined(); // the browser sets the multipart boundary
  });

  it('surfaces the server error envelope (e.g. 413)', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(reply(413, { error: { code: 'PAYLOAD_TOO_LARGE', message: 'Files are limited to 5 MB' } })));
    await expect(uploadClaimDocument(7, pdf())).rejects.toMatchObject({ status: 413, message: 'Files are limited to 5 MB' });
  });

  it('reviewClaimDocument sends the decision and note', async () => {
    const fetchFn = vi.fn().mockResolvedValue(reply(200, makeDoc({ review_decision: 'REJECTED' })));
    vi.stubGlobal('fetch', fetchFn);
    await reviewClaimDocument(7, 1, 'REJECTED', 'Illegible copy');
    const [url, opts] = fetchFn.mock.calls[0];
    expect(url).toMatch(/\/claims\/7\/documents\/1\/review$/);
    expect(JSON.parse(opts.body)).toEqual({ decision: 'REJECTED', note: 'Illegible copy' });
  });

  it('downloadClaimDocument saves the blob under the original filename', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(reply(200, null)));
    const createObjectURL = vi.fn(() => 'blob:doc');
    const original = { create: URL.createObjectURL, revoke: URL.revokeObjectURL };
    URL.createObjectURL = createObjectURL; // not implemented by jsdom
    URL.revokeObjectURL = vi.fn();
    let downloaded = '';
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function click() {
      downloaded = this.download;
    });
    try {
      await downloadClaimDocument(7, makeDoc({ filename: 'scan.png' }));
    } finally {
      URL.createObjectURL = original.create;
      URL.revokeObjectURL = original.revoke;
    }
    expect(createObjectURL).toHaveBeenCalled();
    expect(downloaded).toBe('scan.png');
  });
});

describe('customer document list', () => {
  it('shows verification statuses, decisions and plain-language findings', () => {
    const docs = [
      makeDoc({ id: 1, filename: 'ok.pdf' }),
      makeDoc({ id: 2, filename: 'odd.pdf', verification_status: 'FLAGGED', findings: [{ code: 'NAME_MISMATCH', severity: 'flag', message: 'The name on the bill does not match the policyholder.' }] }),
      makeDoc({ id: 3, filename: 'new.png', verification_status: 'PENDING' }),
      makeDoc({ id: 4, filename: 'blurry.jpg', verification_status: 'MANUAL_REVIEW', review_decision: 'REJECTED', review_note: 'Please upload a clearer copy.' }),
    ];
    render(<ClaimDocumentList documents={docs} summary={SUMMARY} onDownload={vi.fn()} />);
    expect(screen.getByText('Checks passed')).toBeInTheDocument();
    expect(screen.getByText('Flagged')).toBeInTheDocument();
    expect(screen.getByText('Checking…')).toBeInTheDocument();
    expect(screen.getByText('Manual review')).toBeInTheDocument();
    expect(screen.getByText('Rejected')).toBeInTheDocument();
    expect(screen.getByText('The name on the bill does not match the policyholder.')).toBeInTheDocument();
    expect(screen.getByText(/Please upload a clearer copy/)).toBeInTheDocument();
    expect(screen.getByText(SUMMARY.disclaimer)).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /^Download / })).toHaveLength(4);
  });

  it('shows the empty state', () => {
    render(<ClaimDocumentList documents={[]} summary={{ ...SUMMARY, overall: 'NO_DOCUMENTS' }} onDownload={vi.fn()} />);
    expect(screen.getByText('No documents yet')).toBeInTheDocument();
  });

  it('StatusBadge labels document statuses with the right tone', () => {
    const { container } = render(<StatusBadge status="FLAGGED" />);
    expect(container.firstChild).toHaveClass('badge-danger');
    expect(container.firstChild).toHaveTextContent('Flagged');
  });
});

describe('admin document review', () => {
  it('marks a document verified', async () => {
    const onReview = vi.fn().mockResolvedValue();
    const doc = makeDoc({ extracted: { name: 'Asha Rao', invoice_number: 'INV-1', date: '2026-11-20', amount: 4500.5, provider: 'City Hospital' } });
    render(<ul><AdminDocumentItem doc={doc} onReview={onReview} onRecheck={vi.fn()} onDownload={vi.fn()} /></ul>);
    expect(screen.getByText('₹4,500.50')).toBeInTheDocument();
    expect(screen.getByText('City Hospital')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Mark verified' }));
    expect(onReview).toHaveBeenCalledWith(doc, 'VERIFIED');
  });

  it('requires a note to reject and shows OCR text as plain text', async () => {
    const onReview = vi.fn().mockResolvedValue();
    const doc = makeDoc({
      verification_status: 'FLAGGED',
      findings: [{ code: 'AMOUNT', severity: 'review', message: 'Amount differs from the claim.' }],
      ocr_text_preview: '<b>INVOICE</b> total 4500',
      ocr_engine: 'tesseract',
    });
    render(<ul><AdminDocumentItem doc={doc} onReview={onReview} onRecheck={vi.fn()} onDownload={vi.fn()} /></ul>);
    expect(screen.getByText('Review')).toHaveClass('finding-tag');
    expect(screen.getByText('<b>INVOICE</b> total 4500').tagName).toBe('PRE');

    await userEvent.click(screen.getByRole('button', { name: 'Reject document' }));
    await userEvent.click(screen.getByRole('button', { name: 'Confirm rejection' }));
    expect(screen.getByRole('alert')).toHaveTextContent('A note is required to reject a document.');
    expect(onReview).not.toHaveBeenCalled();

    await userEvent.type(screen.getByLabelText(/Reason for rejecting/), 'Totals were altered');
    await userEvent.click(screen.getByRole('button', { name: 'Confirm rejection' }));
    expect(onReview).toHaveBeenCalledWith(doc, 'REJECTED', 'Totals were altered');
  });

  it('warns about documents needing attention without blocking the decision', () => {
    const claim = { id: 7, claim_number: 'CLM-7', status: 'UNDER_REVIEW', plan_name: 'Family Shield Plus', policy_number: 'POL-1', claim_type: 'hospitalization', incident_date: '2026-11-20', amount_claimed: 5000, description: 'Hospital stay', events: [] };
    const documents = { data: { documents: [makeDoc({ verification_status: 'FLAGGED' })], summary: { ...SUMMARY, overall: 'FLAGGED' } }, loading: false, error: null };
    const actions = { review: vi.fn(), recheck: vi.fn(), download: vi.fn() };
    render(<ClaimReview claim={claim} onReview={vi.fn()} onClose={vi.fn()} documents={documents} documentActions={actions} />);
    expect(screen.getByText(/Some documents need attention/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Reject' })).toBeEnabled();
  });
});

describe('document status polling', () => {
  it('polls while a document is PENDING and stops once checks finish', async () => {
    const fetchFn = vi.fn()
      .mockResolvedValueOnce(reply(200, { documents: [makeDoc({ verification_status: 'PENDING' })], summary: { ...SUMMARY, overall: 'PENDING' } }))
      .mockResolvedValue(reply(200, { documents: [makeDoc()], summary: SUMMARY }));
    vi.stubGlobal('fetch', fetchFn);
    const { result, unmount } = renderHook(() => useClaimDocuments(7, 30));
    await waitFor(() => expect(result.current.data?.documents[0].verification_status).toBe('CHECKS_PASSED'));
    await new Promise((r) => setTimeout(r, 150));
    expect(fetchFn).toHaveBeenCalledTimes(2);
    unmount();
  });

  it('does not fetch without a claim id', async () => {
    const fetchFn = vi.fn();
    vi.stubGlobal('fetch', fetchFn);
    const { result } = renderHook(() => useClaimDocuments(null, 30));
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(fetchFn).not.toHaveBeenCalled();
  });
});

describe('Claims page: submit with documents', () => {
  it('creates the claim first, then uploads files and reports failures with a retry link', async () => {
    saveSession({ token: 'tok', user: { id: 1, role: 'customer', email: 'demo@example.com' } });
    const policy = { id: 3, status: 'ACTIVE', policy_number: 'POL-3', plan_name: 'Family Shield Plus', sum_insured: 500000, start_date: '2026-01-01' };
    const claim = { id: 7, claim_number: 'CLM-7', status: 'SUBMITTED', plan_name: 'Family Shield Plus', policy_number: 'POL-3', claim_type: 'hospitalization', incident_date: '2026-11-20', amount_claimed: 5000, events: [] };
    let uploads = 0;
    const calls = [];
    vi.stubGlobal('fetch', vi.fn((url, opts = {}) => {
      const path = url.replace(/^.*\/api/, '');
      calls.push(`${opts.method || 'GET'} ${path}`);
      if (path === '/policies') return Promise.resolve(reply(200, [policy]));
      if (path === '/claims' && opts.method === 'POST') return Promise.resolve(reply(201, claim));
      if (path === '/claims') return Promise.resolve(reply(200, []));
      if (path === '/claims/7/documents') {
        uploads += 1;
        return Promise.resolve(uploads === 1
          ? reply(201, makeDoc({ verification_status: 'PENDING' }))
          : reply(400, { error: { code: 'VALIDATION_ERROR', message: 'The file appears to be damaged.' } }));
      }
      if (path === '/auth/me') return Promise.resolve(reply(200, { id: 1, role: 'customer' }));
      return Promise.resolve(reply(404, null));
    }));

    renderWithProviders(<Claims />, { route: '/claims', path: '/claims' });
    const u = user();
    await u.selectOptions(await screen.findByLabelText('Claim type'), 'hospitalization');
    await u.type(screen.getByLabelText('Incident date'), '2026-11-20');
    await u.type(screen.getByLabelText('Amount claimed (₹)'), '5000');
    await u.type(screen.getByLabelText('What happened?'), 'Admitted to hospital for two days.');
    await u.upload(screen.getByLabelText('Supporting documents (optional)'), [pdf('bill.pdf'), pdf('broken.pdf')]);
    await u.click(screen.getByRole('button', { name: 'Submit claim' }));

    expect(await screen.findByText(/Claim CLM-7 submitted/)).toBeInTheDocument();
    expect(await screen.findByText(/The file appears to be damaged/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'open the claim to try again' })).toHaveAttribute('href', '/claims/7');
    const posts = calls.filter((c) => c.startsWith('POST'));
    expect(posts).toEqual(['POST /claims', 'POST /claims/7/documents', 'POST /claims/7/documents']);
  });
});
