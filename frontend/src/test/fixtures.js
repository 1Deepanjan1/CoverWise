export function makePlan(overrides = {}) {
  return {
    id: 1,
    name: 'Family Shield Plus',
    slug: 'family-shield-plus',
    category: { slug: 'health', name: 'Health Insurance' },
    provider: { id: 10, name: 'Aster Mutual', slug: 'aster-mutual', rating: 4.5, claim_settlement_ratio: 97.4 },
    base_premium: 12500,
    sum_insured: 1000000,
    term_years: 1,
    coverage_summary: 'Comprehensive family floater cover.',
    benefits: ['Cashless hospitals', 'No room rent cap', 'Free health check-up'],
    exclusions: ['Cosmetic surgery'],
    features: { waiting_period_months: 24, ambulance_cover: true },
    min_age: 18,
    max_age: 65,
    is_popular: true,
    is_active: true,
    ...overrides,
  };
}
