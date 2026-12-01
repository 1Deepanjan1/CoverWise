// Fallback category list, shown before (or if) GET /catalog/categories loads.
// `name` must match the catalog-service names exactly; these are full display names,
// so render them as-is and never append "insurance" to them.
export const CATEGORIES = [
  { slug: 'health', name: 'Health Insurance', description: 'Cashless hospitalisation for you and your family.' },
  { slug: 'life', name: 'Term Life Insurance', description: 'Term cover that protects the people who depend on you.' },
  { slug: 'motor', name: 'Motor Insurance', description: 'Own-damage and third-party cover for your vehicle.' },
  { slug: 'travel', name: 'Travel Insurance', description: 'Medical, baggage and trip cover for every journey.' },
];
