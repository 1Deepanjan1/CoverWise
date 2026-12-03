import { screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from './renderWithProviders.jsx';

vi.mock('../api/client.js', async (importOriginal) => {
  const actual = await importOriginal();
  const empty = () => Promise.resolve([]);
  return {
    ...actual,
    adminListPlans: vi.fn(empty),
    getProviders: vi.fn(empty),
    adminListClaims: vi.fn(empty),
    adminListPolicies: vi.fn(empty),
    adminListPayments: vi.fn(empty),
    listUsers: vi.fn(empty),
    listDocuments: vi.fn(empty),
  };
});

// Admin builds its tab list when the module loads, so each case re-imports it after setting the flag.
async function renderAdmin() {
  vi.resetModules();
  const client = await import('../api/client.js');
  const { default: Admin } = await import('../pages/Admin.jsx');
  renderWithProviders(<Admin />);
  await waitFor(() => expect(client.adminListPlans).toHaveBeenCalled());
  return client;
}

describe('AI feature switch', () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.clearAllMocks();
  });

  it('is on unless VITE_ENABLE_AI_FEATURES is "false"', async () => {
    const { aiFeaturesEnabled } = await import('../utils/features.js');
    vi.stubEnv('VITE_ENABLE_AI_FEATURES', 'false');
    expect(aiFeaturesEnabled()).toBe(false);
    vi.stubEnv('VITE_ENABLE_AI_FEATURES', 'true');
    expect(aiFeaturesEnabled()).toBe(true);
  });

  it('hides the Knowledge base tab and skips the documents request when off', async () => {
    vi.stubEnv('VITE_ENABLE_AI_FEATURES', 'false');
    const client = await renderAdmin();
    expect(screen.getByRole('tab', { name: 'Claims review' })).toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: 'Knowledge base' })).not.toBeInTheDocument();
    expect(client.listDocuments).not.toHaveBeenCalled();
  });

  it('shows the Knowledge base tab when on', async () => {
    vi.stubEnv('VITE_ENABLE_AI_FEATURES', 'true');
    const client = await renderAdmin();
    expect(screen.getByRole('tab', { name: 'Knowledge base' })).toBeInTheDocument();
    expect(client.listDocuments).toHaveBeenCalled();
  });
});
