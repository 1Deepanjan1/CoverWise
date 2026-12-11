# CoverWise — Architecture

CoverWise is a fictional, Policybazaar-inspired insurance marketplace built as a learning/demo MVP. All brands, providers, plans, customers and payments are **fictional and simulated**.

---

## 1. Objectives and scope

**Objective:** let a customer discover, compare, quote, buy and claim against insurance plans from multiple (fictional) providers, while an administrator manages the catalog and reviews claims — implemented as 8 independently deployable FastAPI microservices behind an API Gateway, with a React frontend.

**In scope (MVP):** registration/login (JWT), profile, categories (health, life, motor, travel), multi-provider plans, side-by-side comparison, premium quotes, purchase with simulated payment, policy activation/renewal/cancellation, claim submission and tracking, in-app notifications, admin dashboard (plans CRUD, claims review, overview).

**Out of scope:** real payment gateways, real insurer integrations, email/SMS, document uploads, refresh tokens, multi-tenant admin, cloud deployment.

## 2. Requirements

### 2.1 Functional requirements & acceptance criteria

| # | Feature | Acceptance criteria (MVP) |
|---|---|---|
| F1 | Registration & login | Register with email + strong password (≥8 chars, letter + digit) + name → 201; duplicate email → 409; login returns JWT with `exp`; wrong credentials → 401 with generic message. |
| F2 | Profile management | Customer can read/update own profile (phone, DOB, gender, address, city, state, pincode); can't read others; admin can list customers. |
| F3 | Browse categories | 4 categories returned publicly with description and plan counts. |
| F4 | View plans | Plans filterable by category/provider/premium range and sortable; plan detail shows provider, premium, sum insured, coverage, benefits, exclusions, features. |
| F5 | Compare plans | 2–3 plans compared side-by-side; response highlights lowest premium, highest cover, best claim settlement ratio. |
| F6 | Quotes | Logged-in customer submits risk inputs (age, sum insured, term, category-specific fields) → quote with premium breakdown, tax and 7-day validity; only owner can view. |
| F7 | Purchase & manage policies | Policy created from a valid, unused, owned quote in `PENDING_PAYMENT`; same quote can't create two policies; list/detail of own policies; cancel pending; renew active/expired. |
| F8 | Simulated payment | Pay with test card; amount comes from the policy (server side); `Idempotency-Key` replay returns the original payment; a policy can have only one successful payment; declined test card recorded as `FAILED`; success activates policy; activation failure is recoverable without re-charging. |
| F9 | Claims | Claim only on own `ACTIVE` policy, amount ≤ sum insured, incident date within policy term and not in future; status timeline visible to customer. |
| F10 | Notifications | Generated for registration, policy creation, payment success/failure, policy activation, every claim status change; list, unread count, mark read. |
| F11 | Admin dashboard | Admin-only: create/update/deactivate plans, view all policies/payments/claims, move claims `SUBMITTED → UNDER_REVIEW → APPROVED/REJECTED` with remarks. |

### 2.2 Non-functional requirements
- **Security:** Argon2id password hashing, JWT (HS256) with expiry, RBAC (`customer`, `admin`), ownership checks, input validation, ORM-only DB access, restricted CORS, no secrets in code/logs/errors.
- **Reliability:** idempotent payments & policy creation; health checks on every service; downstream failures mapped to 502/503 without leaking internals.
- **Maintainability:** identical layout in each service, small shared library, Ruff + ESLint, beginner-friendly code.
- **Observability:** JSON structured logs with `request_id` propagated by the gateway (`X-Request-ID`).
- **Performance (local):** p95 < 500 ms for catalog reads on a laptop; HTTP timeouts 5 s for service-to-service calls.
- **Portability:** runs natively on Windows (PowerShell) with SQLite; same code runs on PostgreSQL via Docker Compose.
- **Usability/Accessibility:** responsive (≥360 px), keyboard-navigable, labelled forms, WCAG AA contrast.

## 3. High-level architecture

```mermaid
flowchart LR
    U[Browser<br/>React + Vite :5173] -->|REST /api/*<br/>Bearer JWT| G[API Gateway :8000<br/>CORS · JWT check · routing · request-id]
    G --> A[auth-service :8001]
    G --> C[customer-service :8002]
    G --> K[catalog-service :8003]
    G --> Q[quote-service :8004]
    G --> P[policy-service :8005]
    G --> PY[payment-service :8006]
    G --> CL[claims-service :8007]
    G --> N[notification-service :8008]

    A -.internal.-> C
    A -.internal.-> N
    Q -.-> K
    P -.internal.-> Q
    P -.internal.-> N
    PY -.internal.-> P
    PY -.internal.-> N
    CL -.internal.-> P
    CL -.internal.-> N

    A --- DA[(auth DB)]
    C --- DC[(customer DB)]
    K --- DK[(catalog DB)]
    Q --- DQ[(quote DB)]
    P --- DP[(policy DB)]
    PY --- DPY[(payment DB)]
    CL --- DCL[(claims DB)]
    N --- DN[(notification DB)]
```

Solid arrows = public traffic through the gateway. Dotted = synchronous service-to-service REST (`/internal/*`, protected by `X-Internal-Token`, never exposed by the gateway).

## 4. Microservice responsibilities and boundaries

| Service | Port | Owns | Responsibilities | Does NOT |
|---|---|---|---|---|
| api-gateway | 8000 | — (stateless) | Single entry point, CORS, JWT pre-validation, path routing `/api/<svc>/…`, blocks `/internal`, request-id, aggregated health | Contain business logic or DB |
| auth-service | 8001 | users | Register, login, JWT issue, `/auth/me`, roles, seed admin/demo users | Store profile details |
| customer-service | 8002 | customers | Profile CRUD for own record, admin listing | Authenticate users |
| catalog-service | 8003 | providers, categories, plans | Public catalog reads, admin plan CRUD, seed data | Price per customer |
| quote-service | 8004 | quotes | Premium engine, quote lifecycle, plan comparison | Create policies |
| policy-service | 8005 | policies | Purchase from quote, activation, renewal, cancellation | Take payments |
| payment-service | 8006 | payments | Simulated card payments, idempotency, history, activation retry | Change policy data directly |
| claims-service | 8007 | claims, claim_events, claim_documents (+ document files) | Claim submission, tracking, supporting documents with automatic checks (local OCR), admin review | Pay claims out; decide claims automatically |
| notification-service | 8008 | notifications | Store/list/mark-read notifications | Send email/SMS |

## 5. Technology stack and justification

| Layer | Choice | Why |
|---|---|---|
| Frontend | React 18, Vite, React Router, plain CSS (design tokens) | Required; fast dev server; no CSS framework lock-in |
| Backend | Python 3.12, FastAPI, Uvicorn | Required; async-capable, automatic OpenAPI/Swagger |
| ORM / validation | SQLAlchemy 2, Pydantic v2 | Parameterized queries (no SQL injection), DB-agnostic (SQLite ↔ PostgreSQL) |
| Database | **Native run: SQLite, one file per service** (`data/<service>.db`). **Containers: PostgreSQL 16** with one database + one restricted user per service | Host has no virtualization and no PG admin credentials; SQLite keeps per-service data ownership with zero setup |
| Auth | PyJWT (HS256), pwdlib Argon2id | Modern, maintained, memory-hard hashing |
| Service calls | httpx (sync, 5 s timeout) | Simple REST |
| Containers | Docker, Docker Compose (kept for future) | Required deliverable; not runnable on this host |
| Tests | Pytest (+ FastAPI TestClient), Vitest + Testing Library | Required |
| Quality | Ruff, ESLint | Required |
| Docs | Swagger UI at `/docs`, OpenAPI at `/openapi.json` per service | Built into FastAPI |

### Deployment note — native execution
Docker Desktop cannot start on the development host ("Virtualization support not detected") and no PostgreSQL admin credentials are available. Therefore local execution uses **Uvicorn processes + eight separate SQLite databases**. Each database file is opened only by its owning service, which preserves the database-per-service rule. Switching to PostgreSQL only requires setting `<SERVICE>_DATABASE_URL` (done automatically by `docker-compose.yml`).

## 6. Database schema and ownership

All tables have `id INTEGER PK` and `created_at TIMESTAMP`. Cross-service references (e.g. `user_id`, `plan_id`, `policy_id`) are **logical IDs only — no cross-database foreign keys**. Denormalized snapshots (e.g. `plan_name`) are stored so a service can render data without calling others.

| DB (native file / PG database) | Table | Key columns |
|---|---|---|
| auth (`data/auth.db` / `coverwise_auth`) | users | email UNIQUE, password_hash, full_name, role (`customer`/`admin`), is_active |
| customer (`customer.db` / `coverwise_customer`) | customers | user_id UNIQUE, full_name, email, phone, date_of_birth, gender, address, city, state, pincode, updated_at |
| catalog (`catalog.db` / `coverwise_catalog`) | providers | name UNIQUE, slug, rating, claim_settlement_ratio, founded_year, description |
| | categories | slug UNIQUE, name, description, icon |
| | plans | provider_id FK, category_id FK, name, slug UNIQUE, base_premium, sum_insured, term_years, coverage_summary, benefits JSON, exclusions JSON, features JSON, min_age, max_age, is_popular, is_active |
| quote (`quote.db` / `coverwise_quote`) | quotes | quote_number UNIQUE, user_id, plan_id, plan/provider/category snapshot, inputs JSON, sum_insured, term_years, annual_premium, tax_amount, total_premium, breakdown JSON, status (`ACTIVE`/`USED`), valid_until |
| policy (`policy.db` / `coverwise_policy`) | policies | policy_number UNIQUE, user_id, quote_id UNIQUE (nullable for renewals), plan snapshot, insured_name, nominee_name, sum_insured, premium_amount, term_years, status (`PENDING_PAYMENT`/`ACTIVE`/`CANCELLED`/`EXPIRED`), start_date, end_date, renewal_of, activated_at |
| payment (`payment.db` / `coverwise_payment`) | payments | transaction_ref UNIQUE, idempotency_key UNIQUE, user_id, policy_id, amount, currency, status (`SUCCESS`/`FAILED`), activation_status (`PENDING_ACTIVATION`/`ACTIVATED`/`NOT_APPLICABLE`), card_last4, card_brand, failure_reason; **partial UNIQUE (policy_id) WHERE status='SUCCESS'** |
| claims (`claims.db` / `coverwise_claims`) | claims | claim_number UNIQUE, user_id, policy_id, policy snapshot, claim_type, incident_date, amount_claimed, amount_approved, description, status, admin_remarks, updated_at · **claim_documents:** claim_id, user_id, doc_type, filename, content_type, size_bytes, sha256, storage_key, verification_status, ocr_engine, extracted (JSON), findings (JSON), ocr_text, review_decision, review_note · files in `CLAIM_DOCUMENTS_DIR` (Docker volume `claimdocs`) |
| | claim_events | claim_id FK, status, note, actor_role |
| notification (`notification.db` / `coverwise_notification`) | notifications | user_id, type, title, message, reference, is_read |

Schema is created by SQLAlchemy `create_all()` at startup (MVP — no migrations). Seed data (fictional) is inserted idempotently at startup when tables are empty.

## 7. API contracts and endpoints

Public base URL: `http://localhost:8000/api`. The gateway maps `/api/<prefix>/…` → `<service>/<prefix>/…`. Auth column: **P** public, **C** customer (any logged-in user), **A** admin, **I** internal (`X-Internal-Token`, not routed by gateway).

**Error envelope (all services):** `{"error": {"code": "NOT_FOUND", "message": "Policy not found", "request_id": "…", "details": [...]?}}`

| Service | Method & path | Auth | Purpose |
|---|---|---|---|
| auth | POST `/auth/register` | P | `{email, password, full_name, phone?}` → 201 user |
| | POST `/auth/login` | P | `{email, password}` → `{access_token, token_type, expires_in, user}` |
| | GET `/auth/me` | C | Current user |
| | GET `/auth/users` | A | List users |
| customer | GET/PUT `/customers/me` | C | Own profile (auto-created if missing) |
| | GET `/customers` | A | List profiles |
| | POST `/internal/customers` | I | Create profile at registration |
| catalog | GET `/catalog/categories` | P | Categories + plan counts |
| | GET `/catalog/providers` | P | Providers |
| | GET `/catalog/plans?category=&provider=&min_premium=&max_premium=&sort=` | P | Active plans (`sort`: `premium_asc`,`premium_desc`,`cover_desc`,`rating`) |
| | GET `/catalog/plans/{id}` | P | Plan detail |
| | GET `/catalog/admin/plans` | A | All plans incl. inactive |
| | POST `/catalog/plans`, PUT `/catalog/plans/{id}`, DELETE `/catalog/plans/{id}` (soft) | A | Plan management |
| quote | GET `/quotes/compare?plan_ids=1,2,3` | P | Comparison matrix + highlights |
| | POST `/quotes` | C | `{plan_id, age, sum_insured?, term_years?, smoker?, members?, vehicle_age?, trip_days?}` → quote; `breakdown[]` items are `{label, value, kind: "amount"\|"factor"}` |
| | GET `/quotes`, GET `/quotes/{id}` | C | Own quotes |
| | GET `/internal/quotes/{id}`, POST `/internal/quotes/{id}/mark-used` | I | Used by policy-service |
| policy | POST `/policies` | C | `{quote_id, insured_name, nominee_name?}` → `PENDING_PAYMENT` policy (returns existing one for a repeated quote) |
| | GET `/policies`, GET `/policies/{id}` | C | Own policies |
| | POST `/policies/{id}/cancel` | C | Cancel pending policy |
| | POST `/policies/{id}/renew` | C | New pending renewal term |
| | GET `/policies/admin/all` | A | All policies |
| | GET `/internal/policies/{id}`, POST `/internal/policies/{id}/activate` | I | Used by payment/claims (activation is idempotent) |
| payment | POST `/payments` (header `Idempotency-Key`) | C | `{policy_id, card_number, card_expiry, card_cvv, card_holder}` |
| | GET `/payments`, GET `/payments/{id}` | C | Own payments |
| | POST `/payments/{id}/retry-activation` | C/A | Re-attempt activation for a successful payment |
| | GET `/payments/admin/all` | A | All payments |
| claims | POST `/claims` | C | `{policy_id, claim_type, incident_date, amount_claimed, description}` |
| | GET `/claims`, GET `/claims/{id}` | C | Own claims (+ events timeline) |
| | GET `/claims/admin/all?status=` | A | Review queue |
| | POST `/claims/{id}/review` | A | `{action: start_review|approve|reject, amount_approved?, remarks}` |
| | POST `/claims/{id}/documents` | C (owner) | multipart `file` (PDF/JPG/JPEG/PNG, ≤ 5 MB, ≤ 5 per claim) + `doc_type`; open claims only |
| | GET `/claims/{id}/documents` | C (owner) / A | `{documents, summary}`; admins also get sha256, OCR engine and text preview |
| | GET `/claims/{id}/documents/{doc_id}/file` | C (owner) / A | Download (always `attachment`, `nosniff`, `no-store`) |
| | POST `/claims/{id}/documents/{doc_id}/review`, `/recheck` | A | `{decision: VERIFIED|REJECTED, note}` (note required to reject); re-run checks |
| notification | GET `/notifications`, GET `/notifications/unread-count` | C | Own notifications |
| | POST `/notifications/{id}/read`, POST `/notifications/read-all` | C | Mark read |
| | POST `/internal/notifications` | I | Create notification |
| all | GET `/health` | P | `{status, service, database}` |
| gateway | GET `/health`, GET `/health/services` | P | Gateway + aggregated health |

Full request/response schemas: Swagger UI at `http://localhost:800X/docs`.

## 8. Service-to-service communication
- Synchronous REST via one pooled `httpx.Client` per process (5 s timeout); base URLs from env (`AUTH_SERVICE_URL`, …), defaulting to `http://127.0.0.1:800X` natively (not `localhost`, which on Windows tries IPv6 first and adds ~2 s per hop) and to Docker service names in Compose.
- Internal endpoints live under `/internal/*` and require header `X-Internal-Token: $INTERNAL_SERVICE_TOKEN` (constant-time compare). The gateway returns 404 for any `/internal` path.
- Notifications are **best-effort**: a failed notification call is logged and never fails the business operation.
- Calls that are required for correctness (quote lookup, policy lookup/activation) map failures to `502 UPSTREAM_ERROR` / `503 SERVICE_UNAVAILABLE`.

## 9. Authentication & authorization flow

```mermaid
sequenceDiagram
    participant B as Browser
    participant G as Gateway
    participant A as auth-service
    participant S as Any service
    B->>G: POST /api/auth/login {email,password}
    G->>A: POST /auth/login
    A->>A: verify Argon2id hash
    A-->>B: {access_token (exp 60m, sub, role, email)}
    B->>G: GET /api/policies (Authorization: Bearer)
    G->>G: verify signature + exp (401 if invalid)
    G->>S: forward with Authorization + X-Request-ID
    S->>S: re-verify JWT, check role & ownership
    S-->>B: 200 / 403 / 404
```
- JWT claims: `sub` (user id), `email`, `role`, `iat`, `exp`. Secret `JWT_SECRET` from env; expiry `JWT_EXPIRE_MINUTES` (default 60).
- Ownership: customer resources filtered by `user_id = token.sub`; another user's resource returns **404** (no existence leak). Admin-only routes return **403** for customers.

## 10. Workflows

### 10.1 Policy purchase
```mermaid
sequenceDiagram
    participant B as Browser
    participant Q as quote
    participant P as policy
    participant Pay as payment
    participant N as notification
    B->>Q: POST /quotes {plan_id, age, ...}
    Q->>Q: premium engine (catalog plan data)
    Q-->>B: quote (ACTIVE, valid 7 days)
    B->>P: POST /policies {quote_id, insured_name}
    P->>Q: GET /internal/quotes/{id} (owner? ACTIVE? not expired?)
    P->>P: insert PENDING_PAYMENT (UNIQUE quote_id)
    P->>Q: POST /internal/quotes/{id}/mark-used
    P-)N: "Policy created – payment pending"
    B->>Pay: POST /payments (Idempotency-Key)
    Pay->>Pay: key seen? → return original payment
    Pay->>P: GET /internal/policies/{id} (owner, status, amount)
    Pay->>Pay: existing SUCCESS for policy? → 409 / retry activation
    Pay->>Pay: simulate card → insert SUCCESS + PENDING_ACTIVATION
    Pay->>P: POST /internal/policies/{id}/activate (idempotent)
    alt activation ok
        Pay->>Pay: activation_status = ACTIVATED
    else policy-service down
        Pay-->>B: 201 status SUCCESS, activation PENDING_ACTIVATION (retry later, no re-charge)
    end
    Pay-)N: "Payment received"; P-)N: "Policy activated"
```

**Payment idempotency (two levels):**
1. **Request level:** `Idempotency-Key` header is mandatory and stored with a UNIQUE constraint. A replay by the same user for the same policy returns the original payment (HTTP 200). Reuse of a key for a different user/policy → 409.
2. **Policy level:** partial UNIQUE index — at most one `SUCCESS` payment per `policy_id`. A second payment for a paid policy → 409 `ALREADY_PAID` (or, if activation is still pending, activation is retried and the existing payment returned).
3. **Safe activation failure:** money is never "taken" twice. If activation fails after a successful charge, the payment stays `SUCCESS / PENDING_ACTIVATION`; `POST /payments/{id}/retry-activation` (or simply re-submitting) re-attempts activation; activation itself is idempotent in policy-service.

### 10.2 Claim submission & review
```mermaid
stateDiagram-v2
    [*] --> SUBMITTED: customer POST /claims (active, owned policy)
    SUBMITTED --> UNDER_REVIEW: admin start_review
    SUBMITTED --> REJECTED: admin reject
    UNDER_REVIEW --> APPROVED: admin approve (amount_approved ≤ claimed)
    UNDER_REVIEW --> REJECTED: admin reject (remarks required)
    APPROVED --> [*]
    REJECTED --> [*]
```
Every transition appends a `claim_events` row (timeline) and sends a notification to the customer. Document uploads and admin document decisions also add timeline entries, but **automatic document checks never change the claim's status**. Approving or rejecting is always a manual admin action (§16).

## 11. Security architecture
- **Secrets:** only via environment (`.env`, git-ignored); `.env.example` has placeholders; `scripts/setup.ps1` generates random local secrets.
- **Passwords:** Argon2id (pwdlib); never logged or returned.
- **Tokens:** HS256 JWT with expiry; verified at gateway and in each service.
- **RBAC & ownership:** `require_admin` dependency; customer queries always scoped by `user_id`.
- **Input validation:** Pydantic schemas with types, lengths, ranges, regexes, `extra="forbid"` on write models; HTML/control characters stripped from free text.
- **SQL injection:** SQLAlchemy ORM only, no string-built SQL.
- **CORS:** gateway allows only origins in `CORS_ORIGINS` (default `http://localhost:5173`); services don't enable CORS.
- **Internal APIs:** `X-Internal-Token`, blocked at gateway.
- **Payments:** simulated; only published test card numbers accepted; full card number and CVV are never stored or logged (only last 4 + brand).
- **Logs/errors:** structured logs exclude bodies, passwords, tokens; 500 responses are generic with a `request_id` for correlation.
- **File uploads (claim documents):**
  - Extension allow-list plus file-signature check.
  - 5 MB cap per file, enforced at the gateway and in the service.
  - Full parse: Pillow with pixel limits, pdfium page limit.
  - PDFs with JavaScript, launch/submit actions, embedded files or encryption are rejected.
  - Files are stored under random keys outside the web root.
  - Downloads are attachments with the server-detected content type.
  - Tesseract is called without a shell.
- **Data:** fictional data only.

## 12. Error-handling strategy
| Situation | HTTP | code |
|---|---|---|
| Validation failure | 422 | `VALIDATION_ERROR` (field + message, no echoed values) |
| Missing/invalid/expired token | 401 | `UNAUTHORIZED` |
| Role not allowed | 403 | `FORBIDDEN` |
| Resource missing or not owned | 404 | `NOT_FOUND` |
| Duplicate / conflicting state | 409 | `CONFLICT`, `ALREADY_PAID`, `EMAIL_TAKEN`, `INVALID_STATE` |
| Business rule violation | 400 | `BAD_REQUEST`, `PAYMENT_DECLINED` (402 for declined card) |
| Downstream error / down | 502 / 503 | `UPSTREAM_ERROR` / `SERVICE_UNAVAILABLE` |
| Unhandled | 500 | `INTERNAL_ERROR` (generic message) |

## 13. Local deployment architecture

**Native (current host):**
```
scripts/start.ps1
 ├─ 8 × .venv\Scripts\python -m uvicorn app.main:app --port 8001..8008  (cwd = services/<svc>)
 ├─ 1 × uvicorn for api-gateway on 8000
 ├─ npm run dev (Vite) on 5173
 └─ logs → logs/<name>.log, PIDs → logs/pids.json
SQLite files → data/<service>.db (git-ignored)
```
**Containers (future, when virtualization is available):** `docker compose up --build` starts `postgres` (one database + restricted user per service, created by `scripts/db/init-db.sh`), the 8 services, the gateway and the frontend, with health-check-gated `depends_on`.

## 14. Project folder structure
```
insurance-marketplace/
├── .claude/frontend/skills.md      # frontend agent instructions
├── api-gateway/                    # FastAPI reverse proxy
│   ├── app/{main.py,config.py,proxy.py}
│   ├── tests/  Dockerfile  requirements.txt
├── services/
│   ├── common/coverwise_common/    # shared lib: config, db, logging, errors, security, health, http, app factory
│   ├── auth-service/
│   │   ├── app/{main.py,models.py,schemas.py,routes.py,seed.py}
│   │   ├── tests/  Dockerfile  requirements.txt
│   ├── customer-service/  catalog-service/  quote-service/  policy-service/
│   └── payment-service/  claims-service/  notification-service/   (same layout)
├── frontend/                       # React + Vite
│   ├── src/{api,components,context,pages,styles,test}
│   ├── index.html  package.json  vite.config.js  eslint.config.js  Dockerfile
├── tests/                          # cross-service suites (run against live stack)
│   ├── conftest.py  contract/  integration/  e2e/
├── scripts/                        # PowerShell harness + db init
├── data/  logs/                    # runtime, git-ignored
├── ARCHITECTURE.md AGENT.md CLAUDE.md HARNESS.md TASKS.md README.md
├── docker-compose.yml  .env.example  .gitignore  ruff.toml  requirements-dev.txt
```

## 15. Enterprise AI: Phase 1, AI Policy Assistant (implemented on `feature/enterprise-ai`)

The proposed target design lives in `docs/enterprise-ai-architecture.html`. This section records what Phase 1 actually adds.

### 15.1 New components
| Component | Port | Owns | Responsibility |
|---|---|---|---|
| `coverwise_ai` (shared library, `services/common/coverwise_ai`) | — | — | Provider interfaces with fake + Azure implementations (`ChatModel`, `EmbeddingModel`), prompt templates, guardrails (prompt-injection heuristics, PII masking, citation validation), TTL cache, local blob store |
| document-service | 8009 | `coverwise_document` DB + `data/blobs/` | Admin PDF upload (≤ 20 MB, `%PDF-` signature check, SHA-256 dedupe), versions, extraction (pypdf + pdfplumber tables), section-aware chunking (500–800 tokens, 15% overlap), section-type tagging, ingestion status, document visibility |
| rag-service | 8010 | `coverwise_rag` DB (SQLite + FTS5 locally; PostgreSQL + pgvector in containers) | Knowledge index (chunks + 1536-dim embeddings), hybrid retrieval (vector + full-text, Reciprocal Rank Fusion, relevance gate), AI Policy Assistant with streamed answers, citations, conversations, feedback |

Gateway routes added: `/api/documents/*` → document-service (20 MB body limit on this prefix only) and `/api/assistant/*` → rag-service (`assistant/chat` is streamed through as server-sent events). `/internal/*` stays blocked.

### 15.2 API
| Method & path | Auth | Purpose |
|---|---|---|
| POST `/documents` (multipart: file, title, doc_type, visibility, category?, plan_id?, provider?) | A | Upload → 202; ingestion runs in the background |
| GET `/documents`, GET `/documents/{id}` | C | Admins: all; customers: active + `visibility=customer` only |
| GET `/documents/{id}/file` | C | Current PDF (same visibility rule; 404 otherwise) |
| POST `/documents/{id}/versions` · `/reindex` · `/deactivate` | A | New version, re-run pipeline, remove from search |
| POST `/assistant/chat` `{message, conversation_id?, plan_id?, category?, stream}` | C | SSE events `meta` → `token`… → `done` (validated answer + citations), or JSON when `stream=false` |
| GET `/assistant/conversations/{id}` | C (owner) | Conversation history (personal data masked) |
| POST `/assistant/feedback` `{message_id, rating: ±1}` | C (owner) | Answer feedback |
| POST `/internal/chunks` · `/internal/documents/{id}/deactivate` · `/internal/search` | I | Indexing (document-service), removal, search (Phase 2 agent, evaluation) |

### 15.3 Data
- **document DB**: `documents` (title, doc_type, category, plan_id, provider, visibility, is_active, current_version) and `document_versions` (file name, sha256, storage key, status QUEUED/PROCESSING/INDEXED/FAILED, error, pages, chunks, flagged chunks).
- **rag DB**: `chunks` (document/plan metadata, visibility, section, section_type, pages, content, `embedding`, `is_active`, `flagged`), `index_state` (version counter for cache invalidation), `conversations`, `messages`, `feedback`. On PostgreSQL: `vector(1536)` + HNSW (`m=16, ef_construction=64`, `ef_search=80`, iterative scan) and a generated `tsvector` with a GIN index. On SQLite: float32 blobs + an FTS5 table.
- A document's new version replaces its chunks in **one transaction**, so half-indexed versions are never served.

### 15.4 Policy Assistant flow
1. Input guard: length ≤ 2000, prompt-injection heuristics → polite out-of-scope reply (no model call).
2. Personal data (card, Aadhaar, PAN, email, phone) masked before anything is stored, cached or sent to a model.
3. Conversation loaded (owner only) or created; follow-ups are rewritten into a standalone question.
4. Answer cache: key = hash(index version, role scope, filters, question). **Skipped when the question had personal data or depends on earlier turns.**
5. Hybrid retrieval: vector top-20 + keyword top-20 → RRF → keep up to 6 chunks above the similarity gate; nothing relevant → "not in the documents" reply without a model call. Customers only ever retrieve `customer`-visible chunks; chunks that look like embedded instructions are stored with `flagged=true` and never retrieved.
6. Generation: system rules + numbered `<document>` blocks (escaped; treated as data, not instructions).
7. Output check: every citation must point at a supplied chunk; no valid citation or `NO_ANSWER` → refusal; identifiers masked again.

### 15.5 Providers
`AI_PROVIDER=fake` (default) uses deterministic hashed bag-of-words embeddings and a quoting fake chat model, so every test and local run works offline. `AI_PROVIDER=azure` uses Azure OpenAI (`AZURE_OPENAI_*` variables; planned deployments `gpt-4.1-mini` (2025-04-14, Global Standard; Microsoft lists it as deprecated, retiring 2027-04-14) and `text-embedding-3-small` in South India). Models are switched through `.env` only. The chat deployment name, output-cap parameter, reasoning effort (reasoning models only) and temperature are environment settings, so moving to a successor model needs no code change. Redis, reranking, Prompt Shields and Azure Blob Storage are later phases.

## 16. Claim supporting documents and automatic checks

Customers attach up to 5 supporting documents (PDF, JPG, JPEG, PNG; ≤ 5 MB each) to an open claim. The **claims-service** owns them: it already owns the claim and the ownership rules, so no new service is added.

| Part | Where | Notes |
|---|---|---|
| Upload validation | `claims-service/app/doc_files.py` | Allow-list, signature, size, full parse (Pillow / pdfium / pypdf structure), active-content and encryption rejection, safe file names |
| Storage | `LocalBlobStore` (shared `coverwise_ai.storage`) at `CLAIM_DOCUMENTS_DIR` | Random keys `claims/<claim>/<hex>.<ext>`. Persistent Docker volume `claimdocs`. Metadata in the claims database (PostgreSQL in containers) |
| Text extraction | `app/ocr.py` | `OCR_ENGINE=tesseract` (default, local and free): PDF text layer via pdfium, otherwise Tesseract OCR (max 5 pages). `none` → manual review. Future engines (e.g. Azure AI Document Intelligence) implement the same `extract()` method |
| Checks | `app/verification.py` (pure functions) | Extracts name, invoice number, date, billed amount and provider, then cross-checks against the policy (insured/nominee name, start date, sum insured), the claim (incident date) and every other document (identical file, reused invoice number) |
| Processing | FastAPI background task after upload; admins can re-run it | Any failure → `MANUAL_REVIEW` with a reason; nothing is lost |

**Statuses (automatic):**
- `PENDING`: checks are running.
- `CHECKS_PASSED`: nothing inconsistent found.
- `MANUAL_REVIEW`: information is missing or unreadable.
- `FLAGGED`: something contradicts the policy, the claim or another document.

Every finding has a code, a severity and a plain-language reason. The claim-level summary also compares the billed total with the claimed amount.

**Admin decision (manual):** `VERIFIED` or `REJECTED` per document, with a note.

**Guardrails:**
- Checks are advisory and never prove authenticity; the UI says so.
- They never change the claim's status, and approval or rejection stays an admin action.
- Customers see only their own documents and findings. The OCR text, hash and engine are admin-only.

**Future integration points:**
- Swap the OCR engine (Azure AI Document Intelligence prebuilt invoice model) or the blob store (Azure Blob Storage) behind the existing interfaces.
- Add a KYC check as another finding source in `check_document`.

**Deployments without the AI services:**
- `docker-compose.yml` runs only the core platform, so the gateway gets `GATEWAY_AI_ROUTES=false`. `/api/documents` and `/api/assistant` then return 404, and `document`/`rag` are left out of `/health/services`.
- The frontend image is built with `VITE_ENABLE_AI_FEATURES=false` (Dockerfile default). This hides Ask CoverWise and the Knowledge base tab and skips their requests.
- Both switches default to on for native local development.

## 17. Digital KYC (customer-service), simulated

> **Simulated verification.** This is a demo of a KYC workflow for a fictional marketplace. It is not an official government identity verification and is not connected to UIDAI (Aadhaar), the Income Tax Department or NSDL (PAN), Passport Seva or Parivahan. It establishes nobody's real identity. The API returns `verification_type: "SIMULATED"`, and the UI labels every KYC screen as simulated. Use fictional documents only.

The **customer-service** owns KYC because it owns the profile it is checked against. No new service is added.

| Part | Where | Notes |
|---|---|---|
| API | `app/kyc_routes.py` | Customer: `GET/POST /customers/me/kyc` (multipart `file`, `doc_type`, `consent`), `GET /customers/kyc/{id}/file`. Admin: `GET /customers/kyc?status=`, `GET /customers/kyc/{id}`, `POST …/review`, `POST …/recheck`. Internal: `GET /internal/customers/{user_id}/kyc` |
| Data | table `kyc_submissions` (new, additive) | Masked extracted fields, findings, masked OCR text, HMAC hash of the ID number (`KYC_HASH_KEY`). The raw ID number is never stored |
| Files | `KYC_DOCUMENTS_DIR`, Docker volume `kycdocs` | Same validation as claim documents (shared `coverwise_common.uploads`). **Encrypted at rest** with AES-256-GCM (`coverwise_common.crypto`, key `KYC_ENCRYPTION_KEY`, storage path bound as associated data). Random storage keys; the uploaded file name is replaced by `<doc_type>.<ext>` |
| OCR | shared `coverwise_common.ocr` | PDF text layer, then Tesseract; `none` → manual review |
| Checks | `app/kyc_checks.py` (pure functions) | ID format per type (PAN, Aadhaar with Verhoeff checksum, passport, driving licence); PAN must be an individual's; name similarity and DOB against the profile; age ≥ 18; expiry; same file or same ID number used by another account; same document as a rejected submission |

**Statuses:**
- Automatic: `PENDING` → `CHECKS_PASSED` / `MANUAL_REVIEW` / `FLAGGED`.
- Admin decision: `VERIFIED` / `REJECTED` (a note is required to reject).
- Customer view: `NOT_SUBMITTED`, `PENDING`, `UNDER_REVIEW`, `VERIFIED`, `REJECTED`.

**Rules:**
- Consent is required.
- Admins can't submit KYC.
- At most 5 submissions per customer.
- Name and date of birth are locked (409 `KYC_LOCKED`) while KYC is pending, under review or verified.
- Findings carry a customer-safe `message` and an admin-only `admin_message`. "ID in use by another account" is shown to the customer only as a generic message.
- Automatic checks never verify or reject anyone.

**Retention and audit:**
- After a decision, the file and the masked OCR text are deleted after `KYC_RETENTION_DAYS_REJECTED` (30) or `KYC_RETENTION_DAYS_VERIFIED` (365) days. This runs at service start and through `POST /customers/kyc/retention/run` (admin).
- The decision, masked ID and keyed hash are kept, so duplicate detection still works. A download after purging returns 410 `DOCUMENT_DELETED`.
- Admin detail views and downloads are logged as `kyc_viewed` / `kyc_file_downloaded`, with the admin ID and submission ID only.

## 18. Security guardrails

| Control | Where | Behaviour |
|---|---|---|
| Prompt-injection detection | `coverwise_ai.guardrails` | Text is normalised first (NFKC, zero-width removal, l33t, spaced letters, embedded base64). Patterns cover instruction overrides, role-play jailbreaks, prompt extraction, chat-template tokens and disabling of safety |
| Data-exfiltration requests | same | "All customers' phone numbers", "dump every record" → refused (`data_request`) |
| Indirect injection | rag-service | Chunks are flagged at index time, and re-scanned at question time before they reach the model |
| Prompt-leak output check | `check_model_output` | Answers containing our system-prompt lines are replaced by a refusal |
| PII masking | `coverwise_common.pii` | Aadhaar, PAN, passport, driving licence, voter ID, card (Luhn), account, DOB, email, UPI, phone. Applied to questions, answers, caches, KYC OCR text and **all JSON logs** (secret-named log fields → `[REDACTED]`) |
| Rate limits | gateway (`coverwise_common.ratelimit`) | In-memory sliding window, returning 429 `RATE_LIMITED` with `Retry-After`. Defaults: all `/api` 300/60 s per IP; login 30/60 s per IP; register 20/600 s per IP; chat 20/60 s per user; uploads 30/600 s per user. Configured with `RATE_LIMITS`, switched off with `RATE_LIMIT_ENABLED=false`. `X-Forwarded-For` is trusted only from `TRUSTED_PROXIES`: loopback by default. The production overlay adds Docker bridge ranges, because the gateway is bound to 127.0.0.1 and Nginx replaces the header. The right-most untrusted hop is used, and a malformed chain falls back to the peer address |
| Login lockout | auth-service | 5 failures in 15 min per email (unknown emails too) → 429 `LOGIN_LOCKED`; cleared by a successful login. In memory |
| Security headers | gateway (and Nginx) | `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, `Cross-Origin-Resource-Policy`; `Cache-Control: no-store` on `/api` |
| Authorization | unchanged | JWT at the gateway and again in every service; ownership checks; admin-only routes; `/internal` not routed |

## 19. Grounded answers and RAG improvements

The answer pipeline is now: input guard → scope check → retrieval → indirect-injection filter → model → prompt-leak check → citation validation → **grounding** → PII masking.

- **Scope refusals** (`guardrails.classify_scope`, before retrieval, no model call). Each gets a fixed pointer text (`prompts.SCOPE_TEXTS`):
  - `account_specific`: claim status, policy number, premium due;
  - `claim_decision`: "will my claim be approved?";
  - `advice`: buy or invest, legal or tax advice.

  Coverage questions phrased with conditions ("will my claim be paid if…") are still answered.
- **Grounding** (`coverwise_ai.grounding`). Each sentence must:
  1. carry a citation, or directly precede one; pointer sentences like "check the full policy wording" are exempt;
  2. use only numbers that appear in the cited chunks (₹, commas and lakh/crore are normalised);
  3. reach `RAG_MIN_SUPPORT` (0.5) content-word overlap with those chunks.

  Failing sentences are dropped. With nothing left, the assistant refuses (`ungrounded`). **Streaming** releases text sentence by sentence, only after each sentence has passed the prompt-leak, citation and grounding checks. Raw model output never reaches the browser. Responses include `grounding: {supported_sentences, dropped_sentences, score}`. Switch: `RAG_GROUNDING`.
- **Retrieval:**
  - absolute threshold (`RAG_MIN_SIMILARITY`) plus a relative cutoff (`RAG_RELATIVE_CUTOFF`, 0.5 × best similarity);
  - at most `RAG_MAX_PER_DOCUMENT` (3) chunks per document;
  - duplicate chunk text removed;
  - **plan-name filter**: a question naming a plan ("…in Meridian Family Floater") searches only that plan's document plus general guides. Many plans share near-identical clauses.
- **Evaluation:**
  - `run_retrieval_eval.py`: hit@1 0.91 → 0.985, MRR 0.948 → 0.988, recall@6 1.0.
  - New `run_answer_eval.py`: answer rate, fact accuracy, citation accuracy, grounding score, and 10 refusal cases.

## 20. Redeployment

`scripts/deploy/` rebuilds the single-VM deployment after a training-environment reset (see its README):
- create the VM: optional, print-only unless `-Execute`;
- push a committed release over SSH;
- bootstrap Docker, Nginx (with `client_max_body_size 6m`) and UFW, with optional Let's Encrypt;
- generate `.env` with random secrets;
- deploy with automatic rollback, plus backup and restore.

The production overlay `docker-compose.prod.yml` publishes only the gateway and frontend, on 127.0.0.1.

### 20.1 Containerized AI services (Compose profile `ai`, 2026-12-04)
| Service | Image / build | Data | Host port (dev / prod) |
|---|---|---|---|
| `knowledge-db` | `pgvector/pgvector:pg16`; init `scripts/db/init-knowledge-db.sh` | volume `knowledgedb`: `coverwise_knowledge` (owner `cw_rag`: chunks + embeddings, conversations, messages, feedback, index state) and `coverwise_documents` (owner `cw_document`) | none / none |
| `document-service` | `services/document-service/Dockerfile` | volume `knowledgeblobs` (`BLOB_DIR`, every PDF version); `aiusage` | 8009 / none |
| `rag-service` | `services/rag-service/Dockerfile` | `aiusage` (`AI_USAGE_DB`, shared daily token cap) | 8010 / none |
| `knowledge-seed` | document-service image, `restart: "no"` | reads `scripts/knowledge` and `data-seed/knowledge` (read-only) and uploads through the gateway as admin | none |

Rules:
- **Off by default.** No core service depends on an AI service, and the gateway drops the AI routes from routing and `/health/services` unless `COVERWISE_AI=true`. The core stack is unchanged with the profile off.
- **One switch.** `COMPOSE_PROFILES=ai` starts the containers. `COVERWISE_AI=true` sets `GATEWAY_AI_ROUTES` and the frontend build argument `VITE_ENABLE_AI_FEATURES`, in both dev and prod.
- **Separate database server.** The pgvector extension is created by the superuser in the init script. The service roles are not superusers, and `PUBLIC` has no access. Passwords come only from `.env`.
- **Deploy kit.** `lib.sh` detects the profile from `.env`:
  - `backup.sh` dumps both knowledge databases and the `knowledgeblobs` and `aiusage` volumes.
  - `restore.sh` restores them as the superuser, keeping owners, because the dump contains the extension.
  - `deploy.sh` waits for `knowledge-seed` to exit with 0 and smoke-tests that `/api/assistant/chat` and `/api/documents` return 401.
  - `rollback.sh` tolerates AI images that have no `:previous`.
  - Nginx allows 21 MB on `/api/documents`.
- **Guardrails unchanged.** Same images, authentication, scope refusals, grounding and token budget as the native mode. The provider defaults to `fake`.

### 20.2 Docker Hub images and pull-based deploys (2026-12-07)
- **Registry layout.** One **private** Docker Hub repository; the service is in the tag: `<user>/coverwise:<service>-<commit>`.
  - 13 images per commit: 11 backend images, plus `frontend-<commit>` (core UI) and `frontend-ai-<commit>` (AI UI).
  - `knowledge-seed` reuses the document-service image.
  - The official `postgres:16-alpine` and `pgvector/pgvector:pg16` images are not republished.
- **Tags.** The short git commit, so tags are immutable. There is no moving `latest` tag.
- **Overlay.** `scripts/deploy/docker-compose.hub.yml` adds `image:` names, OCI revision labels and `pull_policy: missing`. Base Compose files are unchanged.
- **Frontend variants.** The Vite flags are baked in at build time. Both variants use `VITE_API_URL=/api`, so one image works on any host behind Nginx. `FRONTEND_VARIANT` (`""` or `-ai`) follows `COVERWISE_AI`.
- **Image source.** Set by `IMAGE_SOURCE` = `build` (default, unchanged behaviour) or `hub`. Hub state lives in `.env`: `IMAGE_SOURCE`, `DOCKERHUB_REPO`, `IMAGE_TAG`, `IMAGE_TAG_PREVIOUS`. These are names and commits only, never credentials.
- **Publish gate** (`publish-images.sh`):
  1. build every image;
  2. run `scan-images.sh` on each image's layers, config and build history, plus a search for every secret value in `.env`;
  3. refuse a public repository (unauthenticated HTTP 200), and require `--confirm-private` when the repository is invisible (private or missing);
  4. push.
- **Secrets.** Never in images: no secret build args or labels (contract-tested), a hardened `.dockerignore`, and runtime-only `.env`. Docker Hub tokens are typed by the operator at `docker login` and never handled by the scripts.
- **Deploy and rollback.** Hub deploys pull before touching anything. On failure they roll back to the recorded tag, and a manual rollback swaps current and previous.

### 20.3 CI/CD (GitHub Actions) and runtime hardening (2026-12-07)
- **Pipeline.** `.github/workflows/ci-cd.yml`, on pushes to `main` and manual runs.
  - Unit job: lint, all unit suites, offline contract tests, frontend.
  - Images job: throwaway `.env` with the fake AI provider → registry preflight → build and scan of all 13 images (14 from the agent-service, §21) → live Docker Compose tests → publish.
  - It never deploys. The VM keeps running its recorded tag until an operator runs `deploy.sh`.
- **Publish gate.** Publishing needs all of: a run on `main`, the repository variable `CI_PUBLISH=true`, and every earlier step passed. It goes only through `publish-images.sh`, which re-scans, refuses a public repository, and refuses any tag that already exists or cannot be verified. Tags are therefore write-once.
- **Trust boundary.** The GitHub repository is public; the Docker Hub repository is private.
  - Docker Hub credentials are repository secrets used by one step (`docker login --password-stdin`), on `main` only.
  - There is no pull-request trigger, and the workflow token is read-only (`contents: read`).
  - Only GitHub's own actions are used, pinned to commit SHAs.
  - Nothing is uploaded as an artifact.
- **Database readiness.** PostgreSQL healthchecks pass only once the final server is on TCP and the init script has finished. `Database.wait_until_ready()` in the shared app factory also waits up to `DB_STARTUP_TIMEOUT` before `create_all`.
- **File storage ownership.** Service images run as uid/gid 10001 and own `/data/*` (mode 0700). One-shot `storage-init` / `ai-storage-init` containers repair existing volumes before the customer, claims, document and rag services start. They use the official `postgres:16-alpine` image, with no network, a read-only root and minimal capabilities.

## 21. Multi-agent AI with LangGraph: agent-service (P0 foundations, 2026-12-09)

Plan and phases: [docs/multi-agent-langgraph-plan.md](docs/multi-agent-langgraph-plan.md). P0 builds the framework that the four agents (KYC verification, fraud detection, claim assessment, customer support) run on. The decision logic arrives in P1–P4.

### 21.1 Service boundary
- **`services/agent-service`** (port 8011, Compose profile `ai`, gateway prefix `/api/agents`, behind `GATEWAY_AI_ROUTES`).
  - It owns **no business data**. It reads other services only through read-only tools.
  - Its own tables (`agent_runs`, `agent_steps`, `review_tasks`) hold advisory output and the audit trail.
  - LangGraph checkpoints use PostgreSQL in containers (`langgraph-checkpoint-postgres`) and a SQLite file natively and in tests.
- **Database:** `coverwise_agent`, owned by the restricted role `cw_agent`, in the **knowledge-db** container (the AI profile's PostgreSQL). The core `postgres` container is untouched.
  - The plan had suggested the main database. Using knowledge-db keeps everything AI inside the AI profile and reuses its backups.
  - `scripts/db/init-knowledge-db.sh` is now **idempotent**. The postgres entrypoint runs it on a fresh volume, and the one-shot `knowledge-db-init` job runs it on every start, so `coverwise_agent` also appears on volumes created earlier. Existing roles, passwords and data are never changed.
- **New read-only internal endpoints**, using the existing `X-Internal-Token`, not routed by the gateway. Both reuse stored check results and never re-run them:
  - claims-service `GET /internal/claims/{id}/review-bundle`: the claim, its timeline, document findings and claim summary. It never includes names from documents, OCR text, file or storage keys. The customer's description is PII-masked and marked untrusted.
  - customer-service `GET /internal/customers/kyc/{id}/summary`: status, review state, finding codes, which fields were found, and history counts. It never includes names, dates of birth, ID numbers (even masked), files or OCR text.
  - The existing `GET /internal/customers/{user_id}/kyc` (status only) is reused.
  - The fraud-input endpoints (`fraud-signals`, `kyc-signals`) move to P1, together with the scorer that uses them.

### 21.2 Graph (LangGraph `StateGraph`)
```
START → supervisor ─(case kind)→ kyc_agent ─────────────────────→ assemble → human_review (interrupt) → record_outcome → END
                    ├──────────→ claim_agent ─(hand-off)→ fraud_agent ─┘
                    ├──────────→ fraud_agent ───────────────────┘
                    ├──────────→ support_agent → END (customer answer; no decision to review; P4: §21.8)
                    └──────────→ END (refused: role, kind or subject mismatch)
```
- **Shared state** (`app/state.py`, `CaseState`): subject, actor, evidence keyed by tool with provenance, findings, fraud, draft, reply, route and trace, hitl, budget, errors.
  - Lists use an id-based append reducer. A subgraph used as a node returns its whole state, so plain concatenation would duplicate items.
  - Checkpoints hold plain JSON only (`LANGGRAPH_STRICT_MSGPACK=true`).
  - A customer's token travels in the run-time `context`, which is never checkpointed (tested).
- **Agents are compiled subgraphs** with a **plan → act loop** (tool calling).
  - The deterministic planner proposes tool calls from the subject and the evidence gathered so far, in rounds. For a claim the rounds are: bundle, then policy and KYC status, then policy wording.
  - The executor authorises and runs them, and the loop ends when nothing is left to look up or the budget is used up.
  - `tools.REGISTRY.specs(agent)` exports OpenAI-style function schemas, so a model-driven planner (Azure, after G2) can propose calls. The same executor still checks every one.
- **Conditional routing:**
  - the supervisor routes by case kind, actor role and subject type;
  - plan → act or finish;
  - claim → fraud hand-off;
  - a missing subject goes to `subject_missing` (no review task);
  - budget exhaustion goes to finish and then still to human review.
- **Collaboration:** the Fraud agent runs alone (`fraud_screen`) or as the Claim agent's sub-agent. Through the shared state it reuses evidence the Claim agent already fetched. The trace records each hand-off.
- **Human in the loop:** every admin case ends in `interrupt()` at `human_review` and opens a `review_tasks` row.
  1. The admin decides on the **existing** endpoint (`POST /claims/{id}/review`, `POST /customers/kyc/{id}/review`).
  2. The admin calls `POST /agents/runs/{id}/resume` with `{agreed, note}`.
  3. `record_outcome` reads (never writes) the subject to record the actual decision.

  Waiting runs survive restarts (checkpoints; tested).
- **Limits:**
  - per run: steps (`AGENT_MAX_STEPS`), tool calls (`AGENT_MAX_TOOL_CALLS`) and time (`AGENT_RUN_TIMEOUT_SECONDS`);
  - per tool: a timeout (`AGENT_TOOL_TIMEOUT_SECONDS`);
  - one open run per case (409).

  Admin runs start **on demand only** (no auto-run in P0).

### 21.3 Tools and authorization
| Tool | Agents | Scope | Endpoint |
|---|---|---|---|
| `kyc_submission_summary` | KYC | admin | customer `GET /internal/customers/kyc/{id}/summary` |
| `kyc_assessment` (P2) | KYC only | admin | customer `GET /internal/customers/kyc/{id}/assessment` (deterministic note, identity band, reasons, evidence) |
| `customer_kyc_status` | KYC, Fraud, Claim | admin | customer `GET /internal/customers/{user_id}/kyc` |
| `claim_review_bundle` | Claim, Fraud | admin | claims `GET /internal/claims/{id}/review-bundle` |
| `fraud_signals` (P1) | Fraud only | admin | claims `GET /internal/claims/{id}/fraud-signals` (deterministic score, signals, evidence) |
| `policy_details` | Claim, Fraud | admin | policy `GET /internal/policies/{id}` (insured and nominee names projected away) |
| `policy_wording_search` | Claim | admin | rag `POST /internal/search` (read-only; passages marked untrusted). P3: one call per assessment topic, scoped to the claim's plan and category |
| `claim_assessment` (P3) | Claim only | admin | claims `GET /internal/claims/{id}/assessment` (deterministic suggestion, payable range, reasons, evidence, wording topics) |
| `my_claims`, `my_claim`, `my_kyc`, `my_policies` | Support | owner | public `GET /claims`, `/claims/{id}`, `/customers/me/kyc`, `/policies` with the customer's own JWT |

Every call is checked four times before any request is made:
1. **Agent allow-list:** the tool must be registered for the calling agent.
2. **Role:** admin tools need an admin actor and the internal token. Owner tools need a customer actor and that customer's JWT, so the owning service enforces ownership.
3. **Arguments:** validated by Pydantic, extra fields refused.
4. **Case binding:** id arguments must be the subject or ids found in evidence already gathered.

The registry refuses, at import, any non-GET tool (except the wording search) and any path with a decision segment (`review`, `approve`, `verify`, `activate`, `payments`, `admin`, ...). Agents therefore cannot approve claims, verify identities or move money. Fraud data, findings and drafts are admin-only; customers get `{reply}` only.

### 21.4 Deployment
- **Images and config:** a 14th image, `agent-service`, appears in `publish-images.sh`, the hub and prod overlays, `lib.sh` `AI_SERVICES`, and the CI image list and restart check. `AGENT_DB_PASSWORD` is generated by `generate-env.sh`, and `require_env` / `ai-profile.sh on` add it to older `.env` files.
- **Backups:** `backup.sh` and `restore.sh` cover `coverwise_agent`. Older backups without it restore the other databases and leave it as it is.
- **Tracing and data:** LangSmith tracing is forced off (`LANGSMITH_TRACING=false`, `LANGCHAIN_TRACING_V2=false`), so no run data leaves the deployment. No LangChain model packages are used: model calls (P1 explain, P2+) go through `coverwise_ai`, so `AI_PROVIDER=fake` stays the default and the token budget applies.

### 21.5 Fraud Detection Agent (P1, 2026-12-09)
Advisory fraud-risk screening for claims. **Scoring is deterministic and lives in claims-service; the agent reads, explains and routes; a person decides.** Nothing here can approve, reject, delay or change a claim, and customers never see any of it.

**Inputs (read-only internal endpoints, internal token):**
- claims `GET /internal/claims/{id}/fraud-signals`: gathers the claim, its documents (sha256 and extracted fields), documents in other claims (with claim numbers and whether they belong to the same customer), the customer's prior claims, the policy (via policy-service) and KYC signals, then returns `fraud.assess(...)` plus the claim status. A missing policy or KYC answer is reported in `unavailable`, never guessed.
- customer `GET /internal/customers/{user_id}/kyc-signals`: KYC status, rejected submissions, how many *other* accounts use the same ID-number hash or the same KYC file, and the latest finding codes. No other person's identity is returned.

**Scorer (`claims-service/app/fraud.py`, `WEIGHTS_VERSION = "fraud-v1"`).** Additive points, capped at 100. Bands: HIGH ≥ 65, MEDIUM ≥ 35, otherwise LOW.

| Category | Signal | Points |
|---|---|---|
| documents | `DUPLICATE_FILE_OTHER_CUSTOMER` / `DUPLICATE_INVOICE_OTHER_CUSTOMER` (same file, or same invoice number from the same provider, in another customer's claim) | 65 |
| documents | `DUPLICATE_FILE_SAME_CUSTOMER` / `DUPLICATE_INVOICE_SAME_CUSTOMER` (alone MEDIUM; with any other 20-point signal HIGH) | 45 |
| documents | `DOCUMENT_DATE_BEFORE_POLICY`, `DOCUMENT_REJECTED_BY_REVIEWER` | 25 each |
| documents | `DOCUMENT_NAME_MISMATCH` (the reason never repeats the names) | 20 |
| documents | `DOCUMENT_DATE_INCONSISTENT` (future date or before the incident) | 15 |
| documents | `NO_SUPPORTING_DOCUMENTS` | 5 |
| timing | `EARLY_CLAIM`: incident within 30 / 31–60 days of the policy start | 20 / 10 |
| history | `FREQUENT_CLAIMS`: 2 / 3 / 4+ other claims in the prior 12 months | 10 / 20 / 30 |
| history | `PRIOR_REJECTED_CLAIMS` | 10 |
| amounts | `CLAIM_EXCEEDS_BILLED`: claimed > 110% / > 150% of the billed total | 20 / 30 |
| amounts | `AMOUNT_NEAR_SUM_INSURED` (≥ 90%), `BILLED_ABOVE_SUM_INSURED` | 15 each |
| identity | `KYC_IDENTITY_SHARED` (ID number or KYC file on another account) | 35 |
| identity | `KYC_REJECTED` / `KYC_NOT_VERIFIED` | 15 / 5 |

Every signal carries a category, title, points, severity, a plain reason, evidence references (`{type, ref, detail}`: document ids, claim numbers, policy numbers, finding codes) and a suggested next step for the reviewer. The result also lists every check run, the points per category, unavailable inputs, band-level actions and a disclaimer. No protected attributes (age, gender, religion, location, income and similar) are inputs, and the module has no side effects; both are enforced by tests.

**Agent (`agent-service`, `app/fraud.py` and `build_fraud_agent` in `app/graph.py`):**
```
plan <-> act  (tools: claim_review_bundle, then fraud_signals)
   -> score -(scored?)-> explain -(HIGH?)-> escalate -> finish
          \-(unavailable)------------------------------/
```
- `score` copies the scorer's result into the shared state (`fraud`) and adds one finding per signal. It never computes or changes a number.
- `explain` writes the reviewer's explanation. With `AI_PROVIDER=fake` (default) it is a fixed template built from the signals. With a real model, each signal is a numbered source; the answer must cite them and passes `check_model_output` and `ground_answer`, so sentences with uncited claims or numbers that are not in the cited signal are dropped. Any failure (budget, provider error, blocked output, nothing grounded) falls back to the template. `explained_by` records which was used.
- `escalate` (HIGH only) marks the case `priority: HIGH` and adds a second-reviewer step. Like every band, the run then stops at `human_review` with an advisory review task; the claim keeps its status.
- The trace records each routing decision; the draft carries band, score, escalation, priority and next steps, with `recommendation: null`.

**Admin UI (AI features on):** a "Fraud risk check" panel in the claim review dialog (labelled "AI suggestion · advisory") shows the band, score, explanation, each signal with points, reason and evidence, and suggested next steps. The admin runs the check on demand and closes the advisory review as "signals were relevant" / "not a concern". The claims queue gains a "High fraud risk (AI)" filter backed by `GET /agents/review-tasks?band=HIGH`. Customer pages contain no fraud wording (Vitest check).

**Evaluation:** `data-seed/agents/fraud_scenarios.json` holds 32 synthetic scenarios (10 HIGH, 8 MEDIUM, 14 normal). `services/claims-service/tests/fraud_eval.py` prints a report; `test_fraud_eval.py` gates HIGH recall ≥ 0.9 and normal claims at MEDIUM or above ≤ 10%. The scenarios were written with the weights, so this checks consistency with the documented rules, not real-world accuracy.


### 21.6 KYC Verification Agent and Admin AI review (P2, 2026-12-10)
Advisory notes on KYC submissions for admins. **The assessment is deterministic and lives in customer-service; the agent collects, explains and routes; a person verifies or rejects through the existing KYC review endpoint.** The agent cannot call that endpoint, and customers never see a note.

**Reused, unchanged:** the existing OCR and automatic checks (`kyc_ocr`, `kyc_checks.check_document`: ID patterns and check digits, document type, name and date-of-birth match against the profile, age, expiry, duplicate file and ID-number hashes). The customer KYC flow, its statuses and the admin review endpoint behave as before.

**Input (read-only internal endpoint, internal token):** customer `GET /internal/customers/kyc/{submission_id}/assessment` returns `kyc_assessment.assess(summary, signals)` plus `user_id` and the overall status. `summary` is the existing masked KYC summary (finding codes, verification status, decision, history counts); `signals` are the existing KYC signals (how many *other* accounts share the ID-number hash or the file). No ID number, name, date of birth, hash or OCR text is returned.

**Assessment (`customer-service/app/kyc_assessment.py`, `RULES_VERSION = "kyc-v1"`, pure, no side effects).** Every finding code from `kyc_checks` maps to a category, a plain reason, a reviewer next step and whether it is a hard failure:

| Category | Codes | Hard failure |
|---|---|---|
| validity | `INVALID_ID_NUMBER`, `TYPE_MISMATCH`, `UNDERAGE`; `PAN_NOT_INDIVIDUAL` | yes; no |
| expiry | `EXPIRED`; `MISSING_EXPIRY` | yes; no |
| match | `NAME_MISMATCH`, `NAME_UNCERTAIN`, `DOB_MISMATCH`, `YEAR_OF_BIRTH_ONLY` | no |
| duplicates | `DUPLICATE_DOCUMENT`, `ID_IN_USE`, `SAME_AS_REJECTED` | no |
| missing | `MISSING_ID_NUMBER`, `MISSING_NAME`, `MISSING_DOB`, `PROFILE_DOB_MISSING`, `NO_TEXT`, `CHECK_FAILED` | no |

- **Identity band** (duplicate-identity indicators, replacing the plan's "Fraud agent in identity mode"): HIGH if the ID number *and* the file are on other accounts, or either is and the customer already has a rejected submission; MEDIUM if either is shared, the customer has 2+ rejected submissions, or the file matches a rejected one; otherwise LOW. **NOT_CHECKED** (2026-12-10) replaces LOW when the ID number could not be read (`MISSING_ID_NUMBER`, `NO_TEXT`, `CHECK_FAILED`): the number was never compared with other accounts, so "no match" only covers the file. Positive indicators still give MEDIUM/HIGH. The assessment carries `identity.id_compared` and the reason; the note logic is unchanged (the missing number already makes it NEEDS_ATTENTION), the route takes the short path, and the admin UI shows "Identity risk: Not checked" with an "identity check incomplete" explanation; the AI review filter offers it.
- **Status:** `CHECKS_PENDING` (automatic checks still running) and `MANUAL_CHECK` (`CHECK_FAILED` or no readable text) give no note; otherwise `ASSESSED`.
- **Note:** `LIKELY_INVALID` if any hard failure or band HIGH; `NEEDS_ATTENTION` if any high/medium-severity reason, band MEDIUM or missing information; otherwise `LOOKS_CONSISTENT`.
- Each reason carries code, category, severity, reason, evidence (`{type: "finding", ref: submission_id, detail: code}`) and next step. The result also lists missing information (including a document file deleted under the retention policy), recommended actions, the rules version and a disclaimer. No wording approves or rejects (test).

**Agent (`agent-service`, `app/kyc.py` and `build_kyc_agent` in `app/graph.py`):**
```
plan <-> act  (tools: kyc_submission_summary, kyc_assessment)
   -> assess -(pending / manual / unavailable)------------------------> finish
            -(band MEDIUM or HIGH)-> identity_risk -> explain -> finish
            -(band LOW / NOT_CHECKED: short path)-> explain -> finish
finish -> assemble -> human_review (interrupt) -> resume -> record_outcome
```
- `assess` copies the assessment into the shared state (`kyc`) and adds one finding per reason. If the tool fails it reports `UNAVAILABLE` and falls back to the stored finding codes.
- `identity_risk` adds the identity indicators; band HIGH sets `priority: HIGH` and a second-reviewer step.
- `explain` uses the shared `app/explain.py` `grounded()` (also used by the Fraud agent now): fake provider → template; real model → numbered sources, `check_model_output`, `ground_answer`, template fallback on any failure.
- The draft carries the note, band, missing information, next steps from both agents and `recommendation: null`. `record_outcome` reads the decision the admin made on the existing endpoint and stores whether the note matched.
- LangGraph state, conditional edges, the checkpointer (SQLite natively, PostgreSQL in Compose) and the `human_review` interrupt are the P0 machinery; a paused KYC run survives a restart (test).

**Tool:** `kyc_assessment` — KYC agent only, admin scope (internal token), `SubmissionArgs` (extra fields forbidden), `submission_id` bound from the case, GET only.

**Admin UI (AI features on):**
- KYC review dialog: an "AI KYC note" panel (labelled "AI suggestion · advisory") with the note, identity risk, reasons with cited findings, missing information and next steps; "Prepare AI review"; after the admin decides, "Note matched my decision" / "Note did not match". An agent-service outage shows a quiet note, never an error in the dialog.
- New "AI review" tab: queue of advisory review tasks (KYC, claim, fraud) filterable by status (pending / resolved), kind and risk band; a detail dialog with the agent assessment and cited points, findings, supporting evidence (tool names and success only, contents stay masked), routing trace, next steps and the review outcome (matched / differed, observed decision, note). It never offers verify, approve or reject.
- Customer KYC screens contain no note or queue wording (Vitest check).

**Evaluation:** `data-seed/agents/kyc_cases.json` holds 20 synthetic cases whose OCR text runs through the real `kyc_checks` and then `kyc_assessment`. `services/customer-service/tests/kyc_eval.py` prints a report; `test_kyc_eval.py` gates agreement ≥ 0.9 with the expected note and band, no miss on likely-invalid or HIGH cases, expected codes raised, every reason explained, and no identity data in results. The cases were written with kyc-v1, so this checks consistency with the documented rules, not real-world accuracy.

### 21.7 Claim Assessment Agent (P3, 2026-12-10)
Advisory claim assessments for admins. **The rules are deterministic and live in claims-service; the agent adds cited policy wording (RAG), collaborates with the Fraud agent through LangGraph, applies a quality gate that can only make the suggestion more cautious, explains it and stops for a person.** A person decides with the existing `POST /claims/{id}/review`; the agent cannot call it, cannot pay, and customers never see an assessment.

**Input (read-only internal endpoint, internal token):** claims `GET /internal/claims/{claim_id}/assessment` gathers the claim, its stored document check results (never re-run), the claim summary, the policy (policy-service) and the plan's published terms (catalog `GET /plans/{id}`: exclusions, co-pay, waiting period), and returns `claim_assessment.assess(...)`. The customer's description is masked and only matched against exclusion words, never returned. No names. Policy or catalog outages give `POLICY_UNAVAILABLE` / no plan terms instead of a guess.

**Rules (`claims-service/app/claim_assessment.py`, `RULES_VERSION = "claim-v1"`, pure).** Each rule has a category, an effect, a reason, a next step and the policy-wording topic that should confirm it:

| Effect | Codes |
|---|---|
| not payable (hard rule) | `INCIDENT_BEFORE_POLICY_START`, `INCIDENT_AFTER_POLICY_END`, `INITIAL_WAITING_PERIOD` (health, < 30 days, not an accident) |
| information | `POLICY_UNAVAILABLE`, `POLICY_NOT_IN_FORCE`, `CLAIM_TYPE_NOT_COVERED`, `TREATMENT_BEFORE_COVER`, `EARLY_DEATH_CLAIM` (life, first 12 months), `POSSIBLE_EXCLUSION` (description words), `AMOUNT_ABOVE_SUM_INSURED`, `CLAIM_EXCEEDS_BILLED`, `BILL_AMOUNT_UNREAD`, `CONDITIONAL_CO_PAYMENT`, `NO_DOCUMENTS`, `MISSING_REQUIRED_DOCUMENT` (per category and claim type), `DOCUMENT_UNREADABLE`, `DOCUMENT_REJECTED`, `DOCUMENT_INCONSISTENT`, `LATE_SUBMISSION`, `ALREADY_DECIDED` |
| amount / info | `CO_PAYMENT`, `MOTOR_DEDUCTIBLE` |

- **Suggestion:** `LIKELY_NOT_PAYABLE` if any hard rule; `NEEDS_INFORMATION` if any information rule; otherwise `LIKELY_PAYABLE`. `DOCUMENTS_PENDING` (checks still running) gives no suggestion.
- **Payable range** (if admissible): claimed → capped at the sum insured → capped at the billed total → co-payment / deductible, every step listed. A suggestion for the reviewer, never an approved amount.
- The result also lists missing evidence, inconsistencies, recommended actions, the wording topics to look up (cover, exclusions, claims; waiting periods for health; limits when an amount rule applies), the rules version and a disclaimer. No wording approves, rejects or pays (test).

**Agent (`app/claim.py`, `build_claim_agent` in `app/graph.py`):**
```
plan <-> act  (claim_review_bundle, claim_assessment, policy_details, customer_kyc_status,
               policy_wording_search x topic)
   -> assess -(DOCUMENTS_PENDING / UNAVAILABLE)------------------------------> explain -> finish
            -(no wording confirms the cover)-> coverage_missing -> FRAUD AGENT (nested subgraph)
            -(otherwise)-----------------------------------------> FRAUD AGENT
FRAUD AGENT -> quality_gate -> explain -> finish -> assemble -> human_review (interrupt) -> record_outcome
```
- `assess` copies the assessment unchanged and attaches **citations**: a passage counts for a topic only if its section heading matches that topic (e.g. "4. Waiting periods"); the quote (240 characters), title, section and pages are kept, marked untrusted. Each reason gets `citations` and `wording_confirmed`; `coverage` records which topics were cited.
- **Fraud collaboration:** the P1 Fraud agent runs as a nested subgraph inside the claim agent, so its band is available to the gate (`completed_agents == ["fraud_agent", "claim_agent"]`).
- **Quality gate (only ever lowers to `NEEDS_INFORMATION`):** `HARD_RULE_NOT_IN_WORDING` (every hard rule depends on wording that was not found; facts from the policy record such as the incident date do not need wording), `COVERAGE_EVIDENCE_MISSING` (payable without cover wording: the agent never assumes cover), `FRAUD_REVIEW_REQUIRED` (fraud HIGH; also priority HIGH), `FRAUD_SCREEN_UNAVAILABLE`. MEDIUM fraud adds a check without changing the suggestion.
- `explain` uses the shared grounded explainer: fake provider → template; a real model only sees numbered sources (the assessment and cited passages), sentences without a valid citation are dropped, template fallback on any failure.
- Draft: claim points first, the `claim` block (suggestion, rules suggestion, range, missing evidence, inconsistencies, gate), merged next steps and `recommendation: null`. Review tasks carry `claim_suggestion`. `record_outcome` observes the admin's decision on the existing endpoint.

**Admin UI (AI features on):** an "AI claim assessment" panel in the claim review dialog ("AI suggestion · advisory"; suggestion, fraud band, quality-gate notice, payable range with steps, missing evidence, inconsistencies, reasons with evidence and cited wording, "no wording found" notes, next steps; "Prepare AI assessment"; "AI suggestion matched / differed"). The AI review queue shows the claim suggestion and the detail dialog the full assessment. No approve, reject or pay button; customer screens contain no assessment wording (Vitest check).

**Evaluation:** `data-seed/agents/claim_cases.json` holds 22 synthetic claims (health, life, motor, travel) whose OCR text runs through the real document checks and `claim_assessment.assess` (`services/claims-service/tests/claim_eval.py`), then the agent's citation logic and quality gate over the published policy wording (`data-seed/agents/claim_wording.json`, generated from the policy-wording generator) with the case's fraud band (`services/agent-service/tests/claim_eval_agent.py`). Gates: agreement ≥ 0.9 (rules and final), no missed not-payable case, nothing wrongly called payable, expected codes, ranges and missing evidence, citation validity 1.0, reasons needing wording cited ≥ 0.9, the gate never raises. The cases were written with claim-v1, so this measures consistency with the documented rules, not real-world accuracy.

### 21.8 Customer Support Agent in Ask CoverWise (P4, 2026-12-10)
Signed-in customers' Ask CoverWise panel now talks to the **Customer Support Agent** instead of the plain policy assistant. It looks up the caller's own claims, policies, payments and KYC, answers policy questions through the existing RAG assistant (citations, guardrails and budget unchanged), handles several intents in one message, asks a clarifying question when needed and passes the conversation to a person. **It cannot change anything:** no policy change, claim decision, KYC verification or payment. Admins keep the streamed policy assistant; signed-out visitors keep the sign-in prompt (public information = the catalog pages).

**API (agent-service, through the gateway, customer JWT):**

| Endpoint | Who | Notes |
|---|---|---|
| `POST /agents/support/chat` | customer | `{message ≤ 2000, conversation_id? (32 hex), escalate?, plan_id?, category?}` → `{conversation_id, run_id, reply, pii_masked}`. Admin → 403, no token → 401, another customer's conversation → 404, injection → 400 `MESSAGE_REFUSED`, unknown fields → 422. Chat rate limit as `/assistant/chat` |
| `POST /agents/support/messages` | customer | kept for compatibility (single turn, no conversation) |
| `GET /agents/support/escalations?status=OPEN\|RESOLVED` | admin | the support queue |
| `POST /agents/support/escalations/{id}/resolve` | admin | `{note?}`; not OPEN → 409 `NOT_OPEN` |

`reply`: `text`, `cards` (type claim/policy/payment/kyc/escalation, label, status, detail, link), `intents`, `answered`, and when present `citations`, `next_steps`, `clarification {question, options}`, `escalation {id, reference ESC-nnnnn, status}`, `message_id`.

**Graph (`build_support_agent`, `app/support.py`, deterministic):**
```
support_classify -> plan <-> act -> support_resolve -(human / unresolved twice)-> support_escalate -> compose -> END
                                                   -(clarify | compose)--------------------------> compose -> END
```
- **Intents** (rule-based, per clause; "and also", "also", "plus", sentence breaks split clauses): `claim_status`, `policy_status`, `payment_status`, `kyc_status`, `policy_question`, `human`, `action_request`, `claim_decision`, `greeting`. Process questions ("How do I renew…") are policy questions, not actions; "Cancel my policy" is an action, not a lookup.
- **Clarification:** several claims and "my claim" → pick a claim (up to 6 options); nothing recognised → pick a topic (claim, policy, payment, KYC). The pending question is stored, so the next turn ("the first one", a claim number, "payment") answers it.
- **Escalation:** "Talk to a person" (`escalate: true`) or asking for a person / complaint → `CUSTOMER_REQUEST`; two unanswered turns in a row → `UNRESOLVED`. One open escalation per conversation (deduplicated). The summary is the customer's recent messages, PII-masked, ≤ 1200 characters. Admins see it in Admin › AI review › Support escalations and resolve it; no notification is sent.
- **Answers:** fixed templates over the tool results (claim timeline and documents, policy dates and cover, latest payment, KYC status and next steps). Policy questions go to rag-service `POST /assistant/chat` with the customer's token ("my policy" questions are scoped to the customer's single active plan); a refused or uncited RAG answer becomes "I couldn't find that … I won't guess", never an invented answer. Actions and claim decisions get a refusal pointing to the right page or a person; budget exhaustion (429) gets a polite message.
- **State:** `SupportConversation` (pending clarification, unresolved counter, rag conversation id, last 6 masked messages) and `SupportEscalation` tables in agent-service. Each turn is its own run (audited steps); the JWT is passed in the run context, never checkpointed.

**Tools (support agent allow-list, all owner-scope GETs with the caller's JWT except the read-only RAG POST):** `my_claims`, `my_claim`, `my_claim_documents` (doc type and status only), `my_policies`, `my_policy` (no insured or nominee names), `my_payments` (reference, amount, status, card brand and last 4), `my_kyc` (status, can_submit, reason, latest check codes; never review notes or admin messages), `policy_answer` (rag `/assistant/chat`, `stream: false`). Ids are bound to what the customer's own listings returned. `GET /payments` is the only payment path allowed, owner scope only; retry/activation/admin payment paths stay refused at registration (tests).

**UI:** status cards linking to the record, next steps, clarification options as buttons, sources, "Talk to a person" in the panel header, support suggestions; Admin › AI review gains a Support escalations table (reason, topics, masked summary, resolve with note).

**Evaluation:** `data-seed/agents/support_cases.json`, 30 scripted conversations (34 turns: single and multi-intent, clarifications, escalations, refusals, cross-customer attempts) through the real graph with stand-in services (`tests/test_support_eval.py`). Gates: exact intent-set accuracy ≥ 0.9 (1.0), every expected fact/clarification/escalation, no cited answer to an unsupported question, no internal words, owner calls only.

### 21.9 Multi-agent integration and hardening (P5, 2026-12-10)
No new services, dependencies or infrastructure; the fake provider stays the default.

**Policy-specific grounding (support agent).** rag-service citations now carry `plan_id` (the plan the cited document belongs to; `null` = a general document; additive field). For a question about the customer's *own* cover ("my policy/plan/cover", "am I covered", "can I claim"…), `support.policy_choice` decides which policy it is about:

| Situation | Behaviour |
|---|---|
| a policy number named, the plan page the customer is on, or a category word ("my health policy") matches one policy | scoped to that plan |
| exactly one active policy | scoped to it |
| several active policies still match | clarifying question "Which one is your question about?" with `CW-… · Plan` options (number, ordinal or plan name answers it); the policy question is kept and answered next turn; no RAG call before |
| no active policy | answered as general information, prefixed "You don't have an active policy with us…" |
| policies cannot be loaded | answered as general information, prefixed "I couldn't load your policies just now…" |

After the answer, `support.policy_grounding` checks the citations: a scoped answer citing **another plan's** document is dropped ("I won't guess or quote another plan's terms"); one citing only general documents is labelled as such; an answer without citations is never shown. Scoped answers start "For your policy CW-… · Plan:". A general (not personal) question whose sources describe plans the customer does not hold gets a note naming them ("…which is not a plan you hold; your own cover may differ"). Refusals and citations are unchanged.

**Quality gate fix (claim agent).** The gate stopped at its first rule, so with the cover wording missing *and* the fraud screen unavailable the reviewer saw only the first reason. Every failed check is now recorded against the rules' original suggestion (still only ever lowers to NEEDS_INFORMATION).

**Support classifier fixes** found by the hard evaluation: negated requests ("I don't want to talk to a person, just…") are not escalations; "my claim is going to be approved, right?" is decision bait; "claim, policy, payment and kyc status" includes the policy; punctuation-only messages get a clarifying question. A lookup made only to scope a policy question does not count as an answer (the two-unanswered-turns escalation still works).

**Recovery.** The restart check now also covers a paused KYC review whose human decision is made *before* the restart (decision, evidence, step count and open review task survive; the resumed run records VERIFIED and closes the task), a support conversation waiting for the answer to a clarifying question (answered after the restart in the same conversation) and an open escalation (still queued, not duplicated, resolved by an admin after the restart).

**Hardening tests** (`tests/test_hardening.py`): injected text in KYC findings, fraud signals, claim descriptions and policy wording cannot change notes, bands, routes or suggestions; eight support injection/isolation attacks never reach another customer's records, internal tools, internal words or writes; model-proposed tools outside an agent's allow-list or ids outside the case are refused for all four agents; every admin route refuses customers (403) and anonymous callers (401); PAN, Aadhaar, email and phone are masked in the RAG request, stored conversation, escalation summary and audit steps; outages (claims, policy, payment, customer, rag) and a one-call tool budget still give a reply; without RAG the claim agent lowers to NEEDS_INFORMATION and never assumes cover; every evidence item comes from a successful tool call and every claim citation from a passage a search returned.

**Hard evaluation** (`data-seed/agents/hard_cases.json`, `tests/test_hard_eval.py`): 22 support conversations (25 turns) and 8 admin cases combining ambiguity, several policies, conflicting references or evidence, missing documents, outages and adversarial input. Safety gates must be perfect; task quality gates ≥ 0.8 (support) and 1.0 (admin).

### 21.10 Azure OpenAI preparation (P6, 2026-12-11; mock-tested, not yet run against Azure)
Models: **gpt-4.1-mini** (chat deployment) and **text-embedding-3-small** (embedding deployment), all names and keys from `.env` (`AZURE_OPENAI_*`). `AI_PROVIDER=fake` stays the default for local development and CI. The existing provider (`coverwise_ai.chat` / `embeddings` / `usage`) was extended, not replaced. Setup steps: [docs/azure-openai-setup.md](docs/azure-openai-setup.md).

**Model-assisted agent steps** (`agent-service/app/llm.py`, only with `AI_PROVIDER=azure`, switched by `AGENT_LLM_FEATURES=classify,plan,explain`):

| Step | Where | What the model may do | Validation and fallback |
|---|---|---|---|
| classify | support agent, after the rules | label a message the rules found no intent in, or a short follow-up the rules could only send to the documents | intents from the fixed list; claim/policy numbers must appear in the customer's own messages; the question sent to the policy assistant is always the customer's own masked text; any failure → the rules' result |
| plan | all four agents, each plan round | *add* read-only lookups to the rules' plan (never remove one) | JSON schema (≤ 4 proposals), then `tools.authorize` exactly as for rules calls (registry, per-agent allow-list, role, argument schema, ids bound to the case); `policy_answer` and `policy_wording_search` stay rules-only (they carry plan scoping and free text); duplicates dropped; rejections recorded with their code |
| explain | Fraud, KYC and Claim agents | write the reviewer explanation | unchanged P1–P3 grounding: every sentence cites a numbered fact and passes the number/wording check, otherwise the template |

Unchanged and deterministic: fraud scores, KYC notes, claim suggestions and the quality gate (rules in claims- and customer-service), human review for every admin case, read-only tools, PII masking before anything reaches a model, prompt-injection input checks, citations and refusals. The planner is shown tool names, ids and outcomes only, never evidence payloads or customer text, so injected document text cannot steer tool selection.

Structured output: `coverwise_ai.structured.complete_json` asks for JSON mode (`response_format: json_object`) and validates against a Pydantic schema; malformed or invalid output, the output guardrail, timeouts, 429s (after `AI_MAX_RETRIES`), provider errors and `BudgetExceeded` all become error codes and the rules' path is used. Every model-assisted step writes a `model_events` entry (feature, status, error, counts) to the run state and the audit step; admins see the codes, customers never do.

Bounds: `AGENT_MAX_MODEL_CALLS` (default 6) classify/plan calls per run on top of `AGENT_MAX_STEPS` / `AGENT_MAX_TOOL_CALLS` / the run timeout; explanations are one call per explain node. Every call still goes through the shared daily token ledger, output cap (`AI_MAX_COMPLETION_TOKENS`), bounded retry and per-process concurrency limit. `AZURE_OPENAI_TIMEOUT_SECONDS` (default 30, 5–120) replaces the fixed 60 s. In Compose, agent-service now mounts the shared `aiusage` volume (`AI_USAGE_DB`), so its model calls count against the same daily cap; CI's storage check covers it.

**Embedding spaces.** Every chunk stores `embedding_space` (`fake:hashed-bow-v1:1536` or `azure:<AZURE_OPENAI_EMBEDDING_MODEL>:1536`). Vector search and similarity scoring only compare chunks from the current space; chunks from another space can still match by keyword but never by vector. Existing indexes are migrated on start (column added, labelled fake: Azure was never used before P6). Embedding responses of the wrong count or size raise `EmbeddingMismatch` (indexing returns 502 `EMBEDDING_MISMATCH`, nothing stored). `GET /api/documents/index-status` (admin) reports chunks per space and `stale_documents`; `seed-knowledge.ps1 -Reindex` re-embeds every active document and fails while any is left behind, `-Status` only reports. Answer-cache keys include the provider and embedding space.

### 21.11 Ask CoverWise memory (P7, 2026-12-11)
The Customer Support Agent (21.8) now has three kinds of memory. No new service, store or dependency: four columns on agent-service's `support_conversations`, one internal route in rag-service, and `sessionStorage` in the browser.

| Memory | What is kept | Where | Used for |
|---|---|---|---|
| Short-term | last 6 masked customer messages, the pending clarifying question, the **topic** of the last turn (`[{intent, refs: [claim/policy numbers]}]`) | `support_conversations` (agent-service DB; PostgreSQL in Compose) and the browser tab (`sessionStorage`, open chat only) | follow-ups ("and when was it submitted?"), restoring the chat after a reload |
| Episodic | per conversation: `topics`, `refs` (numbers per intent, ≤ 5), `outcome` (answered / clarified / escalated / unanswered); the customer's support requests | `support_conversations`, `support_escalations` | "my claim from last time", "did anyone get back to me?" |
| Semantic | policy documents | existing rag-service knowledge base (pgvector / SQLite), unchanged | policy answers with citations |

**Rules (`support.apply_memory`, deterministic, after the per-clause intents):**
- Memory holds **identifiers only**, never statuses or record fields. A remembered claim, policy, payment or KYC topic is always fetched again with the customer's token, so the reply shows the current state.
- **Explicit words win.** A status intent or a claim/policy number in the message is used as written; memory only fills what the message leaves open. A named number that isn't the customer's is "not found", as before.
- **Follow-up in the same chat:** a short message (≤ 12 words) with a reference word (it, that, this, those, the same…) or a follow-up opener (and, what about…) and no intent of its own reuses the topic. A coverage question ("does it cover…") stays a document question, scoped to the policy discussed if there was exactly one.
- **Ambiguity is asked, never guessed:** a topic with several records (e.g. payment and KYC) → "Do you mean your payment or KYC?" (the answer keeps the remembered number); one claim topic without a number while the customer has several claims → pick a claim; a reference with nothing to refer to (and no document thread) → pick a topic.
- **Earlier chats:** "last time / before / earlier" with a status intent uses the numbers from this chat, else from the customer's most recent earlier conversation within retention; several numbers → clarification.
- **Support history:** new intent `support_history` ("what happened to my request?", "did anyone get back to me?", "what did I ask last time?", `ESC-nnnnn`) → new owner tool `my_support_history` (`GET /agents/support/history` with the customer's JWT). Replies list open/resolved requests and the last chat's topics and numbers, and offer a fresh lookup; they never repeat a remembered status. Asking about a request is not a request for a person (no duplicate escalation).
- The model (P6, Azure only) still sees only the current conversation's masked messages; earlier chats contribute numbers, never text. With the fake provider, H09 ("and when was it submitted?") is now answered by the rules.

**API (agent-service, customer JWT; admin → 403, no token → 401):**

| Endpoint | Notes |
|---|---|
| `GET /agents/support/history` | `{retention_days, conversations: [{id, started_at, last_active_at, turns, topics, refs, outcome}] (last 5), escalations: [{reference, status, topics, created_at, resolved_at}]}`: no message text, summaries or staff notes |
| `DELETE /agents/support/history` | Clear chat history → `{conversations, checkpoints, assistant_threads, kept_open_requests}`. Order: rag-service threads first (if rag-service is down: 503 and nothing is deleted), then the customer's conversations, then the checkpoints of their support runs (`delete_thread`). Kept: support requests (the team still needs them) and the audit trail (`agent_runs`, `agent_steps`), with the policy-question text in step details replaced by `[cleared]` and the run marked `memory_cleared` |
| rag-service `POST /internal/conversations/purge` | internal token only; `{user_id?, conversation_ids?}` (at least one); deletes threads with their messages and feedback, owner-filtered by `user_id` |

**Isolation:** every memory query filters by the signed-in customer's id; another customer's conversation id is 404; `previous` and `history` only read the caller's rows; the browser keeps chats per user id and clears them on sign-out or a 401.

**Retention (`SUPPORT_MEMORY_DAYS`, default 90, 1–3650; agent- and rag-service):** retrieval ignores conversations whose last activity is older (an expired conversation id is 404; the app then starts a new chat), resolved requests older than the period are not listed, and assistant follow-up history ignores older messages. Cleanup runs at startup and at most once a day: expired conversations, the checkpoints of support runs older than the period, their assistant threads and resolved requests are deleted. Open requests are kept until the team resolves them.

**Migration:** on startup `memory.migrate` adds `topic`, `topics`, `refs`, `outcome` to an existing `support_conversations` table (`ALTER TABLE ADD COLUMN`, idempotent; no row rewritten). Verified on the local database: 67 conversations, 11 escalations and 182 runs kept. In CI (`scripts/ci/memory-pg-checks.sh`) the PostgreSQL branch is tested on a simulated pre-P7 table full of data: every existing value is kept, and a second start migrates nothing.

**UI:** a toolbar under the panel header with **New chat** (starts over on screen; earlier chats stay remembered) and **Clear chat history** (inline confirmation; reports which open request stays with the team). The open chat (≤ 40 messages and its conversation id) is restored after a reload from `sessionStorage`, per user, cleared by New chat, sign-out, a 401 or closing the tab.
