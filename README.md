# CoverWise — Insurance Marketplace with an AI Policy Assistant

CoverWise is a **fictional** insurance marketplace, inspired by aggregator sites, where customers browse, compare, quote, buy and claim against health, life, motor and travel plans from multiple (fictional) providers. Administrators manage the catalog and review claims. The `feature/enterprise-ai` branch adds an **AI Policy Assistant** that answers coverage questions from policy documents, with page citations.

All companies, plans, people, documents and payments are made up. Payments are simulated with test cards.

- **Core platform:** 8 FastAPI microservices, an API Gateway and a React/Vite frontend
- **AI Phase 1:** 2 more services (`document-service`, `rag-service`) plus a shared `coverwise_ai` library
- **Security:** JWT auth (Argon2id hashing), role-based access, ownership checks, one database per service
- **Docs:** [ARCHITECTURE.md](ARCHITECTURE.md) · [AGENT.md](AGENT.md) · [HARNESS.md](HARNESS.md) · [TASKS.md](TASKS.md) · [Enterprise AI architecture & roadmap](docs/enterprise-ai-architecture.html) · [architecture diagram](docs/coverwise-enterprise-architecture.png)

## Status
| Area | Status |
|---|---|
| Core marketplace: register/login, profile, catalog, compare, quotes, purchase, simulated payments, claims, notifications, admin | ✅ Implemented and tested |
| AI Phase 1: document upload and ingestion, hybrid retrieval (vector + keyword), Policy Assistant with citations, Knowledge base admin | ✅ Implemented and tested **offline** with deterministic fake AI providers |
| Claim supporting documents: upload (PDF/JPG/PNG), local OCR (Tesseract) checks, flags with reasons, admin verification | ✅ Implemented and tested locally (no cloud services, no cost) |
| pgvector (PostgreSQL 16 + HNSW + full-text) code path | ✅ Verified in an isolated test container (23/23 tests) |
| Azure OpenAI cost guards: daily token cap, retry and concurrency accounting, output cap | ✅ Implemented and tested offline |
| **Real Azure OpenAI** (gpt-4.1-mini + text-embedding-3-small) | ⏳ **Pending.** Code is ready and tested with mocked Azure responses (P6); the Azure resource and deployments haven't been created yet. Setup: [docs/azure-openai-setup.md](docs/azure-openai-setup.md) |
| Multi-agent AI (LangGraph agent-service): Fraud Detection, KYC Verification, Claim Assessment and Customer Support agents, human review, checkpointing, hardening | ✅ Implemented and tested offline with the fake provider (P0–P5); advisory only, a person decides |
| CI/CD (GitHub Actions: lint, tests, 14 image builds and scans, live Compose tests, restart recovery) | ✅ Running on `main`; image publishing switched off (`CI_PUBLISH=false`) |
| Model-assisted agents (P6: intent fallback, validated tool proposals, grounded explanations) | ✅ Implemented and mock-tested; ⏳ real-model verification pending |
| Ask CoverWise memory (P7: follow-ups, earlier chats and support history, New chat / Clear chat history, 90-day retention) | ✅ Implemented and tested locally with the fake provider; ⏳ PostgreSQL/CI run after an approved push |

## Architecture
```
React (Vite) :5173 ──► API Gateway :8000 ──► auth :8001  customer :8002  catalog :8003  quote :8004
                       (CORS, JWT check,      policy :8005  payment :8006  claims :8007  notification :8008
                        routing, /internal    document :8009 (PDF upload, extraction, chunking)
                        blocked, SSE)         rag :8010 (knowledge index, hybrid search, Policy Assistant)
Each service owns its database: SQLite files locally, PostgreSQL (+ pgvector for rag) in containers.
```
Full details: [ARCHITECTURE.md](ARCHITECTURE.md) (§15 covers the AI services).

## Technology stack
| Layer | Tech |
|---|---|
| Frontend | React 18, Vite 6, React Router, plain CSS, Vitest, ESLint |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Pydantic v2, PyJWT, pwdlib (Argon2id), httpx, Pytest, Ruff |
| AI | `openai` SDK (Azure OpenAI), pgvector, pypdf, pdfplumber, numpy; deterministic fake providers for offline use |
| Data | SQLite (local, one file per service, FTS5 for keyword search) · PostgreSQL 16 + pgvector (containers) |
| Ops | PowerShell harness scripts, Dockerfiles, Docker Compose |

## Prerequisites
- Windows PowerShell 5.1+
- Python **3.12** (via `py -3.12`)
- Node.js 20+ and npm
- Git
- Docker + Compose, only for containerized mode or the pgvector test stack
- Optional: [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) 5.x for claim-document checks. It is free and local.
  - On Windows it's found in `C:\Program Files\Tesseract-OCR` or on `PATH`; otherwise set `TESSERACT_CMD`.
  - Without it, uploaded documents simply go to manual review.
  - The claims Docker image installs it automatically.

No Azure account is needed for local development or the tests.

## Local setup (native, no Docker needed)
```powershell
.\scripts\setup.ps1
```
This:
- creates `.venv` and installs the Python dependencies;
- runs `npm install` in `frontend/`;
- creates a **git-ignored** `.env` from `.env.example` with freshly generated secrets **and random demo passwords**, printing the demo logins once.

Each service runs as a Uvicorn process with its own SQLite database (`data/<service>.db`); the frontend runs on the Vite dev server.

## Start / stop / monitor
```powershell
.\scripts\start.ps1
```
```powershell
.\scripts\seed-knowledge.ps1
```
```powershell
.\scripts\status.ps1 -Watch
```
```powershell
.\scripts\stop.ps1
```
`seed-knowledge.ps1` uploads the 18 fictional policy PDFs in `data-seed/knowledge/` so the assistant has documents to answer from.

Logs are in `logs\<service>.log` (JSON) and `logs\<service>.err.log`. To reset all data, stop the stack and delete the `data` folder; it is recreated and re-seeded on start.

## Service URLs
| Component | URL | Swagger / OpenAPI |
|---|---|---|
| Frontend | http://localhost:5173 | — |
| API Gateway | http://localhost:8000 (`/api/...`) | http://localhost:8000/docs · `/health/services` |
| auth / customer / catalog / quote | :8001 / :8002 / :8003 / :8004 | `http://localhost:800X/docs` |
| policy / payment / claims / notification | :8005 / :8006 / :8007 / :8008 | `http://localhost:800X/docs` |
| document-service / rag-service (AI) | :8009 / :8010 | `http://localhost:8009/docs`, `http://localhost:8010/docs` |
| PostgreSQL (compose only) | localhost:5433 | — |

## Local demo logins (fictional, local only)
`admin@coverwise.test` (admin) and `demo@coverwise.test` (customer). Their **passwords are random per install**: `setup.ps1` prints them, and they are stored only in your local `.env`. To show them again:
```powershell
Select-String -Path .env -Pattern '^(ADMIN|DEMO)_'
```
To change them, edit `.env`, then stop the stack, delete `data\auth.db` and start again. Never reuse demo passwords on a real deployment; set strong `ADMIN_PASSWORD` / `DEMO_PASSWORD` values in that environment's own `.env`.

**Simulated payment test cards** (any future expiry, any 3-digit CVV):
`4111 1111 1111 1111` (Visa, approved) · `5555 5555 5555 4444` (Mastercard, approved) · `4000 0000 0000 0002` (declined)

## Claim supporting documents
**Customers:**
- Attach up to **5 documents** (PDF, JPG, JPEG or PNG, **≤ 5 MB each**) when submitting a claim, or later while it is open.
- See each document's status: *Checking…*, *Checks passed*, *Manual review* or *Flagged*, with the reasons.

**Automatic checks** (local, free):
- The claims service reads text from the PDF text layer, or with Tesseract OCR for scans and photos.
- It extracts the patient/customer name, invoice number, date, provider and billed amount.
- It cross-checks them against the policy and claim: name, policy start, incident date, sum insured, billed total vs. claimed.
- It detects duplicate files and reused invoice numbers across claims.

**Admins** (**Admin › Claims**):
- View and download every document, with the extracted data, findings and OCR text.
- Mark documents verified or rejected, or re-run the checks.
- Approve or reject the claim as before.

**Safeguards:**
- The checks **never decide a claim** and are **not proof of authenticity**.
- Every upload is validated: type allow-list, file signature, size, full parse, no scripts/embedded files/encryption in PDFs.
- Files are stored under random names (Docker volume `claimdocs` in containers) and always downloaded as attachments.

Details: [ARCHITECTURE.md §16](ARCHITECTURE.md).

## Digital KYC (simulated)
> **Simulated verification for a fictional demo.** This is not an official government identity verification and is not connected to UIDAI, the Income Tax Department, Passport Seva or Parivahan. Use fictional documents only.

**Customers** (**Profile › Identity verification**):
- Upload one identity document: PAN, Aadhaar, passport or driving licence (PDF, JPG or PNG, ≤ 5 MB). Consent is required.
- Local checks read the ID number, name, date of birth and expiry. They validate the number's format (and the Aadhaar checksum) and compare the details with the profile.
- The customer sees *Checking…*, then *Under review*, then *Verified* or *Rejected* (with the reviewer's note); a rejected customer can resubmit.
- Name and date of birth are locked while KYC is open.

**Admins** (**Admin › KYC**): review the extracted details against the profile, the findings and a masked OCR preview; download the file; verify or reject (a note is required to reject); re-run the checks.

**Privacy:**
- Files are encrypted at rest (AES-256-GCM) and stored without their original file names.
- Files and OCR text are deleted 30 days after a rejection or 365 days after acceptance.
- Admin views and downloads are logged.
- ID numbers are stored masked (last 4) with a keyed hash for duplicate detection, never in full.

 The automatic checks never verify anyone; only an admin can. Use fictional documents only. Details: [ARCHITECTURE.md §17](ARCHITECTURE.md).

## Security guardrails and grounded answers
- **Rate limits** at the gateway (login, registration, chat, uploads, general) return 429 with `Retry-After`. Accounts lock for 15 minutes after 5 wrong passwords.
- **Security headers** are added, and API responses are never cached.
- **The Policy Assistant:**
  - refuses obfuscated prompt injection, requests for other customers' data, account-specific questions, claim-decision predictions and financial or legal advice;
  - removes injected document text before the model sees it;
  - masks personal identifiers in questions, answers and logs.
- **Answers keep only sentences** that cite a document and whose numbers and wording appear in it. Otherwise the assistant says it couldn't find the answer.

Details: [ARCHITECTURE.md §18–19](ARCHITECTURE.md).

## AI Policy Assistant
Customers click **Ask CoverWise** to ask about coverage, waiting periods, exclusions and claims. Answers come only from uploaded documents, with citation chips; otherwise the assistant says the documents don't cover it. On a plan page, answers are limited to that plan's documents and the general guides. Admins upload and manage documents in **Admin › Knowledge base**.

**Safeguards:**
- Customers can only retrieve customer-visible documents.
- Every answer is checked for valid citations.
- Prompt-injection attempts are refused, and suspicious document text is never retrieved.
- Personal identifiers (card, Aadhaar, PAN, email, phone) are masked before storage or caching.
- Answers containing personal data are never cached.

**AI providers.** `AI_PROVIDER=fake` (default) uses deterministic offline models, so there is no cost and no network. To use Azure OpenAI once its resource exists (full guide: [docs/azure-openai-setup.md](docs/azure-openai-setup.md)):
1. Set `AI_PROVIDER=azure` and the `AZURE_OPENAI_*` variables in your local `.env`. Never commit keys.
2. Run `.\scripts\check-azure-openai.ps1`.
3. Restart, then run `.\scripts\seed-knowledge.ps1 -Reindex` to rebuild the embeddings. It fails while any document is still embedded by the previous model; vectors from different models are never compared.

**Cost guards** (Azure only):
- **Daily cap:** `AI_DAILY_TOKEN_LIMIT=100000` per UTC day.
- **Shared ledger:** every attempt reserves its worst case in a ledger that all local services share, including retries and concurrent requests.
- **Per-call limits:** 500 output tokens, and at most 2 concurrent calls per service.
- **Worst case:** about $0.16/day if the whole cap went to gpt-4.1-mini output ($0.40 in / $1.60 out per 1M tokens, Global Standard).

**Switching models** needs only `.env` changes:
- the deployment name;
- `AZURE_OPENAI_REASONING_EFFORT`, for reasoning models such as gpt-5.x;
- `AZURE_OPENAI_TEMPERATURE`, for non-reasoning models;
- `AZURE_OPENAI_TOKEN_PARAM`;
- the `AI_PRICE_*` values.

Microsoft lists gpt-4.1-mini as deprecated, retiring 2027-04-14, so plan to switch before then. See `.env.example`.
- **When the cap is reached:** the API returns `429 AI_BUDGET_EXCEEDED` instead of calling Azure.
- **Monitoring:** `.\scripts\ai-usage.ps1` shows today's tokens and estimated cost.

## Multi-agent AI (LangGraph)
`agent-service` runs four agents with LangGraph (shared state, tool calling, conditional routing, checkpointing). They only read, never decide: every admin case stops for a person, who decides on the existing KYC or claim screens.
- **Fraud Detection** and **KYC Verification**: deterministic scores and notes from claims-service and customer-service, explained with their evidence.
- **Claim Assessment**: deterministic rules plus cited policy wording; the Fraud agent runs inside it; a quality gate can only make the suggestion more cautious.
- **Customer Support** (in **Ask CoverWise** for signed-in customers): the customer's own claims, policies, payments and KYC; policy answers with citations from *their* plan's documents (it asks which policy when several match); clarifying questions; **Talk to a person** escalations, resolved in **Admin › AI review**. It cannot change anything.
Admins review agent work in **Admin › AI review**. Details: [ARCHITECTURE.md §21](ARCHITECTURE.md), plan: [docs/multi-agent-langgraph-plan.md](docs/multi-agent-langgraph-plan.md).

## Testing
```powershell
.\scripts\lint.ps1
```
```powershell
.\scripts\test.ps1
```
```powershell
.\scripts\e2e.ps1
```
```powershell
.\scripts\ai-eval.ps1
```
| Script | What it runs | Last result |
|---|---|---|
| `lint.ps1` | Ruff + ESLint | 0 errors |
| `test.ps1` | Unit tests: 13 pytest suites (agent-service includes the agent evaluations) + offline contract tests + Vitest (no running stack needed) | 673 backend + 123 contract + 116 frontend passed |
| `e2e.ps1` | Live contract, authorization and end-to-end journeys, including the Policy Assistant, claim documents, KYC, the four agents, chat memory, rate limits and lockout | 175 passed, 8 skipped (restart phases, run around a restart) |
| `ai-eval.ps1 [-Answers]` | Retrieval evaluation on 67 golden questions plus an access-leak probe. `-Answers` adds the answer evaluation (grounding, citations, 10 refusal cases) | hit@1 0.985, recall@6 1.00, 0 leaks; answers: citation accuracy 0.97, refusals 10/10 (fake provider) |
| `scripts/vm/run-pgvector-tests.sh` | rag-service suite against isolated PostgreSQL + pgvector (Linux host with Docker) | 23 passed |

Details in [HARNESS.md](HARNESS.md).

## Containerized mode
```powershell
docker compose --env-file .env up --build -d
```
```powershell
docker compose down
```
`docker-compose.yml` runs the core platform with PostgreSQL (one database + restricted user per service). `docker-compose.ai-test.yml` is a separate, isolated stack (pgvector + test runner, localhost-only port, resource limits) used to verify the pgvector path.

**Optional AI services (Compose profile `ai`, off by default).** The core platform starts and works without them. To turn them on, add these lines to `.env`:
```
COMPOSE_PROFILES=ai
COVERWISE_AI=true
KNOWLEDGE_DB_SUPERUSER_PASSWORD=<long random>
RAG_DB_PASSWORD=<long random>
DOCUMENT_DB_PASSWORD=<long random>
```
This adds:
- `knowledge-db`: pgvector PostgreSQL 16 with no host port. `scripts/db/init-knowledge-db.sh` creates `coverwise_knowledge` (rag-service: chunks, embeddings, conversations, feedback) and `coverwise_documents` (document-service metadata), each owned by its own restricted role.
- `document-service` and `rag-service`.
- `knowledge-seed`: a one-shot job that uploads `data-seed/knowledge` through the gateway and skips documents already present.

Data persists in the named volumes `knowledgedb`, `knowledgeblobs` (policy PDFs) and `aiusage` (daily token ledger). `COVERWISE_AI` switches the gateway's AI routes and the frontend's AI UI together. `AI_PROVIDER` stays `fake` (offline, free) unless Azure OpenAI is configured deliberately. On the VM, `scripts/deploy/ai-profile.sh on|off|status` does all of this for you.

The core platform ran on an Azure VM behind Nginx with HTTPS until the training environment was reset on 2026-12-04. Deployment is paused.

**Docker Hub images.** The images can also be published to one private Docker Hub repository, as `<user>/coverwise:<service>-<commit>` with `frontend-<commit>` and `frontend-ai-<commit>` variants. They are then pulled and deployed with Compose: `publish-images.sh` scans every layer and the build history before pushing, and `deploy.sh` runs with `IMAGE_SOURCE=hub`. See the "Docker Hub flow" in [`scripts/deploy/README.md`](scripts/deploy/README.md).

To redeploy, use [`scripts/deploy/`](scripts/deploy/README.md): create the VM (print-only unless `-Execute`), push a committed release over SSH, then bootstrap Docker, Nginx and TLS, generate secrets, and deploy with automatic rollback, backups and restore. The VM's `.env` is generated on the VM and never stored in the repository.

The staging-rehearsal tooling for upgrading a running VM (`scripts/vm/staging.sh`, `docker-compose.staging.yml`, [docs/deployment-claim-documents.md](docs/deployment-claim-documents.md)) is kept.

## Project structure
```
api-gateway/            FastAPI gateway
services/               auth, customer, catalog, quote, policy, payment, claims, notification,
                        document, rag services; common/ (coverwise_common + coverwise_ai)
frontend/               React + Vite app
tests/                  live contract, integration, e2e and AI evaluation suites
scripts/                PowerShell harness, knowledge seeding, Azure checks, VM test runner
data-seed/knowledge/    fictional policy PDFs + manifest
docs/                   enterprise AI architecture (HTML), diagrams (SVG/PNG)
```

## Security notes
- Secrets live only in `.env` files, which are git-ignored; the committed `*.example` files contain placeholders only.
- All data is fictional. Only fictional data may be sent to Azure OpenAI.
- Report security issues privately to the repository owner rather than in public issues.

## Troubleshooting
| Problem | Fix |
|---|---|
| `start.ps1` says a service is not healthy | Read `logs\<service>.err.log`: usually a missing `.env` (run `setup.ps1`) or a port already in use (`Get-NetTCPConnection -LocalPort 8001`) |
| Port 5173 busy | Another Vite/preview server is running: `.\scripts\stop.ps1` stops leftover node processes on CoverWise ports |
| Frontend shows "cannot reach servers" | Gateway down: `.\scripts\status.ps1`, then `.\scripts\start.ps1` |
| Demo login fails | Passwords in `.env` changed after seeding: stop, delete `data\auth.db`, start again |
| Assistant always says "couldn't find this" | Knowledge base is empty: run `.\scripts\seed-knowledge.ps1` with the stack running |
| Assistant says "reached today's usage limit" | Daily Azure token cap reached (`AI_DAILY_TOKEN_LIMIT`); check `.\scripts\ai-usage.ps1` |
| Slow requests on Windows | Use `127.0.0.1` rather than `localhost` for service URLs (IPv6 fallback delay); the defaults already do |
| Scripts blocked by execution policy | `Set-ExecutionPolicy -Scope Process Bypass` in that PowerShell window |
| `docker` fails with a virtualization error | The host has no virtualization support; use native mode |
