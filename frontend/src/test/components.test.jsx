import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import CompareTable from '../components/CompareTable.jsx';
import PlanCard from '../components/PlanCard.jsx';
import StatusBadge, { statusTone } from '../components/StatusBadge.jsx';
import { formatCover, formatCurrency, humanize } from '../utils/format.js';
import { makePlan } from './fixtures.js';

const inRouter = (ui) => render(<MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>{ui}</MemoryRouter>);

describe('formatCurrency', () => {
  it('formats INR with Indian digit grouping', () => {
    expect(formatCurrency(1500000)).toBe('₹15,00,000');
    expect(formatCurrency(12500)).toBe('₹12,500');
    expect(formatCurrency(999.5, { precise: true })).toBe('₹999.50');
  });
  it('handles missing values', () => {
    expect(formatCurrency(null)).toBe('—');
    expect(formatCurrency('abc')).toBe('—');
  });
  it('formatCover uses lakh / crore shorthand', () => {
    expect(formatCover(500000)).toBe('₹5 L');
    expect(formatCover(10000000)).toBe('₹1 Cr');
    expect(humanize('UNDER_REVIEW')).toBe('Under review');
  });
});

describe('StatusBadge', () => {
  it('renders a human label with the right tone', () => {
    const { container } = render(<StatusBadge status="PENDING_PAYMENT" />);
    expect(screen.getByText('Pending payment')).toBeInTheDocument();
    expect(container.firstChild).toHaveClass('badge-warning');
  });
  it('maps statuses to tones', () => {
    expect(statusTone('ACTIVE')).toBe('success');
    expect(statusTone('REJECTED')).toBe('danger');
    expect(statusTone('FAILED')).toBe('danger');
    expect(statusTone('SUBMITTED')).toBe('info');
    expect(statusTone('whatever')).toBe('neutral');
  });
});

describe('PlanCard', () => {
  it('shows the premium per year, provider and quote link', () => {
    inRouter(<PlanCard plan={makePlan()} />);
    expect(screen.getByRole('heading', { name: 'Family Shield Plus' })).toBeInTheDocument();
    expect(screen.getByText('Aster Mutual')).toBeInTheDocument();
    expect(screen.getByLabelText('Premium ₹12,500 per year')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /get quote/i })).toHaveAttribute('href', '/quote/1');
    expect(screen.getByText('Popular')).toBeInTheDocument();
  });

  it('toggles compare via the checkbox', async () => {
    const onToggle = vi.fn();
    const plan = makePlan();
    inRouter(<PlanCard plan={plan} onToggleCompare={onToggle} />);
    const box = screen.getByRole('checkbox', { name: /add to compare/i });
    expect(box).not.toBeChecked();
    await userEvent.click(box);
    expect(onToggle).toHaveBeenCalledWith(plan);
  });

  it('disables adding when the compare list is full', () => {
    inRouter(<PlanCard plan={makePlan()} compareDisabled onToggleCompare={() => {}} />);
    expect(screen.getByRole('checkbox', { name: /add to compare/i })).toBeDisabled();
  });
});

describe('CompareTable', () => {
  it('highlights the best values from the API highlights', () => {
    const a = makePlan({ id: 1, name: 'Plan A', base_premium: 9000, sum_insured: 500000 });
    const b = makePlan({
      id: 2,
      name: 'Plan B',
      base_premium: 15000,
      sum_insured: 2000000,
      provider: { id: 11, name: 'Beacon Life', slug: 'beacon', rating: 4.8, claim_settlement_ratio: 99.1 },
    });
    inRouter(<CompareTable plans={[a, b]} highlights={{ lowest_premium: 1, highest_cover: 2, best_claim_ratio: 2, best_rating: 2 }} />);

    const premiumCell = screen.getByTestId('best-lowest_premium');
    expect(premiumCell).toHaveClass('best');
    expect(premiumCell).toHaveTextContent('₹9,000');
    expect(screen.getByTestId('best-highest_cover')).toHaveTextContent('₹20 L');
    expect(screen.getByTestId('best-best_claim_ratio')).toHaveTextContent('99.1%');

    const premiumRow = screen.getByRole('row', { name: /annual premium/i });
    const cells = within(premiumRow).getAllByRole('cell');
    expect(cells[0]).toHaveClass('best');
    expect(cells[1]).not.toHaveClass('best');
    expect(screen.getAllByText('Best')).toHaveLength(4);
  });
});
