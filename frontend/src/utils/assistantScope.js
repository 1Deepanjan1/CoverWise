import { matchPath } from 'react-router-dom';

const CATEGORIES = ['health', 'life', 'motor', 'travel'];

/** Works out which documents the assistant should search from the current page. */
export function scopeFromLocation(pathname, search) {
  const plan = matchPath('/plans/:id', pathname) || matchPath('/quote/:id', pathname);
  if (plan && /^\d+$/.test(plan.params.id)) {
    return { scope: { plan_id: Number(plan.params.id) }, label: 'Answers from this plan’s documents and CoverWise guides' };
  }
  const category = new URLSearchParams(search).get('category');
  if (pathname === '/plans' && CATEGORIES.includes(category)) {
    return { scope: { category }, label: `Answers from ${category} insurance documents` };
  }
  return { scope: {}, label: 'Answers from CoverWise policy documents' };
}
