# Frontend skills — CoverWise (React + Vite + CSS)

Read `AGENT.md` and `ARCHITECTURE.md` first. These rules apply to everything in `frontend/`.

## 1. Component architecture
- `src/pages/` — one component per route (Landing, Login, Register, Plans, Compare, Quote, Checkout, Dashboard, Claims, Notifications, Admin, Profile).
- `src/components/` — reusable, presentational pieces; no direct API calls inside them.
- `src/api/client.js` — the **only** place that calls `fetch`; one function per endpoint.
- `src/context/` — `AuthContext` (session) and `CompareContext` (selected plan ids).
- Pages own data loading; pass data down via props. Keep components < ~150 lines; extract when larger.

## 2. Reusable UI components
`Button`, `Card`, `Badge`/`StatusBadge`, `FormField` (label + input + error), `Spinner`/`Loading`, `EmptyState`, `ErrorMessage`, `PlanCard`, `ProtectedRoute`, `Navbar`, `NotificationBell`. Use them instead of ad-hoc markup.

## 3. Visual design (modern insurance marketplace)
- Original **CoverWise** identity — do not copy any real brand's logo, colours, or assets.
- Design tokens in `src/styles/tokens.css` (`--color-primary` deep blue, `--color-accent` teal/green for trust, neutral greys, 8-px spacing scale, radius 12px, soft shadows).
- Clean hero with category tiles, trust strip (fictional stats), card-based plan listing with premium prominently shown ("₹X/year"), clear CTAs, comparison table with highlighted best values.
- Use system font stack or Inter-like fallback; no external fonts/CDNs required.

## 4. Responsive layouts
Mobile-first CSS; grid/flex; breakpoints 640/960/1200px. Tables become horizontally scrollable containers on small screens (not the page). Navbar collapses to a menu button < 960px.

## 5. State management
React state + context only (no Redux/Zustand). Server data fetched per page with a small `useAsync` hook; selected compare plans persisted in `sessionStorage`.

## 6. API Gateway integration
- Base URL `import.meta.env.VITE_API_URL` (default `http://localhost:8000/api`). Never call services directly.
- `client.js` adds `Authorization: Bearer <token>`, `Content-Type: application/json`, parses the error envelope `{error:{code,message}}` into an `ApiError` with `status`, `code`, `message`.
- Payments send an `Idempotency-Key` generated once per checkout attempt (`crypto.randomUUID()`), reused on retry.

## 7. Authentication handling
- Token + user stored in `sessionStorage` (cleared when the tab closes) — never `localStorage`, never cookies set by JS.
- On 401 from any call: clear the session and redirect to `/login?next=<path>`.
- `ProtectedRoute` guards customer pages; `role === 'admin'` guards `/admin`. UI hiding is convenience only — the backend enforces authorization.

## 8. Form validation
Validate on submit (and on blur for touched fields): required fields, email format, password ≥ 8 chars with a letter and a digit, numeric ranges (age 18–80 etc.), dates not in future. Show inline, accessible error text linked via `aria-describedby`. Also display server validation messages.

## 9. Loading, empty and error states
Every data view handles all three: `Loading` spinner with text, `EmptyState` with a helpful CTA, `ErrorMessage` with retry. Disable submit buttons while pending to avoid double submits.

## 10. Accessibility
Semantic HTML (`header/nav/main/section`), every input has a `<label>`, visible focus styles, colour contrast ≥ 4.5:1, `aria-live="polite"` for async status/toasts, buttons are `<button>`, images/icons have text alternatives or `aria-hidden`.

## 11. Frontend testing
Vitest + Testing Library in `src/test/` or `*.test.jsx`: render components, assert accessible roles/text, simulate input with user-event, mock `fetch` for the API client. Run `npm test` (CI mode `vitest run`). ESLint must pass (`npm run lint`).

## 12. Secure handling of customer information
- Never log tokens, passwords, card data or profile PII to the console.
- Card number/CVV live only in component state during checkout and are cleared after submission; never persisted.
- Mask card numbers in UI (show last 4). Escape all rendered text (React default — never use `dangerouslySetInnerHTML`).
- Use fictional demo data only.
