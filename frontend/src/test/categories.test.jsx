import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { CompareProvider } from '../context/CompareContext.jsx';
import Landing from '../pages/Landing.jsx';
import { CATEGORIES } from '../utils/categories.js';

vi.mock('../api/client.js', () => ({
  getCategories: vi.fn(),
  getPlans: vi.fn(),
}));

const { getCategories, getPlans } = await import('../api/client.js');

const EXPECTED = ['Health Insurance', 'Term Life Insurance', 'Motor Insurance', 'Travel Insurance'];

function renderLanding() {
  return render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <CompareProvider>
        <Landing />
      </CompareProvider>
    </MemoryRouter>,
  );
}

describe('category headings', () => {
  beforeEach(() => {
    getPlans.mockResolvedValue([]);
  });

  it('shows API category names without repeating "insurance"', async () => {
    getCategories.mockResolvedValue(
      CATEGORIES.map((c, i) => ({ ...c, id: i + 1, icon: 'shield', plan_count: 4 })),
    );
    renderLanding();
    for (const name of EXPECTED) {
      expect(await screen.findByRole('heading', { level: 3, name })).toBeInTheDocument();
    }
    expect(screen.queryByText(/insurance insurance/i)).not.toBeInTheDocument();
  });

  it('fallback categories use the same full names', async () => {
    getCategories.mockRejectedValue(new Error('offline'));
    renderLanding();
    for (const name of EXPECTED) {
      expect(await screen.findByRole('heading', { level: 3, name })).toBeInTheDocument();
    }
    expect(screen.queryByText(/insurance insurance/i)).not.toBeInTheDocument();
  });
});
