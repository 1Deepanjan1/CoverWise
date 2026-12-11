# TASKS — CoverWise Insurance Marketplace

Legend: `[x]` done & validated · `[~]` in progress · `[ ]` pending · `[!]` blocked

## Phase 0 — Environment
- [x] Inspect workspace (empty) and prerequisites (Python 3.12/3.14, Node 24, npm 11, Git 2.56, Docker CLI 29.8, Compose v5.5)
- [!] Docker engine — Docker Desktop reports "Virtualization support not detected"; engine cannot start on this host
- [x] Decision (user-approved): native execution — Uvicorn per service, Vite frontend, **one SQLite DB per service**; Docker/Compose files kept for future PostgreSQL deployment
- [x] Existing PostgreSQL 16 on :5432 left untouched

## Phase 1 — Feature planning
- [x] Functional / non-functional requirements, MVP scope, acceptance criteria (see ARCHITECTURE.md §2–3)

## Phase 2 — Architecture
- [x] ARCHITECTURE.md (updated for native SQLite execution)

## Phase 3 — Agent context
- [x] AGENT.md
- [x] CLAUDE.md
- [x] .claude/frontend/skills.md

## Phase 4 — Harness
- [x] Shared service library (config, logging, errors, auth, health, http, testing)
- [x] Dockerfiles + docker-compose.yml (+ PostgreSQL init script, restricted role per service) — retained, compose config validated, not runnable on this host
- [x] .env.example, .gitignore, .dockerignore, ruff.toml
- [x] PowerShell scripts: setup, start, stop, status (-Watch), test, lint, e2e
- [x] Test suites: unit (per service + gateway + frontend), contract, integration/authz, e2e journey
- [x] HARNESS.md

## Phase 5 — Implementation
- [x] auth-service (Argon2id, JWT, seeded admin/demo)
- [x] customer-service
- [x] catalog-service (+ 6 providers, 4 categories, 16 plans)
- [x] quote-service (premium engine + comparison)
- [x] policy-service (purchase, activation, renewal, cancel, expiry)
- [x] payment-service (2-level idempotency, safe activation retry)
- [x] claims-service (submission, timeline, admin review)
- [x] notification-service
- [x] api-gateway (routing, JWT pre-check, CORS, /internal blocking, aggregated health)
- [x] frontend (all 12 required pages)

## Phase 6 — Local execution & validation
- [x] All 9 backend processes healthy, databases up
- [x] Unit tests green (64 backend + 25 frontend)
- [x] Contract + authz tests green
- [x] E2E customer journey green (29 live tests)
- [x] Frontend verified in browser (full journey incl. admin approval)
- [x] README.md

## Phase 7 — Final review
- [x] Final report (features, health, tests, security, limitations)

## Known limitations / follow-ups
- Docker/PostgreSQL mode not executed on this host (no virtualization); compose file only syntax-validated
- No DB migrations (create_all), no refresh tokens, no email/SMS, no claim document upload
- No rate limiting on login
- 11 ESLint warnings (react-refresh fast-refresh hints)

## Enterprise AI — Phase 1: RAG + AI Policy Assistant (branch `feature/enterprise-ai`)
- [x] Architecture + roadmap (`docs/enterprise-ai-architecture.html`, infographic SVG/PNG)
- [x] M1 `coverwise_ai` library (fake + Azure providers, prompts, guardrails, cache, local blob store) — 24 tests
- [x] M1 fictional policy PDFs (16 plans + claims guide + admin-only guideline) and 68-question golden set
- [x] M2 document-service :8009 (upload, validation, versions, extraction, chunking, tagging, visibility) — 10 tests
- [x] M2 rag-service :8010 (SQLite/pgvector index, hybrid retrieval + RRF, relevance gate) — 22 tests
- [x] M3 Policy Assistant (SSE, citations, refusal, injection guard, PII masking, safe cache, ownership, feedback)
- [x] M3 gateway routes, 20 MB upload limit, streaming pass-through — 11 tests; live suites 36 passed
- [x] M3 retrieval eval: recall@6 1.00, fact coverage@3 0.974, 0 access leaks (fake provider)
- [x] M4 frontend: Ask CoverWise drawer + Admin › Knowledge base — 38 Vitest tests, browser-checked
- [x] Isolated pgvector test stack for the VM (`docker-compose.ai-test.yml`, validated with `docker compose config`)
- [x] pgvector integration tests on the Azure VM: 23 passed (PostgreSQL 16.16, pgvector 0.8.7, HNSW + full-text indexes verified, test resources cleaned up, 11 live containers unaffected, site HTTP 200) — 2026-12-02
- [x] Azure read-only checks: Pay-As-You-Go, Microsoft.CognitiveServices registered, no location policy on Demo, both models in South India (Global + Data Zone), prices verified; quota to be read in the deploy dialog
- [x] Azure setup plan approved (chat Global Standard, embeddings Data Zone Standard, Standard pay-per-token only)
- [x] Step 1: offline cost guards (daily cap with reserve/reconcile, retry and concurrency accounting, output cap, reasoning effort, usage ledger + `ai-usage.ps1`) — 15 + 2 tests
- [x] Public release (2026-12-03): history rewritten locally (noreply author/committer email, old fixed demo passwords removed, HEAD tree byte-identical), GitHub repo recreated and pushed normally, repo made public. Old commit URLs return 404 signed out. Documented backend unit-test totals corrected to 142 (earlier totals were miscounted).
- [x] Chat model switched to gpt-4.1-mini (2025-04-14, Global Standard; deprecated, retires 2027-04-14) — 2026-12-03:
  - Prices verified with the Azure Retail Prices API: $0.40 in / $0.10 cached / $1.60 out per 1M.
  - Model parameters are now set only in `.env`: output-cap parameter name, opt-in reasoning effort, opt-in temperature, validated before any call.
  - The connectivity check sends the same parameters as the services. Cost guards unchanged.
- [ ] Step 2: create empty Azure OpenAI resource in Demo / South India (manual, guided)
- [ ] Step 3: read quota in deploy dialog, deploy both models with low TPM (manual, guided)
- [ ] Step 4: tag-filtered $5 budget alert (manual, if permitted)
- [ ] Step 5: local `.env` only → connectivity check → re-index → evaluation (real models)
- [ ] Commit/merge/push decisions (awaiting approval)

## Claim supporting documents + automatic checks (2026-12-03, local only)
- [x] claims-service:
  - upload API (PDF/JPG/JPEG/PNG, ≤ 5 MB, ≤ 5 per claim) with hardened validation;
  - local storage (Docker volume `claimdocs`), metadata table `claim_documents`.
- [x] Local OCR (pdfium text layer + Tesseract) behind an `OcrEngine` interface; the `none` fallback sends documents to manual review.
- [x] Extraction:
  - fields: name, invoice number, date, amount, provider;
  - cross-checks: policy name/nominee, policy start, incident date, sum insured, duplicate file or invoice, billed total vs. claimed;
  - statuses: PENDING / CHECKS_PASSED / MANUAL_REVIEW / FLAGGED, each finding with a reason.
- [x] Admin: view, download, OCR preview, verify or reject per document, re-run checks. Claim approval and rejection stay manual; checks never change claim status.
- [x] Gateway: 6 MB body limit only on `/claims/{id}/documents`. Compose: volume plus Tesseract in the claims image.
- [x] Frontend:
  - claim form uploads, document list with status polling, add-documents uploader;
  - admin document review panel, attention notice (never blocks decisions).
- [x] Tests: 31 backend, 16 frontend, 1 live e2e. Docs: ARCHITECTURE §16, AGENT §16, HARNESS §8, README.
- [ ] Future (needs approval): Azure AI Document Intelligence engine, Azure Blob storage, KYC checks.
- [x] Deployment readiness (2026-12-03, local):
  - AI switches so the core-only container stack shows no broken AI UI and reports healthy: `GATEWAY_AI_ROUTES`, `VITE_ENABLE_AI_FEATURES`. Tests: 1 gateway, 3 Vitest.
  - Fixed a claims Dockerfile line that would have failed the image build (a literal `
` in the Tesseract `RUN`).
- [x] Staging rehearsal tooling: `docker-compose.staging.yml` (merged config validated locally with `docker compose config`) and `scripts/vm/staging.sh`. The script has not run yet; there is no Docker engine on this host.
- [x] Deployment and rollback plan: `docs/deployment-claim-documents.md`.
- [ ] Run the staging rehearsal on the VM and check the admin UI manually there (approval gate G1).
- [ ] Production deployment (gate G3), after a successful rehearsal.

## Local feature phases (2026-12-04): Azure VM deleted, deployment paused
The staging rehearsal (G1) and production deployment (G3) above are **paused**. The training VM was deleted during routine cleanup. The scripts and plan are kept for redeployment. No Azure resources, paid calls or pushes without approval.

- [x] Phase 1: Digital KYC (customer-service):
  - consent-gated upload of PAN, Aadhaar, passport or driving licence;
  - local OCR, ID-format and checksum checks (Verhoeff for Aadhaar), name/DOB/expiry cross-checks against the profile, and duplicate or re-used ID detection;
  - masked IDs only, with HMAC hashes for matching;
  - manual admin verify or reject, with re-run of the checks;
  - identity fields locked while KYC is open.

  Shared OCR, upload validation, matching and PII helpers moved to `coverwise_common`. Frontend: KYC card on Profile and a KYC tab in Admin. Tests: 23 service, 13 Vitest, 1 live.
- [x] Phase 2: Security guardrails:
  - obfuscation-resistant prompt-injection checks (NFKC, zero-width, l33t, spaced, base64), detection of requests for other customers' data, prompt-leak output check and indirect-injection scanner;
  - Indian-ID PII masking, also applied to JSON logs, with secret keys redacted;
  - gateway sliding-window rate limits (login and register per IP, chat and uploads per user, general per IP), returning 429 with Retry-After; X-Forwarded-For is trusted only from known proxies;
  - security headers and `Cache-Control: no-store` on the API;
  - per-account login lockout (5 failures in 15 minutes, unknown emails included).

  Tests: 28 common, 5 gateway, 2 auth, 4 live.
- [x] Phase 3: Hallucination reduction:
  - sentence-level grounding: citation coverage, numbers must appear in the cited chunk, lexical support; unsupported sentences are dropped, and an answer with none left is refused (`ungrounded`);
  - prompt-leak output check;
  - scope refusals (account-specific, claim decisions, advice) before retrieval;
  - indirect-injection filter at query time;
  - `grounding` field in responses.

  Tests: 22 common, 10 rag.
- [x] Phase 4: RAG review (targeted, no rebuild):
  - plan-name document filter: hit@1 0.91 → 0.985, MRR 0.948 → 0.988, citation accuracy 0.909 → 0.985;
  - relative similarity cutoff, at most 3 chunks per document, duplicate chunks removed;
  - the fake model ignores plan-name words when choosing a sentence (fact accuracy 0.38 → 0.95, offline only);
  - new answer evaluation (`ai-eval.ps1 -Answers`) with 10 refusal cases.
- [x] Phase 5: `scripts/deploy/`:
  - `azure-create-vm.ps1` (print-only unless `-Execute`), `push-to-vm.ps1` (`git archive`, `-DryRun`);
  - `bootstrap-vm.sh`, `generate-env.sh`, `deploy.sh` (automatic rollback), `rollback.sh`, `backup.sh`, `restore.sh`;
  - `docker-compose.prod.yml` and the Nginx template (`client_max_body_size 6m`).

  Checked with `bash -n`, `docker compose config` and dry runs. **Not yet run on a real VM.**
- [x] Final validation (2026-12-04):
  - lint: 0 errors;
  - unit tests: 273 backend + 70 frontend;
  - live: 42;
  - retrieval evaluation: recall@6 1.0, 0 leaks;
  - answer evaluation passes.
- [x] Local commit `3d2a25a` (staged files scanned; `.env` and `launch.json` excluded). Not pushed.
- [x] Security and integration review fixes:
  - KYC file encryption at rest, no original file names, retention purge (30 days after rejection, 365 after acceptance), admin audit log;
  - KYC labelled "simulated", not official government verification;
  - trusted proxies loopback-only by default;
  - validated-only streaming.

  Final results: lint 0 errors; unit tests 285 backend + 70 frontend; live 42; both evaluations pass.
- [ ] When the training resources are back: create the VM (cost approval), then `push-to-vm.ps1 -Bootstrap` as a rehearsal.

## Step 1 — Containerized RAG assistant and knowledge base (2026-12-04, local only)
- [x] Compose profile `ai` in `docker-compose.yml`:
  - `knowledge-db` (pgvector pg16, init script with restricted roles `cw_rag` and `cw_document`);
  - `document-service`, `rag-service`;
  - one-shot `knowledge-seed`;
  - named volumes `knowledgedb`, `knowledgeblobs`, `aiusage`.
- [x] Single switch `COVERWISE_AI` for the gateway's AI routes and the frontend build, in dev and prod. Off by default, so the core stack is unchanged.
- [x] Prod overlay: no host ports for the AI services. Nginx: 21 MB on `/api/documents`.
- [x] Deploy kit:
  - AI detection in `lib.sh`;
  - knowledge databases and volumes in `backup.sh` / `restore.sh`;
  - `deploy.sh` waits for the seed job and runs an AI smoke test;
  - `rollback.sh` tolerates new AI images;
  - `generate-env.sh --with-ai`, new `ai-profile.sh`, `bootstrap-vm.sh --with-ai`, `push-to-vm.ps1 -WithAI`.
- [x] `tests/contract/test_compose.py` (7 static tests). `docker compose config` checked for all 4 combinations; `bash -n` on all scripts.
- [x] LangGraph (`langgraph`, `langgraph-checkpoint-sqlite`) approved and recorded in AGENT §18; install when Step 4 starts.
- [ ] Run the containers on a Linux host or VM with Docker (not possible here: no Docker engine).

## Current status and remaining plan (2026-12-04, paused here)
Full plan, gates and costs: [docs/implementation-plan-next-features.md](docs/implementation-plan-next-features.md).

**Done:**
- [x] Step 1: containerized RAG assistant and knowledge base (Compose profile `ai`). Committed locally, not pushed.
  - Last validation: lint 0 errors; unit 285 backend + 70 frontend; live 49; both evaluations unchanged.

**Remaining (in order; each ends with tests, docs, TASKS, a local commit, and a push only with approval):**
- [ ] Step 2: AI-assisted fraud signals (plan §5). Deterministic, free and local.
  - Advisory only, shown to admins.
  - Never auto-rejects a claim.
- [ ] Step 3: personalized plan recommendations (plan §4), with explanations based on catalog and quote logic.
- [ ] Step 4: agentic claim assessment with LangGraph (plan §3). **Superseded on 2026-12-09** by the multi-agent plan below.
  - Lives in `claims-service/app/assessment/`, with mandatory human approval.
  - Dependencies already approved (gate G1): `langgraph`, `langgraph-checkpoint-sqlite`. Install them when the step starts.
- [ ] Step 5: real Azure OpenAI (plan §1).
  - Needs gate G2: an Azure OpenAI resource in RG `Demo`, Standard deployments, cost approval.
  - Paid runs need gate G3.
- [ ] Open from Step 1: start the `ai` profile on a Docker host or VM and measure its memory. Needs gate G4 for a VM.

**Gates still needing your approval:** G2 (Azure OpenAI resource), G3 (paid runs), G4 (VM and deploy), plus any push to GitHub.

## Docker Hub + Azure VM exercise (2026-12-07): local preparation
AI feature development (Steps 2–5) is paused for the trainer's Docker exercise. Plan: [docs/docker-hub-vm-deployment-plan.md](docs/docker-hub-vm-deployment-plan.md). Approved: one private Docker Hub repository and an 8 GB VM (Standard_B2ms, 64 GB SSD).
- [x] `scripts/deploy/docker-compose.hub.yml`: `<repo>:<service>-<commit>`; frontend `frontend[-ai]-<commit>`; seed reuses the document image.
- [x] Commit-based tags (no `latest`). `publish-images.sh` builds 13 images, scans them, refuses a public repository, requires `--confirm-private`, then pushes.
- [x] `scan-images.sh` + `scan_image.py`: per-layer scan (deleted files included), config, build history, `.env` secret values. `.dockerignore` hardened.
- [x] `deploy.sh` with `IMAGE_SOURCE=hub` (pull, verify, record tag); `rollback.sh [<commit>]`; `ai-profile.sh` keeps the commit; `push-to-vm.ps1 -ShipOnly`. `HEALTH_TIMEOUT` knob.
- [x] Fixed `smoke()`: `pipefail` + `curl -f` would have failed every real deploy.
- [x] Docs: deploy README (Docker Hub flow, rollback table), ARCHITECTURE §20.2, AGENT §19, HARNESS §11.
- [ ] **User:** create the private Docker Hub repository and tokens; create the VM (`azure-create-vm.ps1 -Size Standard_B2ms -OsDiskGb 64`, then `-Execute` after checking the price).
- [ ] **With approval:**
  1. ship and bootstrap;
  2. `publish-images.sh --dry-run`, then push;
  3. `docker run` demo;
  4. hub deploy with the AI profile;
  5. live suite and evaluations through an SSH tunnel;
  6. rollback and restore drills;
  7. delete the VM.
- [x] VM: all 13 images built from `5409e1a` (user).
- [x] Scanner fixes:
  - empty mount points and `/var/backups` allowed, files inside still fail;
  - root-level `.env`/`.git` detection fixed;
  - files over 20 MB content-scanned in chunks;
  - 2 reviewed dependency findings pinned as "known".

  18 new regression tests (HARNESS §11).

## CI/CD with GitHub Actions + deployment fixes (2026-12-07, local only)
Approved plan, with adjustments:
- the GitHub repository is public; the Docker Hub repository `1deepanjan1/coverwise` is private;
- fix the PostgreSQL readiness and volume ownership problems from today's Azure deployment;
- `CI_PUBLISH=false` for the first run;
- no push without approval.

Done:
- [x] `.github/workflows/ci-cd.yml`: unit job → images job (throwaway `.env`, preflight, build and scan of 13 images, live Compose tests, publish gated on `main` + `CI_PUBLISH == 'true'`).
- [x] `scripts/ci/unit-tests.sh`, `scripts/ci/live-tests.sh`, `scripts/ci/storage_check.py`, `scripts/ci/docker-compose.ci.yml`.
- [x] `publish-images.sh`: `--preflight`; `--no-build` (still scans); write-once tags (an existing or unverifiable tag means nothing is pushed); digests in the job summary.
- [x] PostgreSQL readiness: both databases' healthchecks require TCP plus init complete; services wait for their database (`DB_STARTUP_TIMEOUT`, default 90 s).
- [x] Volume ownership:
  - uid/gid 10001 in every image;
  - `/data/blobs` and `/data/ai-usage` created for the document and rag services;
  - `storage-init` + `ai-storage-init` repair existing volumes;
  - `restore.sh` sets `10001:10001` + `0700`;
  - the scanner covers the new mount points.
- [x] Tests (HARNESS §12): workflow contract, publish-script functional tests, DB-readiness unit tests, compose/storage contract tests.
- [x] Docs: deploy README, ARCHITECTURE §20.3, AGENT §20, HARNESS §12.

Rollout (all on GitHub, approved step by step):
- [x] **User:** added the `DOCKERHUB_USERNAME` / `DOCKERHUB_TOKEN` secrets and `CI_PUBLISH=false`.
- [x] Run 47818384244 (`575cabf`, push) failed in the unit job: no Tesseract on the runner. Fixed in `6da6869` (the unit job installs `tesseract-ocr`).
- [x] Run 47819649150 (`6da6869`, push): unit, preflight, and the build and scan of 13 images passed. In the live job:
  - the storage and DB-readiness checks passed;
  - 136 of 137 live tests passed;
  - `test_cors_restricted` failed: the CI `.env` had the production-style `CORS_ORIGINS=https://localhost`.

  Fixed in `555c03c`: the CI overlay allows `http://localhost:5173`, and failures now also appear as sanitized annotations.
- [x] Run 48281542648 (`555c03c`, push): **all green**; publishing skipped (`CI_PUBLISH=false`).
- [x] **User:** set `CI_PUBLISH=true`. Run 48284676894 (`555c03c`, manual) published the 13 images `1deepanjan1/coverwise:<service>-555c03c`. Docker Hub now holds 26 tags (user-verified).
- [ ] Optional, with approval: deploy a CI-built tag on the VM by hand (`IMAGE_SOURCE=hub IMAGE_TAG=555c03c bash scripts/deploy/deploy.sh`, after shipping the matching scripts). CI never deploys.

**Note:** with `CI_PUBLISH=true`, every push to `main` that changes more than `docs/**` / `*.md` builds, tests and publishes that commit's 13 images.

## Multi-agent AI with LangGraph (approved 2026-12-09)
Plan: [docs/multi-agent-langgraph-plan.md](docs/multi-agent-langgraph-plan.md). Approved decisions:
- the phase order P0 → P5 (P6 Azure stays gated);
- a dedicated agent-service;
- the new dependency `langgraph-checkpoint-postgres`;
- admin agents on demand.

- [x] **P0 Foundations** (local commit, not pushed):
  - **agent-service:**
    - the LangGraph supervisor and four agent subgraphs (plan → act tool loop);
    - shared state with a dedup reducer;
    - the read-only tool registry with four-level authorization;
    - checkpoints (SQLite natively, PostgreSQL in containers);
    - `human_review` interrupt and resume, `record_outcome`;
    - audit tables (runs, steps, review tasks);
    - per-run limits; LangSmith tracing off.
  - **Read-only internal endpoints:** claims `review-bundle`, customer `kyc/{id}/summary`.
  - **Gateway:** `/api/agents` (AI routes, chat rate limit for support messages).
  - **Compose:** `agent-service` plus the `knowledge-db-init` job, with `coverwise_agent` in knowledge-db and an idempotent init script.
  - **Deploy kit:** 14 images, `AGENT_DB_PASSWORD`, backups, optional restore.
  - **CI:** image list, one-shot jobs, restart check.
  - **Native harness:** port 8011.
  - **Tests:** 44 agent-service, 7 endpoint, 2 gateway, 5 compose contract, 2 live e2e.
  - **Not in P0:** frontend changes (the UI arrives with the agents that have something to show: P1–P4). The fraud-input endpoints move to P1.
- [x] P1 Fraud Detection Agent (2026-12-09; on `main` since 2026-12-10, CI run 7 green).
  - **Scorer:** `claims-service/app/fraud.py` (fraud-v1): 21 documented signals over documents, timing, history, amounts and identity; bands LOW/MEDIUM/HIGH; reasons, evidence and next steps for every signal.
  - **Endpoints:** claims `GET /internal/claims/{id}/fraud-signals`, customer `GET /internal/customers/{id}/kyc-signals` (read-only, internal token, no identities). Review-bundle NAME_MISMATCH messages no longer carry names (fixes a P0 data-minimisation gap).
  - **Agent:** `fraud_signals` tool (Fraud agent only); subgraph plan <-> act -> score -> explain -> escalate (HIGH) with conditional edges; grounded model explanation with template fallback (fake provider = template); review tasks carry `risk_band` and `priority`, filterable by band.
  - **Admin UI:** "Fraud risk check" panel in claim review (AI suggestion, advisory) and a "High fraud risk (AI)" claims filter. Customer views unchanged.
  - **Evaluation:** 32 synthetic scenarios (`data-seed/agents/fraud_scenarios.json`), gate test and report.
  - **Tests:** unit runner green, Vitest 79, live 166 passed.
  - **Pushed with approval** (`6e44242`, `e4b0d6c`); **CI run 7 (48488203791) green:** 14 images built and scanned, live Compose suites (fraud e2e, agents, restart recovery, core app) passed. `CI_PUBLISH=false`, nothing published.
- [x] P2 KYC Verification Agent + Admin AI review UI (2026-12-10; on `main`, CI run 8 green).
  - **Assessment:** `customer-service/app/kyc_assessment.py` (kyc-v1), built on the existing OCR and `kyc_checks` findings: validity, expiry, name/DOB mismatches, duplicate identity (band LOW/MEDIUM/HIGH), missing information; note LOOKS_CONSISTENT / NEEDS_ATTENTION / LIKELY_INVALID, or CHECKS_PENDING / MANUAL_CHECK with no note; reasons cite findings and give next steps.
  - **Endpoint:** customer `GET /internal/customers/kyc/{id}/assessment` (read-only, internal token, masked, no identity data). Existing KYC endpoints unchanged.
  - **Agent:** `kyc_assessment` tool (KYC agent only); subgraph plan <-> act -> assess -> identity_risk (MEDIUM/HIGH) -> explain, with pending/manual/outage paths straight to finish; shared grounded explanation (`app/explain.py`, also used by the Fraud agent); checkpointed, stops at `human_review`, records whether the admin's decision matched. Never calls the KYC review endpoint.
  - **Admin UI:** "AI KYC note" panel in the KYC review dialog and a new "AI review" tab (pending/resolved tasks, kind and risk filters, findings, evidence, routing, next steps, outcomes). `useFraudCheck` generalised to `useAgentCase`. Customer views unchanged.
  - **Evaluation:** 20 synthetic cases (`data-seed/agents/kyc_cases.json`) through the real checks; agreement 0.95, gate test and report.
  - **Fix:** review-task listing returned 500 on P0-era drafts (`"fraud": "NOT_SCORED"`), a P1 bug; regression test added.
  - **Tests:** unit runner green (customer 76, agent 81, 120 contracts), Vitest 91, live 167 passed / 2 skipped; customer 77 after the wording fix.
  - **Pushed with approval** (`6b4f2a3`, `3539ba8`, `88ccc6c`); **CI run 8 (48539128978) green:** 14 images built and scanned, live Compose suites (KYC e2e, fraud e2e, agents, restart recovery, core app) passed. `CI_PUBLISH=false`, nothing published.
  - **Identity band NOT_CHECKED** (local): an unreadable ID number no longer shows LOW identity risk; reason and next step explain the incomplete check; UI badge, panel note and filter; regression tests and 3 new evaluation cases.
- [x] P3 Claim Assessment Agent (2026-12-10; on `main`, CI run 10 green).
  - **Rules:** `claims-service/app/claim_assessment.py` (claim-v1): policy validity, cover and eligibility (claim type, health waiting period, early life claims, possible exclusions), amounts (sum insured, billed total, co-payment, deductible) and evidence (required documents, unreadable/rejected/inconsistent documents, late submission); suggestion LIKELY_PAYABLE / NEEDS_INFORMATION / LIKELY_NOT_PAYABLE with a payable range and steps.
  - **Endpoint:** claims `GET /internal/claims/{id}/assessment` (read-only, internal token, no names, description never returned); catalog plan terms via `GET /plans/{id}`.
  - **Agent:** `claim_assessment` tool; one `policy_wording_search` per topic; citations only from matching sections; the Fraud agent nested in the claim subgraph; quality gate that only lowers; grounded explanation with template fallback; stops at `human_review`, records the admin's decision; review tasks carry `claim_suggestion`.
  - **Admin UI:** "AI claim assessment" panel in claim review; claim suggestion in the AI review queue and full assessment in its detail. Customer views unchanged.
  - **Evaluation:** 22 synthetic claims through the real document checks and rules, then the agent stage over the published wording: agreement 1.00 (rules and final), 85 citations all valid.
  - **Tests:** unit runner green (claims 123, agent 106, 120 contracts), Vitest 102, live 167 passed / 2 skipped.
  - **Pushed with approval** (`92e7e2e`, `b484c5e`, `44b561e`); **CI run 9 (48579365267) failed:** unit tests and the 14 image builds and scans passed; one live test (`test_cross_customer_isolation`, `KeyError: 'id'`) failed, so the restart/checkpoint-recovery phase did not run. `CI_PUBLISH=false`, nothing published.
  - **Run 9 investigation** (local, HARNESS §16): no root cause found; a policy-number clash is possible (~1 in 30,000 per run) but not shown, so no retry was added. Diagnostics added: status and error envelope in the test's assertion messages, a `policy_create_conflict` log with evidence fields, and sanitized service-log annotations when the live suite fails. Policy-service 10 tests, 123 contracts, live 170 passed / 2 skipped.
  - **Pushed with approval** (`e1c2eb3`); **CI run 10 (48592590841) green:** 14 images built and scanned; live Compose suites (claim agent with Fraud and RAG citations, KYC, agents, isolation test, core app) and restart recovery from the PostgreSQL checkpoint passed. Run 9's failure did not repeat; cause still unknown, diagnostics in place. `CI_PUBLISH=false`, nothing published.
- [x] P4 Customer Support Agent (2026-12-10; on `main`, CI run 11 green).
  - **Agent:** deterministic LangGraph support subgraph (classify → plan ⇄ act → resolve → escalate/compose); multi-intent per clause; clarifying questions remembered across turns; escalation on request or after two unanswered turns; template answers over the customer's own records; policy questions through the RAG assistant with citations, otherwise refused.
  - **Tools:** `my_policy`, `my_payments`, `my_claim_documents`, `policy_answer` added (owner JWT, read-only, projected fields, no names or internal notes); `my_kyc` projection widened safely.
  - **API:** `POST /agents/support/chat` (conversation), admin `GET /agents/support/escalations`, `POST …/{id}/resolve`; `SupportConversation` and `SupportEscalation` tables; gateway chat rate rule covers it.
  - **UI:** Ask CoverWise uses the support agent for signed-in customers (status cards, next steps, clarification buttons, "Talk to a person"); admins keep the policy assistant; signed-out users keep the sign-in prompt; Admin › AI review › Support escalations.
  - **Evaluation:** 30 scripted conversations, intent accuracy 1.00, no leaks.
  - **Tests:** agent 127, Vitest 110, unit runner green, live 173 passed / 2 skipped; browser walk-through of the customer panel.
  - **Pushed with approval** (`4c84129`, `90beb3b`); **CI run 11 (48601993153) green:** 14 images built and scanned; live Compose suites (support agent e2e, P1-P3 agents, KYC, authorisation, core app) and restart recovery from the PostgreSQL checkpoint passed. `CI_PUBLISH=false`, nothing published.
- [x] P5 Multi-agent integration and hardening (2026-12-10; pushed to `main` as `1fc9f23` with approval; CI run 12 green: 14 images built and scanned, unit, contract, live and restart suites passed, nothing published).
  - **Grounding:** citations carry `plan_id`; "my policy" questions scoped to the customer's policy, clarifying question when several match, other plans' wording never presented as the customer's cover, general sources labelled.
  - **Recovery:** restart check adds a KYC review decided before the restart, a pending support clarification and an open escalation.
  - **Security:** cross-agent injection, allow-list, admin-route, PII, outage, budget, missing-evidence and evidence-provenance tests.
  - **Evaluation:** 22 hard support conversations + 8 admin cases; support 0.92 (was 0.76), admin 1.00 (was 0.875); safety violations 0.
  - **Fixes:** quality gate records every failed check; support classifier (negation, decision bait, status lists, punctuation); P4 live test left test brochures active.
  - **Tests:** agent 168, Vitest 110, unit runner green, RAG evaluations unchanged, live 174 passed / 6 skipped, native restart check passed.
  - **Not done from the original P5 row:** cross-case fraud flagging, stale-draft handling, trace viewer polish, `ai-eval.ps1 -Agents`.
- [~] P6 Azure OpenAI (gpt-4.1-mini, text-embedding-3-small): preparation on `main` as `1d923a5` (pushed with approval; CI run 13 green: 14 images built and scanned, unit, mocked-Azure, contract, live and restart suites passed, nothing published); **real-Azure verification pending** (the user creates the resource and deployments manually).
  - **Agents:** validated model help with `AI_PROVIDER=azure` only: support intent fallback, tool proposals for all four agents (through `tools.authorize`; wording search and policy answers rules-only), grounded explanations; deterministic scores, notes, suggestions and human review unchanged.
  - **Limits:** `AGENT_MAX_MODEL_CALLS`, JSON-mode output validated by schema, configurable timeout; agent-service shares the AI usage ledger in Compose.
  - **Embeddings:** `embedding_space` per chunk, vector search within one space, migration of existing indexes, size check, admin index status, `seed-knowledge.ps1 -Reindex/-Status`, cache key includes provider and space.
  - **Tests:** 20 mocked-Azure agent tests, JSON/embedding/settings tests, embedding-space tests; all suites, evaluations, live (after the Compose contract update) and the restart check green.
  - **Guide:** `docs/azure-openai-setup.md` (portal steps, `.env`, commands, cost, rollback).
  - **Still to do with Azure:** check, reindex, smoke test, optional paid evaluations, calibrate `RAG_MIN_SIMILARITY`; push and CI only on approval.
- [x] P7 Ask CoverWise memory (2026-12-11; pushed to `main` as `f9ea6c2` with approval; CI run 14 green: 14 images built and scanned, unit, contract, live memory and restart suites passed on PostgreSQL, nothing published).
  - **Short-term:** conversation topic (intents + claim/policy numbers, never statuses) for follow-ups; explicit words win; ambiguous references and references with nothing to refer to get a clarifying question; a coverage follow-up is scoped to the policy discussed; chat restored after a reload (`sessionStorage`, per user).
  - **Episodic:** episode summary per conversation (topics, numbers, outcome); "my claim from last time" from the latest earlier chat; `support_history` intent and owner tool `my_support_history` (`GET /agents/support/history`: requests and recent chats, no text or staff notes).
  - **Semantic:** the existing RAG knowledge base, unchanged.
  - **Privacy:** customer-scoped queries, `SUPPORT_MEMORY_DAYS` (90) on retrieval and cleanup (startup + daily), Clear chat history (`DELETE /agents/support/history`: conversations, run checkpoints, rag threads via `POST /internal/conversations/purge`; open requests and the audit trail kept, chat text in steps cleared).
  - **Migration:** four nullable columns added on startup; verified on the local database without data loss.
  - **UI:** New chat and Clear chat history (with confirmation) under the panel header.
  - **Tests:** agent 212, rag 52, Vitest 116, unit runner green, hard evaluation 0.976 (H09 fixed without a model), live 175 passed / 8 skipped, native restart 4 + 4, browser at desktop and 375 px.
  - Deploy health gate: `scripts/deploy/lib.sh` `wait_healthy` requires the overall gateway status (deploy, rollback and restore share it); regression tests in `tests/contract/test_deploy_health.py`.
  - PostgreSQL verification gaps closed (CI run 16 green, after run 15 exposed the loose `wait_gateway_ok` health match, fixed in `580b756`) with `scripts/ci/memory-pg-checks.sh` (CI only, disposable database): Clear chat history checked row by row in PostgreSQL; migration of a simulated pre-P7 table with existing conversations, escalations and runs keeps every value; a second start migrates nothing.
  - **Not done:** real-Azure behaviour; non-English follow-ups still need the model (H04).
- [x] P0 pushed to `main` with approval (`7adc805`, `a31e10b`, `004a111` restart check, `34caa3c` fix).
  - CI run 5 failed: a deadlock in PostgresSaver setup. The checkpointer is now built at startup.
  - **CI run 6 (48299503962) is green:** 14 images built and scanned; live suites, PostgreSQL checkpointing, a paused workflow surviving restarts, human-in-the-loop resume, and the core app all pass.
  - `CI_PUBLISH=false` (set by the user), so nothing was published.
