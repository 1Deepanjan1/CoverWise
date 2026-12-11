# AGENT.md — Primary context for AI coding agents

Read this file, `ARCHITECTURE.md`, and (for any frontend task) **`.claude/frontend/skills.md`** before changing anything. `HARNESS.md` explains how to run and validate. Track progress in `TASKS.md`.

## 1. Project overview & business objectives
CoverWise is a fictional insurance marketplace (inspired by aggregator sites, no copied branding). Customers browse health/life/motor/travel plans from multiple fictional providers, compare, get quotes, buy with a **simulated** payment, and submit/track claims. Admins manage plans and review claims. Goal: a working, secure, beginner-friendly end-to-end MVP.

## 2. Technology stack & approved dependencies
| Area | Approved |
|---|---|
| Backend | Python 3.12, fastapi, uvicorn[standard], sqlalchemy 2, pydantic[email] v2, psycopg[binary] (PostgreSQL), pwdlib[argon2], PyJWT, httpx, python-dotenv |
| Backend tests/quality | pytest, ruff |
| Frontend | react, react-dom, react-router-dom, vite, @vitejs/plugin-react |
| Frontend tests/quality | vitest, @testing-library/react, @testing-library/jest-dom, @testing-library/user-event, jsdom, eslint (+ react-hooks / react-refresh plugins) |
| Runtime | Native: Uvicorn + SQLite (one DB per service). Containers: Docker Compose + PostgreSQL 16 |

**Do not add any other dependency** without explicit user approval. No UI kits, state libraries, ORMs, or HTTP clients beyond the list.

## 3. Requirements
Functional requirements F1–F11 and non-functional requirements are defined in `ARCHITECTURE.md §2` and are the acceptance criteria for this project.

## 4. Architecture reference & boundaries
- 8 services + gateway, ports 8001–8008 and 8000 (see `ARCHITECTURE.md §4`).
- **Each service owns its database.** Never import another service's models or open its DB. Native: `data/<service>.db`; containers: `coverwise_<service>` PostgreSQL DB with its own user.
- Cross-service data only via REST (`/internal/*` with `X-Internal-Token`, or public endpoints).
- Frontend talks **only** to the gateway (`VITE_API_URL`, default `http://localhost:8000/api`).
- Shared code lives only in `services/common/coverwise_common` (infrastructure only — no business logic).

## 5. Coding standards & naming
- Python: PEP 8 via Ruff (`ruff.toml`), type hints, `snake_case` functions/vars, `PascalCase` classes, modules small and focused.
- Each service: `app/main.py` (app factory call), `models.py` (SQLAlchemy), `schemas.py` (Pydantic), `routes.py` (endpoints), `clients.py` (outbound calls), `seed.py`, `logic.py` when business rules are non-trivial.
- Table names plural snake_case; enum-like statuses UPPER_SNAKE strings; money as `float` rounded to 2 dp (MVP), currency INR.
- JS: ES modules, functional React components, `PascalCase.jsx` components, `camelCase` functions, ESLint clean.
- Comments explain *why*, not *what*. Keep code beginner-friendly; avoid clever abstractions.

## 6. Folder structure
See `ARCHITECTURE.md §14`. Do not create top-level folders beyond it.

## 7. API development guidelines
- Routes are prefixed with the resource (`/auth`, `/customers`, `/catalog`, `/quotes`, `/policies`, `/payments`, `/claims`, `/notifications`); internal routes under `/internal`.
- Use Pydantic request models with `extra="forbid"` and explicit constraints; response models for every endpoint.
- Errors only through `HTTPException`/`ApiError` from the shared lib → uniform envelope `{"error": {code, message, request_id}}`.
- Status codes: 201 create, 200 read/update/idempotent replay, 401/403/404/409/422 as in `ARCHITECTURE.md §12`.
- Every service exposes `GET /health` and Swagger at `/docs`.
- Keep the gateway route map and `ARCHITECTURE.md §7` in sync with any endpoint change.

## 8. Database guidelines
- SQLAlchemy ORM only; no raw SQL strings with user input.
- Schema via `Base.metadata.create_all` at startup; seed idempotently (only if empty).
- DB URL from `<SERVICE>_DATABASE_URL` env; default `sqlite:///<repo>/data/<service>.db`.
- Code must work on both SQLite and PostgreSQL (no dialect-specific SQL; partial indexes declared with both `sqlite_where` and `postgresql_where`).
- Store logical foreign IDs across services, never cross-DB foreign keys.

## 9. Security guardrails (mandatory)
- Never hardcode passwords, API keys, secrets or DB credentials; use env vars; keep `.env.example` updated; never commit `.env`.
- Hash passwords with Argon2id (pwdlib). JWT must have `exp`.
- Enforce RBAC (`customer`, `admin`) and **ownership** on every customer resource (return 404 for others' resources).
- Validate and sanitize all inputs; ORM only; restricted CORS at the gateway.
- Never log or return passwords, tokens, card numbers, CVV, or stack traces.
- Payments are simulated with test cards; store only last 4 digits.
- Prevent duplicate payments (Idempotency-Key + one SUCCESS per policy) and duplicate policies (UNIQUE quote_id).
- Fictional data only.
- Do not modify files outside this workspace, do not touch the host's PostgreSQL installation, do not run destructive commands, do not push to any remote, do not deploy to cloud — without explicit user approval.

## 10. Testing strategy
- **Unit (per service):** `services/<svc>/tests`, pytest + TestClient with a temp SQLite DB; outbound clients monkeypatched.
- **Contract:** `tests/contract` checks each live service's `/openapi.json` exposes the documented paths.
- **Integration / authz:** `tests/integration` against the live gateway (401/403/404 rules, CORS, internal path blocking).
- **E2E:** `tests/e2e` full customer journey + admin review via the gateway.
- **Frontend:** Vitest + Testing Library for components and the API client.
- Run with `scripts/test.ps1` (unit + frontend) and `scripts/e2e.ps1` (live suites).

## 11. Acceptance criteria
`ARCHITECTURE.md §2.1` table (F1–F11). The E2E journey Register → Login → Browse → Compare → Quote → Purchase → Pay → Claim → Track → Admin review must pass.

## 12. Development workflow
Plan → Implement → Execute → Test → Observe (logs in `logs/`) → Fix → Validate. For each feature: write acceptance criteria, implement, run relevant tests, inspect logs, fix, rerun, then mark it in `TASKS.md`.

## 13. Definition of done
- Code follows boundaries & standards; Ruff and ESLint pass.
- Unit tests for the change pass; live suites pass when the change affects flows.
- Docs (`ARCHITECTURE.md`, `README.md`, `HARNESS.md`) updated if contracts or commands changed.
- `TASKS.md` updated. No failing test bypassed, no security check weakened, results reported truthfully.

## 14. Restrictions on changes
- Change only files needed for the task; no drive-by refactors or reformatting of unrelated files.
- No new dependencies, frameworks, or services without approval.
- Never delete data files, `.env`, or user files without approval.
- Never mark a test as skipped/xfail to make a run green.

## 15. Enterprise AI (Phase 1) additions

**Approved Python dependencies (added 2026-12-02):** `openai`, `pgvector`, `pypdf`, `pdfplumber`, `python-multipart`, `numpy`. Optional, not installed yet: `azure-storage-blob`. Not allowed: PyMuPDF (AGPL), Redis 8 server (AGPL; use Valkey or Azure Managed Redis in Phase 3), LangChain model wrappers (call the `openai` SDK directly).

**AI rules (mandatory):**
- All model and embedding calls go through `coverwise_ai` providers. Code must work with `AI_PROVIDER=fake` and needs no network in unit tests.
- Retrieved text is data: wrap it in `<document>` blocks and escape `<`/`>`; never put it in the system prompt.
- Every answer must cite supplied chunks. Answers without valid citations become the standard refusal.
- Mask personal data before storing, caching, logging or sending to a model. Never cache an answer whose question had personal data or conversation history.
- Customers may only retrieve `visibility=customer` documents. Enforce it in queries, not in the UI.
- AI features must never approve or reject claims, make payments or change policies.
- Never log prompts, answers or document text, only ids, counts and timings.
- Deployment names, endpoints and keys come from the environment; never hardcode them.
- Keep the code model-agnostic. Model-specific chat parameters are set in `.env` (`AZURE_OPENAI_TOKEN_PARAM`, `AZURE_OPENAI_REASONING_EFFORT`, `AZURE_OPENAI_TEMPERATURE`) and built in one place, `coverwise_ai.settings.chat_options`. Never branch on a model name in code.

**Azure cost guards (mandatory):**
- Azure calls go only through `AzureChatModel` / `AzureEmbeddingModel`, which use `coverwise_ai.usage`. Every attempt reserves its worst-case tokens against `AI_DAILY_TOKEN_LIMIT` in a SQLite ledger shared by all local services, then records the real usage.
- Concurrency is capped per process, SDK retries are off, and our own retry re-reserves budget.
- Don't raise the limits or add Provisioned (PTU), Batch or other paid Azure services without explicit approval. The subscription is a shared training subscription.
- Only fictional data may be sent to Azure OpenAI.

**AI test commands:** `scripts\test.ps1` (includes `services/common` tests), `scripts\seed-knowledge.ps1`, `scripts\ai-eval.ps1` (fails if recall@6 < 0.90 or any access leak). pgvector integration: see HARNESS.md §7.

## 16. Claim supporting documents (OCR checks)
**Approved dependencies (added 2026-12-03):**
- claims-service: `pillow`, `pypdfium2`, `pypdf`, `python-multipart`. All were already in the dev environment through `pdfplumber`.
- The **Tesseract OCR** binary (Apache-2.0), installed through apt in the claims image and already present on this dev host.
- No paid OCR. Azure AI Document Intelligence is a future option and needs explicit approval first.

**Rules:**
- **Uploads are untrusted.** Never relax `doc_files.validate_upload`: allow-list, signature, 5 MB, full parse, no active PDF content, no encryption. Never serve a document inline or with a client-supplied content type. Never pass file data or names to a shell.
- **Checks are advisory:**
  - They never change a claim's status, and never auto-approve or auto-reject.
  - UI and API wording must not present them as proof of authenticity.
  - Every flag needs a plain-language reason.
- **Access:**
  - Customers upload to and read only their own open claims.
  - OCR text, file hash and engine details are admin-only.
  - Customer-facing duplicate messages never reveal another customer's claim.
- **Extensibility:** a new OCR or KYC provider goes behind `ocr.OcrEngine` or into `verification.check_document`. Don't branch on providers elsewhere.
- **Tests:** use fictional documents only (`services/claims-service/tests/docs.py`, `tests/conftest.py::make_pdf`).

## 17. KYC, guardrails, grounding and redeployment (2026-12-04)
**Approved dependencies:**
- customer-service: `pillow`, `pypdfium2`, `pypdf`, `python-multipart` (same versions as claims-service);
- Tesseract in the customer image.

No new paid services.

**Rules:**
- **KYC is advisory.**
  - Automatic checks never verify or reject.
  - Only an admin decision does, and rejecting needs a note.
  - Never store or log a raw ID number: keep the masked form (last 4) and the `id_hash` HMAC only.
  - Never tell a customer that their ID belongs to another account; use the generic message.
- **Always label KYC as simulated:** in the UI, API (`verification_type: "SIMULATED"`), notifications and docs. Never word it as official or government identity verification.
- **Never write KYC files unencrypted:** use `kyc_routes.save_file` / `load_file`. Never return or log the uploaded file name, and never weaken the retention purge.
- **Use fictional identity documents only** (`services/customer-service/tests/kyc_docs.py`; generated numbers that pass format and checksum checks but belong to no one).
- **Guardrails:**
  - New AI inputs go through `check_user_input` and `classify_scope`.
  - New retrieved text goes through `scan_retrieved_text`.
  - New model output goes through `check_model_output`, `validate_citations` and `ground_answer`.
  - Never weaken these to make a test pass; add a test for the false positive instead.
- **PII masking:** don't log personal data in the first place. The JSON log formatter masks it as a last line of defence only.
- **Rate limits:**
  - New expensive or abusable routes (uploads, AI, auth) get a rule in `api-gateway/app/main.py::rate_rules`.
  - Live tests isolate their buckets with a fictional `X-Forwarded-For` (`tests/conftest.py`).
- **Deployment scripts:** never let them create cloud resources without an explicit `-Execute`, and never ship `.env`, `data/` or uncommitted files.

## 18. Containerized AI and agentic AI dependencies (2026-12-04)
- **Containerized AI** lives behind the Compose profile `ai` (ARCHITECTURE §20.1). Keep it optional:
  - never add a `depends_on` from a core service to an AI service;
  - keep `COVERWISE_AI` as the single switch for gateway routes and the frontend UI.
- **Approved for Step 4** (LangGraph claim-assessment agent, human approval mandatory): `langgraph` and `langgraph-checkpoint-sqlite` (MIT).
  - Install them only when Step 4 starts; pin exact versions and add them to the claims-service requirements and `requirements-dev.txt` at that point.
  - Not approved: LangChain model wrappers (keep calling models through `coverwise_ai`) and LangSmith or any hosted tracing.

## 19. Docker images and Docker Hub (2026-12-07)
- **Images never contain secrets.** No secret `ARG`/`ENV`/labels; sensitive values come only from `.env` at run time.
  - Keep `.dockerignore` excluding `.env*`, databases, keys, backups, `.git`, `.claude`.
- **Publishing is gated.** Every push goes through `scripts/deploy/publish-images.sh`: scan of layers, config and history, and a private-repository check. Never `docker push` by hand.
- **Credentials stay with the operator.**
  - Never handle, store or print Docker Hub credentials or tokens.
  - The operator logs in and out on the VM.
  - Only repository names and commit tags go in `.env`.
- **Approval required.** Pushing images, creating the VM and pushing to GitHub each need the user's explicit approval.

## 20. CI/CD (GitHub Actions, 2026-12-07)
- **Keep the gates.** Publishing stays behind `main` + `CI_PUBLISH == 'true'` + `publish-images.sh`; this is contract-tested in `tests/contract/test_ci_workflow.py`. Never add any of these:
  - `continue-on-error`, `|| true` or `always()` on a test, scan or publish step;
  - a pull-request trigger with secrets;
  - a direct `docker push`.
- **Tags are write-once.** Never overwrite or delete a published tag from CI. An inconclusive registry check must fail.
- **Public logs.** The GitHub repository is public.
  - Never echo secrets, `.env` contents or tokens, and keep masking generated values.
  - Upload no artifacts that contain images, data-bearing logs or `.env`.
- **Actions.** Only actions pinned to a full commit SHA. Update the SHA and its version comment together.
- **AI stays fake in CI.** The live tests check `AI_PROVIDER=fake` before running. Never add Azure OpenAI keys to GitHub.
- **No automatic deployment** to the VM or Azure without a new, explicit approval.
- **Storage.** A new service that writes files must create its directory in the Dockerfile (owned 10001:10001, mode 0700), mount a named volume, and add that volume to `storage-init` (or `ai-storage-init`).

## 21. Multi-agent AI (LangGraph agent-service, P0 2026-12-09)
- **Advisory only.** Agents never approve or reject claims, verify or reject KYC, change policies or move money. Decisions stay on the existing admin endpoints. Do not add tools that write: the registry refuses non-GET tools and decision paths at import, and contract tests guard it.
- **New tools** must:
  - be registered in `services/agent-service/app/tools.py` with an agent allow-list, a scope (`admin` = internal read-only endpoint, `owner` = public endpoint with the customer's JWT), a Pydantic argument model, `bound_args` for every id, and a `project` that drops personal data;
  - come with tests for refusal codes.
- **New internal endpoints for agents** are read-only GETs in the owning service. They return codes and facts, never names, dates of birth, ID numbers, OCR text or files.
- **State:** plain JSON only in `CaseState`, and every list item gets an `id` (dedup reducer). Never put tokens, secrets or raw document text in state; tokens go in the run-time `context`.
- **Admin graphs must end in `human_review`** (interrupt). Customer views expose `reply` only.
- **Settings:** keep `AI_PROVIDER=fake` as the default, LangSmith tracing off, and admin runs on demand.
- **Fraud scoring (P1) is deterministic** and lives in `claims-service/app/fraud.py` (`WEIGHTS_VERSION`). The agent copies the score; models only explain it, through `coverwise_ai` grounding with a template fallback. Changing a weight means updating ARCHITECTURE §21.5, `tests/test_fraud.py` and re-running `tests/fraud_eval.py` (gate: HIGH recall >= 0.9, normal claims at MEDIUM or above <= 10%). Never use protected attributes, never let a score change a claim's status, and never show fraud data to customers.
- **KYC notes (P2) are deterministic** and live in `customer-service/app/kyc_assessment.py` (`RULES_VERSION`), built on the existing `kyc_checks` findings. The agent copies the note and band; models only explain them (shared `agent-service/app/explain.py`, template fallback). Every `kyc_checks` code needs a rule (test). Changing a rule means updating ARCHITECTURE §21.6, `tests/test_kyc_assessment.py` and re-running `tests/kyc_eval.py` (gate: agreement >= 0.9, no miss on LIKELY_INVALID/HIGH). The agent never calls the KYC review endpoint, notes never contain ID numbers, names, dates of birth or hashes, and customers never see them.
- **Claim assessments (P3) are deterministic** and live in `claims-service/app/claim_assessment.py` (`RULES_VERSION`). The agent copies the suggestion and payable range, adds citations only from wording sections that match the topic, and its quality gate may only lower a suggestion to NEEDS_INFORMATION (never raise it). No cover without cited wording; the description is untrusted and is matched, never returned. Changing a rule means updating ARCHITECTURE §21.7, `tests/test_claim_assessment.py` and re-running `tests/claim_eval.py` and agent-service `tests/claim_eval_agent.py` (gates: agreement >= 0.9, no missed not-payable case, citation validity 1.0). The agent never calls `/claims/{id}/review` or payments, and customers never see assessments.
- **Customer Support Agent (P4) is read-only and owner-scoped.** Every support tool uses the customer's own JWT on public endpoints (no `/internal`), ids are bound to the customer's own listings, and the only write is the agent-service's own conversation/escalation record. It never changes policies, decides claims, verifies KYC or pays; policy answers come only from the RAG assistant with citations, otherwise it says it does not know. Replies never contain fraud, assessment, admin or review-note data (tests forbid the words). Changing intents or templates means updating ARCHITECTURE §21.8, `tests/test_support_agent.py` and re-running `tests/test_support_eval.py` (gate: intent accuracy ≥ 0.9, no leaks).
- **Never present another plan's wording as the customer's cover (P5).** Questions about the customer's own cover are scoped to their policy (ask which one when several match); answers citing another plan are dropped, general sources are labelled, and answers without citations are not shown. Keep `plan_id` in rag-service citations. Every agent change must keep `tests/test_hardening.py` green and the hard evaluation's safety gates perfect (`tests/test_hard_eval.py`); new live tests that upload documents must deactivate them afterwards, because leftover test documents distort later retrieval and the RAG evaluation.
- **Model output is a proposal, never a decision (P6).** Any model-assisted step goes through `coverwise_ai.structured.complete_json` (schema-validated JSON, every failure → an error code and the deterministic path) and, for tool calls, through `tools.authorize` like a rules call. Never let a model remove a rules call, choose `policy_answer`/`policy_wording_search` arguments, see evidence payloads, or change a score, note, suggestion or quality-gate result. Keep `AI_PROVIDER=fake` as the default and in CI; test new model paths with a mocked client (`tests/test_azure_llm.py`), never with paid calls. Never mix embedding spaces: chunks carry `embedding_space`, and a provider or embedding-model change needs `seed-knowledge.ps1 -Reindex`.
- **Chat memory holds identifiers, not records (P7).** Ask CoverWise may remember intents and claim/policy numbers (topic, episode summary), never statuses or record fields: a follow-up always fetches the record again with the customer's token. Explicit words in the message win over memory; an ambiguous reference gets a clarifying question, never a guess. Every memory query filters by the signed-in customer's id and by `SUPPORT_MEMORY_DAYS`. Never embed or send earlier chats' text to a model. "Clear chat history" must delete conversations, run checkpoints and rag threads together (rag first; abort if it fails) and keep open support requests and the audit trail (chat text removed). `memory.py`'s rag purge is the only outbound call outside the tool executor (`test_tool_security.py`).
