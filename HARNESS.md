# HARNESS.md — Development & validation harness

How an engineer or AI agent runs, tests, observes and validates CoverWise. All commands are PowerShell, run from the repository root.

## 1. Execution modes

| Mode | When | How |
|---|---|---|
| **Native (current host)** | Docker unavailable ("Virtualization support not detected"), no PostgreSQL admin access | Uvicorn per service + Vite; **8 separate SQLite DBs** in `data/<service>.db` |
| Containers (future) | Host with virtualization | `docker compose --env-file .env up --build -d` — PostgreSQL 16 with one DB + restricted role per service (`scripts/db/init-db.sh`) |

The code is identical in both modes; only `<SERVICE>_DATABASE_URL` and `<SERVICE>_SERVICE_URL` differ (set by `docker-compose.yml`).

## 2. Harness components

| Component | Location |
|---|---|
| Environment template / generated secrets | `.env.example` → `scripts/setup.ps1` creates `.env` with random `JWT_SECRET`, `INTERNAL_SERVICE_TOKEN`, DB passwords |
| Dependency management | `requirements-dev.txt` (native venv, Python 3.12), per-service `requirements.txt` (images), `frontend/package.json` |
| Dockerfiles | `services/*/Dockerfile`, `api-gateway/Dockerfile`, `frontend/Dockerfile` (build context = repo root) |
| Orchestration | `docker-compose.yml` (health-check-gated `depends_on`) / `scripts/start.ps1` natively |
| DB initialisation | Native: SQLAlchemy `create_all()` on startup creates each service's SQLite file. Containers: `scripts/db/init-db.sh` creates DBs + roles, then `create_all()` |
| Seed data | `services/auth-service/app/seed.py` (admin + demo users from env), `services/catalog-service/app/seed.py` (6 providers, 4 categories, 16 plans) — idempotent |
| Health checks | `GET /health` on every service (`{status, service, database}`), `GET /health/services` on the gateway (aggregated) |
| Structured logging | JSON lines per request (`ts, level, service, request_id, method, path, status, duration_ms`) → `logs/<service>.log`; no bodies/tokens/PII |
| Unit tests | `services/*/tests`, `api-gateway/tests` (pytest + TestClient, temp SQLite, outbound calls faked); `frontend/src/test` (Vitest) |
| API contract tests | `tests/contract` — live `/openapi.json` of each service must expose the documented endpoints; health + error envelope shape |
| Integration / authz tests | `tests/integration` — 401/403/404 rules, forged tokens, internal-route blocking, cross-customer isolation, CORS |
| End-to-end validation | `tests/e2e` — full customer journey + admin plan management through the gateway |
| Lint / quality | `ruff.toml` (Ruff incl. security rules `S`), `frontend/eslint.config.js` |

## 3. Scripts

| Script | Purpose |
|---|---|
| `scripts\setup.ps1` | One-time: venv + pip install, `.env` with generated secrets, `npm install` |
| `scripts\start.ps1 [-NoFrontend]` | Start 8 services + gateway (+ Vite) hidden in background, write `logs\pids.json`, wait for health |
| `scripts\status.ps1 [-Watch]` | Health table of all processes (live refresh with `-Watch`) |
| `scripts\stop.ps1` | Stop only the PIDs started by `start.ps1` (plus leftover python/node on CoverWise ports) |
| `scripts\test.ps1 [-SkipFrontend]` | All unit suites (`services/common` + 12 service/gateway pytest suites + Vitest) |
| `scripts\lint.ps1` | Ruff + ESLint |
| `scripts\e2e.ps1` | Live suites (contract, integration/authz, e2e) — requires a running stack |

## 4. Iterative loop

**Plan → Implement → Execute → Test → Observe → Fix → Validate**

1. Write/confirm acceptance criteria (ARCHITECTURE.md §2.1).
2. Implement within the owning service only.
3. `scripts\test.ps1` (fast, no running stack needed).
4. `scripts\stop.ps1; scripts\start.ps1` then `scripts\e2e.ps1`.
5. Observe: `scripts\status.ps1`, `Get-Content logs\<service>.log -Tail 50`, `logs\<service>.err.log` for startup errors. Correlate with the `X-Request-ID` returned to the client.
6. Fix, rerun the failing suite, then the full set.
7. `scripts\lint.ps1`; update `TASKS.md`. A feature is complete only when all suites pass.

Rules: never skip/xfail a failing test, never weaken a security check to get green, never report a result that was not actually executed.

## 5. Issues found and fixed by the harness during development

| Symptom | Root cause | Fix |
|---|---|---|
| Login returned 422 for `@coverwise.test` accounts | `email-validator` rejects the reserved `.test` TLD | Regex-based `normalize_email` in the shared lib |
| Compare took 8.7 s; e2e suite ~2 min | On Windows `localhost` resolves to IPv6 first, Uvicorn binds IPv4 → ~2 s fallback per hop | Service URLs default to `127.0.0.1` |
| Each service-to-service call cost ~300 ms | New `httpx` client (TLS context) per call | One pooled `httpx.Client` per process |
| Quote breakdown showed multipliers as ₹ and duplicated totals | No type on breakdown lines | Backend tags lines `kind: amount/factor`; UI formats accordingly |
| `.env` comments garbled after PowerShell edit | Windows PowerShell 5.1 reads/writes ANSI + BOM | setup.ps1 reads UTF-8 and writes UTF-8 without BOM |

## 6. Core platform validation results (2026-12-01, before AI Phase 1; current results are in §7)

| Check | Result |
|---|---|
| Ruff | 0 errors |
| ESLint | 0 errors (11 `react-refresh/only-export-components` warnings) |
| Backend unit tests | 64 passed (auth 9, customer 6, catalog 5, quote 8, policy 9, payment 10, claims 6, notification 4, gateway 7) |
| Frontend unit tests (Vitest) | 25 passed |
| Live contract + integration + e2e | 29 passed |
| Health | 8 services + gateway `ok`, all databases `up` |
| Manual browser journey | Login → browse → compare → quote → buy → pay → claim → admin approve → notifications ✔ |

## 7. Enterprise AI Phase 1 harness (branch `feature/enterprise-ai`)

| Script | Purpose |
|---|---|
| `scripts\seed-knowledge.ps1 [-Reindex]` | Upload the 18 fictional PDFs in `data-seed\knowledge` through the gateway as admin and wait for indexing; `-Reindex` re-runs extraction/chunking/embedding for every active document |
| `scripts\ai-eval.ps1 [-K 6]` | Retrieval evaluation on `tests\ai_eval\golden_questions.jsonl` (67 scored questions + 1 access-control probe): hit@1, recall@k, MRR, fact coverage, access leaks → `logs\ai-eval-retrieval.json`; exits 1 if recall@6 < 0.90 or any leak |
| `scripts\knowledge\generate_policy_documents.py` | Regenerates the PDFs (printed with local Edge) and the golden set from the catalog seed data |

| `scripts\check-azure-openai.ps1` | Two tiny Azure calls to verify endpoint, key, API version and deployments; never prints the key |
| `scripts\ai-usage.ps1` | Today's token usage, estimated USD cost, remaining daily budget and active guards |

**Azure cost guards** (`coverwise_ai/usage.py` + `settings.py`, 23 offline tests):
- **Daily cap:** `AI_DAILY_TOKEN_LIMIT=100000` (default). The worst case is about $0.16/day if the whole limit went to gpt-4.1-mini output at $1.60/1M.
- **Reserve, then reconcile:** each attempt reserves its worst-case tokens atomically in `data/ai-usage.db`. The ledger is shared by rag-service and document-service, so concurrent requests can't slip past the cap.
- **Retries:** a rate-limited (429) attempt costs 0; timeouts and 5xx are charged their input estimate. There is 1 retry, and it reserves budget again.
- **Abandoned streams:** charged their full reservation.
- **Per-call limits:** 2 concurrent calls per process, 500 output tokens.
- **Model parameters from `.env`:**
  - `AZURE_OPENAI_TOKEN_PARAM`: `max_completion_tokens` (default) or `max_tokens`.
  - `AZURE_OPENAI_REASONING_EFFORT`: reasoning models only; not sent unless set.
  - `AZURE_OPENAI_TEMPERATURE`: non-reasoning models only; not sent unless set.
  - Invalid values fail before any Azure call.
  - `check-azure-openai.ps1` sends the same parameters as the services.
- **When the cap is reached:** the API returns `429 AI_BUDGET_EXCEEDED` and makes no Azure call.

**Local loop (offline, `AI_PROVIDER=fake`):** `test.ps1` → `stop.ps1; start.ps1` → `seed-knowledge.ps1` → `e2e.ps1` → `ai-eval.ps1`.

**pgvector integration on the Azure VM (isolated, does not touch the live stack):**
```bash
cp .env.ai-test.example .env.ai-test          # set a strong AI_TEST_DB_PASSWORD
docker compose -f docker-compose.ai-test.yml --env-file .env.ai-test up -d pgvector
docker compose -f docker-compose.ai-test.yml --env-file .env.ai-test --profile tests run --rm rag-pgvector-tests
docker compose -f docker-compose.ai-test.yml --env-file .env.ai-test down     # -v also deletes the test volume
```
Or in one step: `bash scripts/vm/run-pgvector-tests.sh` (creates `.env.ai-test` with a random password, checks the port, runs the tests, prints the pgvector version and indexes, then removes the test containers and volume; `KEEP=1` keeps them). The same rag-service tests then run against PostgreSQL + pgvector (HNSW, tsvector, iterative scan). Locally (no Docker), set `RAG_TEST_DATABASE_URL` to any pgvector database to do the same.

**Results (re-run 2026-12-03, fake provider, SQLite; pgvector row from 2026-12-02):**
| Check | Result |
|---|---|
| Ruff / ESLint | 0 errors (11 pre-existing ESLint warnings) |
| Backend unit tests | 181 passed (common 47 incl. 23 cost-guard tests, auth 9, customer 6, catalog 5, quote 8, policy 9, payment 10, claims 37 incl. 31 claim-document tests, notification 4, document 10, rag 25, gateway 11) |
| Frontend unit tests | 54 passed (11 assistant/knowledge-base, 16 claim-document tests) |
| Live suites | 37 passed (contract + health for 10 services, authz, both e2e journeys, Policy Assistant e2e, claim documents e2e) |
| Retrieval eval | recall@6 1.00 · hit@1 0.91 · MRR 0.948 · fact coverage@3 0.974 · 0 access leaks |
| pgvector on the Azure VM | 23 passed: PostgreSQL 16.16, pgvector 0.8.7, `ix_chunks_hnsw` + `ix_chunks_tsv` present; test stack removed; live stack untouched |
| Not yet run | Real Azure OpenAI quality (needs the resource) |

**Issues found and fixed during Phase 1:** cover blocks (title + version line) outranking real sections → dropped short "Overview" blocks (fact coverage 0.79 → 0.97); sentence splitting broke "Rs. 7,777" and then merged sentences ending in "…years." → word-boundary abbreviation rule; gateway streamed raw bytes while dropping `content-encoding` → decoded `aiter_bytes()`.

## 8. Claim supporting documents harness
| Item | Detail |
|---|---|
| Unit tests | `services/claims-service/tests/test_claim_documents.py` (31). Fictional documents come from `tests/docs.py`: invoice images, a text-layer PDF, a scanned PDF and malicious samples (renamed executable, active-content PDF, encrypted PDF, decompression bomb, truncated image, oversize) |
| Real OCR | 3 tests run Tesseract on PNG, JPEG and scanned-PDF invoices. They are skipped only when Tesseract isn't installed (it is on this host and in the claims image) |
| Live test | `tests/e2e/test_claim_documents.py`: upload through the gateway, background checks, stranger access 404, admin download/verify, claim decision stays manual, closed claim rejects uploads |
| Configuration | `OCR_ENGINE` (`tesseract` / `none`), `TESSERACT_CMD`, `CLAIM_DOCUMENTS_DIR` (default `data/claim-documents`; Docker volume `claimdocs`) |
| VM staging | `bash scripts/vm/staging.sh all` on the VM, from a separate checkout. Rehearses upgrade and rollback against copies of the live images in project `coverwise-staging` (localhost ports, own volumes and secrets). Runs the image tests with real Tesseract and the live e2e, and checks the live containers are untouched. Plan: `docs/deployment-claim-documents.md` |
| Observe | `logs/claims-service.log`: `document_uploaded`, `document_checked` (with status), `document_check_failed`. No file contents or OCR text are logged |

## 9. KYC, security and grounding harness (2026-12-04)
| Item | Detail |
|---|---|
| KYC | `services/customer-service/tests/test_kyc.py` (23 tests) with fictional documents from `tests/kyc_docs.py`: real Tesseract on generated card images, plus text PDFs. Live: `tests/e2e/test_kyc.py`. Frontend: `src/test/kyc.test.jsx` (13) |
| Guardrails | `services/common/tests/test_security_guards.py`: obfuscated injection, exfiltration, PII, log masking, limiter. Gateway tests for limits and headers. Auth tests for lockout. Live: `tests/e2e/test_security.py` (headers, per-IP login limit, account lockout, injection refusal) |
| Grounding | `services/common/tests/test_grounding.py`, plus rag-service tests for scope refusals, dropped invented numbers, ungrounded refusal, prompt leak, planted chunk, per-document cap, plan-name filter |
| Evaluation | `.\scripts\ai-eval.ps1 -Answers` adds `tests/ai_eval/run_answer_eval.py`. Free with the fake provider; with Azure configured every question is a paid call |
| Live rate limits | `tests/conftest.py` gives each live request a random fictional `X-Forwarded-For` (198.18.0.0/15), so the suite isn't throttled. `test_security.py` uses its own fixed address to test the limits |
| Deploy scripts | `bash -n` on `scripts/deploy/*.sh`; `docker compose -f docker-compose.yml -f scripts/deploy/docker-compose.prod.yml config` (only gateway and frontend published, on 127.0.0.1); PowerShell parse checks plus `push-to-vm.ps1 -DryRun` and `azure-create-vm.ps1` (prints only) |

**Results (2026-12-04, native SQLite stack):**
- `lint.ps1`: 0 errors.
- `test.ps1`: 285 backend + 70 frontend passed (after the security review below).
- `e2e.ps1`: 42 passed.
- Retrieval evaluation: hit@1 0.985, recall@6 1.0, MRR 0.988, fact coverage@3 0.974, 0 leaks.
- Answer evaluation (fake model): answer rate 1.0, fact accuracy 0.946, citation accuracy 0.97, grounding score 1.0, refusal accuracy 10/10.

**Security review fixes (2026-12-04)**, tested in `services/customer-service/tests/test_kyc_protection.py` (8), plus gateway proxy cases and 3 rag streaming tests:
- KYC files are encrypted at rest (AES-GCM, bound to the storage path).
- Original file names are no longer kept.
- Retention purge, with 410 after deletion.
- Admin view and download audit log.
- KYC is labelled "simulated" in the API and UI.
- Trusted proxies default to loopback; malformed `X-Forwarded-For` falls back to the peer.
- Streaming releases only validated sentences.

## 10. Containerized AI profile harness (2026-12-04)
| Check | How |
|---|---|
| Static Compose rules | `tests/contract/test_compose.py` (7 tests, no Docker engine needed). Checks: AI services only in profile `ai`; no core dependency on them; switches default off; named volumes; restricted DB roles; no hardcoded passwords; read-only one-shot seed; no internal ports in prod. Runs with `e2e.ps1`, or on its own: `.venv\Scripts\python.exe -m pytest tests/contract/test_compose.py` |
| Real Compose parser | `docker compose --env-file <dummy env> -f docker-compose.yml [-f scripts/deploy/docker-compose.prod.yml] [--profile ai] config`, for all 4 combinations. Core: 11 services and no AI. AI: 15 services. Prod publishes only the gateway and frontend, on 127.0.0.1 |
| Shell scripts | `bash -n scripts/deploy/*.sh scripts/db/init-knowledge-db.sh` |
| Not run here | Starting the containers needs a Docker engine (this Windows Server host has none). Run `docker compose --profile ai up --build -d` and `scripts/deploy/deploy.sh` on a Linux host or VM before relying on them |

## 11. Docker Hub image pipeline harness (2026-12-07)
| Check | How | Result |
|---|---|---|
| Image scanner | `tests/contract/test_image_scan.py`: synthetic `docker save` archives (OCI and legacy layouts, gzip layers). Cases: a file deleted in a later layer; forbidden files; `.env` secret values in content, history and config; ARG/ENV/RUN build args; labels; vendor-path warnings; tokens; exit codes | 19 passed |
| Scanner on real base images | Config and history checks on the public `python:3.12-slim` and `node:20-alpine` configs (registry API, read-only) | No false positives |
| Compose rules | `tests/contract/test_compose.py` gains 5 hub-overlay tests: one repository with the service in the tag, frontend variants, seed reuses the document image, no secret build args or labels, official images not republished | 12 passed |
| Compose parser | `docker compose ... -f scripts/deploy/docker-compose.hub.yml --profile ai config`, with both frontend variants; a missing `DOCKERHUB_REPO`/`IMAGE_TAG` fails clearly | ok |
| Deploy, rollback and publish flows | A mock `docker`/`curl` in a scratch copy. Scenarios: first hub deploy; unhealthy deploy with automatic rollback; AI-profile deploy (frontend `-ai`, seed awaited); manual rollback and roll-forward; failed pull changes nothing; publish dry run; public repository refused; private repository needs confirmation; 13 pushes; a scan failure blocks the push | 37/38. The one miss is `chmod 600`, which NTFS ignores under Git Bash |
| Not run here | Real builds, `docker save` of real images, Docker Hub push and pull, and containers. They need the Azure VM (no Docker engine on this host) | Pending |

Also fixed while testing: `smoke()` in `lib.sh` used `curl -f … | grep -q` under `pipefail`. That would have failed every deploy on a real VM: a 401 makes `curl -f` exit non-zero, and `grep -q` can close the pipe early. It now compares status codes and bodies captured into variables.

**Scanner fixes after the first real build on the VM (2026-12-07; 13 images built from `5409e1a`):**
- **Directory entries.** `/data/kyc-documents` and `/data/claim-documents` are volume mount points that the customer and claims Dockerfiles create (`mkdir` + `chown`). `/var/backups` comes empty with Debian. These failed as "backups / uploaded documents". Now:
  - directory entries for data locations are allowed;
  - every file inside them still fails;
  - `.git` and `.claude` directory entries still fail.
- **Root-level dotfiles were missed** (found while fixing the above). `lstrip("./")` turned `.env` and `.git/config` at the image root into `env` and `git/config`. Paths are now normalised without dropping the leading dot.
- **Files over 20 MB were not content-scanned.** They are now read in 8 MB chunks with an overlap of at least 4 KB, or the longest `.env` secret if longer, so nothing is skipped. On Linux these are likely `/usr/local/bin/node` and numpy's OpenBLAS library.
- **Dependency warnings were reviewed** against the same pinned packages (`.venv`) and `frontend/node_modules`. Only two kinds:
  - `cryptography/.../serialization/ssh.py` (plus its `.pyc`): the OpenSSH key-format marker constant, with no key material;
  - PyJWT's `METADATA`: the README example token.

  Both are now listed as "known" findings, each pinned to that file and that pattern. A `.env` value in those files, another pattern in them, the same pattern in any other package, or the same text in application code is still reported. Use `SCAN_VERBOSE=1` to list them. `node_modules` had no findings.
- **Tests.** `tests/contract/test_image_scan.py` now has 37 tests (18 new). The 11 that target the fixed behaviour fail against the scanner from `5409e1a`.

## 12. CI/CD pipeline and deployment fixes harness (2026-12-07)
| Check | How |
|---|---|
| Workflow rules | `tests/contract/test_ci_workflow.py` checks: push-to-main and manual triggers only; a read-only token; GitHub's own actions pinned to commit SHAs; checkout keeps no token; the images job needs the unit tests; the order build → live tests → publish; publish only on main with `CI_PUBLISH == 'true'`, and only through `publish-images.sh --no-build`; secrets only in the login step; logout always runs; fake AI provider; generated secrets masked; no artifacts, no deploy |
| Publish safety | `tests/contract/test_publish_images.py` runs the real `publish-images.sh` with a fake `docker`/`curl`. Preflight only queries the registry. `--no-build` scans all 13 images before pushing. Each of these stops the publish with nothing pushed: existing tags (all or some), access denied, network errors, public, unknown or unconfirmed visibility, a missing image. A dry run never contacts the registry |
| DB readiness | `services/common/tests/test_db_ready.py`: waits, gives up without leaking the URL, SQLite is always ready. `test_compose.py` checks both healthchecks: TCP plus the init script's last step, `$$POSTGRES_PASSWORD`, a start period |
| Storage ownership | `test_compose.py`:<br>- `storage-init`/`ai-storage-init` repair every document volume before its service starts;<br>- the init jobs are minimal: official image, no network, read-only, 3 capabilities, no env;<br>- every Dockerfile uses uid/gid 10001 and creates its data directories with mode `0700`;<br>- `restore.sh` sets the same owner and mode.<br>Scanner: the `/data/blobs` and `/data/ai-usage` mount points are allowed; files inside them fail |
| Live Compose run | `scripts/ci/live-tests.sh` on the GitHub runner: root-owned volumes repaired, writes as uid 10001, zero restarts and zero database waits, live suites, restart recovery. Runs on GitHub only, because this host has no Docker engine |

**Causes fixed (first Azure deployment, 2026-12-07):**
- **PostgreSQL readiness.** `pg_isready -U postgres` uses the local socket. The socket also answers while the entrypoint's temporary init server runs (`listen_addresses=''`), before the roles and databases exist and with a restart still pending. So services passed `service_healthy` too early. Now:
  - the healthchecks require TCP on 127.0.0.1 plus the init script's last result;
  - services retry their first connection for up to 90 s.
- **Volume ownership.** The document-service and rag-service images had no `/data/blobs` or `/data/ai-usage` directories. Docker therefore created those volumes owned by root, and uploads failed. The images also gave appuser uid 10001 but an arbitrary system gid. An image change does not fix volumes that already exist, hence the `storage-init` jobs.

**First GitHub run (575cabf, run 47818384244): failed in the unit job.** The `claims-service` and `customer-service` suites failed because the runner had no Tesseract. The OCR layer then falls back to "no OCR" for every document, including PDFs with a text layer, and most claim and KYC checks end in manual review. Both images install `tesseract-ocr`, so the unit job now installs the same packages, and `unit-tests.sh` stops early with a clear message when Tesseract is missing. This was reproduced locally with `TESSERACT_CMD` pointing to a missing file, which gives the same failures. All other suites passed on the runner: Ruff, the other 9 pytest suites, the offline contract tests, ESLint (warnings only), Vitest and the build. The images job was skipped, so nothing was built or published.

**Second GitHub run (6da6869, run 47819649150): 136 of 137 live tests passed; `test_cors_restricted` failed.** The unit job passed, and so did the registry preflight and the build and scan of all 13 images. In the live job:
- containers: all started, with no restarts and no database waits;
- storage: both storage-init jobs exited 0, and the ownership and write checks passed;
- the knowledge seed succeeded.

The cause of the CORS failure:
- The CI `.env` comes from `generate-env.sh --domain localhost`. That writes the production-style `CORS_ORIGINS=https://localhost`, the site's own origin behind Nginx.
- The CI stack is the base Compose file, which serves the frontend at `http://localhost:5173`, so the gateway rejected that origin's preflight (400, no `Access-Control-Allow-Origin`).

Reproduced with the gateway app locally: `https://localhost` gives 400 and no header; the CI value gives 200 and `http://localhost:5173`; `http://evil.example` is rejected in both cases.

The fix: `scripts/ci/docker-compose.ci.yml` sets the gateway's `CORS_ORIGINS` to the base stack's frontend origins, the same allow-list as `.env.example`. Compose `environment` overrides the `.env` value for the CI gateway only. Production (`generate-env.sh`, `docker-compose.prod.yml`) is unchanged, and the test is unchanged.

**Sanitized failure annotations** (`scripts/ci/annotate.py`, tested in `tests/contract/test_ci_annotations.py`): GitHub step logs need a sign-in, so CI failures now also appear as error annotations on the public run page:
- failing pytest tests, from JUnit XML, with file and test id;
- `die` messages from `live-tests.sh` and the deploy kit (`lib.sh`, so publish/scan errors too);
- unhealthy containers (states only, no log text);
- Ruff findings (`--output-format github`).

Every message is sanitized before it is shown:
- `.env` secret values become `***`;
- token-shaped strings become `***`: JWTs, Bearer tokens, Docker Hub/GitHub/AWS/OpenAI-style keys, private key blocks, URL credentials, and `NAME=value` / JSON pairs with secret-looking names;
- each message becomes one line of at most 400 characters, encoded so it cannot start another workflow command.

Outside GitHub Actions nothing changes.

**Third and fourth GitHub runs (2026-12-09): the CI/CD pipeline is complete.**

| Run | Commit, trigger | Result |
|---|---|---|
| 48281542648 | `555c03c`, push to main | All green: unit job (Tesseract, Ruff, all pytest suites, offline contract tests, ESLint warnings only, Vitest, build); Docker Hub login; preflight; build and scan of all 13 images, no findings; live Compose tests (storage repair and writes, zero restarts and DB waits, knowledge seed, 137 live tests incl. `test_cors_restricted`, restart recovery). Publish skipped (`CI_PUBLISH=false`). About 9.5 min |
| 48284676894 | `555c03c`, manual run with `CI_PUBLISH=true` | Green; 13 images published as `1deepanjan1/coverwise:<service>-555c03c`. Docker Hub shows 26 tags in total (user-verified) |

Main step times on the free runner (run 48281542648):
- disk clean-up: 92 s;
- preflight: 17 s;
- build and scan of 13 images: 228 s;
- live Compose tests: 64 s.

## 13. Multi-agent (LangGraph) harness: P0 foundations (2026-12-09)

| What | Command | Result (2026-12-09) |
|---|---|---|
| agent-service unit suite (fake services; flows, security, state) | `cd services\agent-service; ..\..\.venv\Scripts\python.exe -m pytest -q tests` | 44 passed |
| New internal endpoints | `pytest services/claims-service/tests/test_internal_review_bundle.py`, `pytest services/customer-service/tests/test_internal_kyc_summary.py` | 3 + 4 passed (run in either order) |
| Gateway agent routes | `cd api-gateway; pytest -q tests` | 19 passed |
| Compose and CI contracts (14 images, agent-service, knowledge-db-init) | offline contract tests in `scripts/ci/unit-tests.sh` | 120 passed |
| Full unit runner, GitHub Actions mode | `GITHUB_ACTIONS=true SKIP_FRONTEND=1 bash scripts/ci/unit-tests.sh` | all suites passed, 0 annotations (frontend unchanged, skipped locally) |
| Live, native stack (12 services incl. agent-service) | `scripts\start.ps1 -NoFrontend`, then `pytest tests` | 165 passed, incl. `tests/e2e/test_agents.py` |

**What the tests prove:**
- **Shared state:** the Fraud agent reuses the Claim agent's evidence (one bundle request), and the dedup reducer leaves no duplicated items after hand-offs.
- **Tool calling:** tools are planned in rounds, each using earlier evidence.
- **Routing:** cases reach the right agent (supervisor), and a missing subject or exhausted budget takes the right path.
- **Collaboration:** the claim → fraud hand-off appears in the trace.
- **Checkpointing:** a run waiting for review resumes after a simulated restart, and no token, policy name, phone number or email appears in the checkpoint or agent database files.
- **Human in the loop:** every admin case waits at `human_review`. The live test approves the claim through the existing endpoint, resumes, and `observed_outcome=APPROVED` is recorded, while the claim stayed `SUBMITTED` until the person acted.
- **Authorization:**
  - each refusal code is tested (tool not allowed, wrong role, no token, out of scope, bad arguments);
  - the admin endpoints return 403 for customers;
  - the supervisor refuses customer actors for admin cases, even when the graph is called directly;
  - two customers see only their own claims, live too.
- **Read-only:** every downstream call in the flows is a GET except the wording search, and write or decision tools cannot be registered.

**Paused workflow across a restart** (`tests/e2e/test_agent_restart.py`, two phases; skipped without `AGENT_RESTART_PHASE`):
- `prepare` pauses a claim review at human review;
- the stack restarts;
- `verify` checks that the run is still waiting with the same evidence, its review task is open, and the policy and claim are unchanged. Then a person rejects the claim on the existing endpoint, and the resumed run records `REJECTED`.

Natively (full stop/start of every process, SQLite checkpointer) this passed on 2026-12-09. `scripts/ci/live-tests.sh` runs it around the restarts of postgres, knowledge-db and the services, agent-service included (PostgreSQL checkpointer).

**Verified in CI only** (run 6, below): the PostgreSQL checkpointer, `knowledge-db-init` and the 14-image build.

**CI run 5 (48296087871, `004a111`, 2026-12-09, `CI_PUBLISH=false`):**
- Passed: the unit job; the build and layer/config/history scan of all 14 images.
- Failed: the live tests. Both agent e2e tests got gateway 503s (agent-service did not answer within 10 s).
- **Root cause:** a deadlock that only happens with PostgreSQL.
  - The checkpointer was built lazily inside the first request. While holding the graph lock, `PostgresSaver.setup()` ran `CREATE INDEX CONCURRENTLY`, which waits for every older transaction in `coverwise_agent`.
  - The status request (`GET /runs/{id}`) held such a transaction while waiting for the graph lock.
  - SQLite (native runs and unit tests) has no such wait, so it could not show up locally.
- **Fix:** agent-service builds the checkpointer and graph at startup (the app factory's startup hook), before any request. `tests/test_startup.py` fails without the fix.
- Also fixed: the "Containers not healthy" annotation listed one-shot jobs that had exited 0, because the empty Health column shifted the fields.

**CI run 6 (48299503962, `34caa3c`, 2026-12-09, `CI_PUBLISH=false`): all green, publishing skipped.**
- **Unit job:** passed. Its only annotations are the frontend fast-refresh lint warnings, which predate this work.
- **Images:** registry preflight passed; all 14 images built, and their layers, config and history were scanned.
- **Live Docker Compose tests:** passed in 69 s (run 4: 72 s). Together they show:
  - **Init jobs:** `knowledge-db-init` and the other one-shot jobs exited 0.
  - **Startup:** containers didn't restart, and no service had to wait for its database.
  - **Live suites:** the full live suite passed, including the agent end-to-end tests with the PostgreSQL checkpointer.
  - **Restart recovery:** a claim review paused at human review survived restarts of postgres, knowledge-db and the services (agent-service included). It was still waiting with the same evidence and an open review task, and the policy and claim were unchanged. It then resumed and recorded the person's `REJECTED` decision from the existing claims endpoint.
- **Evidence:** taken from the step results and annotations. The job logs need a GitHub sign-in.

## 14. Fraud Detection Agent (P1, 2026-12-09)
| Check | Command | Result (2026-12-09) |
|---|---|---|
| Scorer unit tests (each signal, bands, cap, determinism, no protected attributes, no side effects) | `cd services\claims-service; ..\..\.venv\Scripts\python.exe -m pytest -q tests` | 100 passed (incl. 7 endpoint, 5 evaluation gate) |
| Synthetic evaluation report | `.venv\Scripts\python.exe services\claims-service\tests\fraud_eval.py` | 32 scenarios; HIGH recall 1.00 (target >= 0.90); normal at MEDIUM+ 0.00 (target <= 0.10); expected signals 1.00; every signal explained |
| KYC-signals endpoint | `cd services\customer-service; pytest -q tests` | passed (3 new) |
| agent-service (fraud subgraph routing, grounding, fallback, authorization, no PII in checkpoints) | `cd services\agent-service; pytest -q tests` | 62 passed |
| Frontend (panel, hook, high-risk filter, no fraud wording in customer code) | `cd frontend; npx vitest run; npx eslint src` | 79 passed; 0 errors (11 older fast-refresh warnings) |
| Full unit runner | `GITHUB_ACTIONS=true SKIP_FRONTEND=1 bash scripts/ci/unit-tests.sh` | all suites passed, 120 offline contract tests |
| Live, native stack | `scripts\start.ps1 -NoFrontend`, then `pytest tests` | 166 passed, 2 skipped (restart phases) |

- **Live fraud e2e** (`tests/e2e/test_agents.py`): two customers upload the same bill file; the admin's `fraud_screen` run is HIGH (`DUPLICATE_FILE_OTHER_CUSTOMER` +65), escalated, explained from the template, with no names in the assessment. The claim stays `SUBMITTED`, the case shows in `review-tasks?band=HIGH`, and the customer gets 404/403 on the run, the queue and the internal endpoint.
- **Browser check:** admin claims queue -> "High fraud risk (AI)" lists the flagged claims; the review dialog shows the "Fraud risk check" panel (band, score, signals with evidence, next steps, advisory notice); no console errors.
- **Evaluation caveat:** the scenarios were written with the weights. The first run found two misses (a customer reusing their own document plus one more 20-point signal scored 60) and a signal without evidence; the same-customer duplicate weight went 40 -> 45 and the no-documents signal now cites the claim. Perfect scores here show consistency with the documented rules, not real-world accuracy.

**CI run 7** (48488203791, `e4b0d6c` pushed to main with approval, 2026-12-10, `CI_PUBLISH=false`): green.
- **Unit job:** passed (ruff, 11 services + common, offline contracts, ESLint, Vitest, vite build). Only the older frontend fast-refresh lint warnings were annotated.
- **Images:** registry preflight passed; all 14 images built, and their layers, config and history were scanned. Publishing was skipped.
- **Live Docker Compose tests:** passed. That includes the P1 fraud e2e (two customers share a bill: HIGH, escalated, claim unchanged, 404/403 for the customer) with the PostgreSQL checkpointer, the P0 agent tests, the paused-workflow restart check and the core suites.
- **Evidence:** step results and annotations. Job logs need a GitHub sign-in, so per-test counts were not read.

## 15. KYC Verification Agent and Admin AI review (P2, 2026-12-10)
| Check | Command | Result (2026-12-10) |
|---|---|---|
| KYC assessment unit tests (notes, hard failures, mismatches, missing data, pending/manual, identity bands, every `kyc_checks` code has a rule, no approve/reject wording, pure) and the internal endpoint (token, GET only, decision unchanged, no identity data) | `cd services\customer-service; ..\..\.venv\Scripts\python.exe -m pytest -q tests` | 77 passed (28 assessment, 5 evaluation gate) |
| Synthetic evaluation report | `.venv\Scripts\python.exe services\customer-service\tests\kyc_eval.py` | 20 cases through the real `kyc_checks`; note+band agreement 0.95 (gate >= 0.90); band 1.00; no miss on LIKELY_INVALID/HIGH; expected codes raised; every reason cited and explained |
| agent-service (KYC routing per note and band, pending/manual paths, outage fallback, template/grounded/fallback explanations, HITL resume, restart then resume, GET only, allow-list, customers blocked, queue filters, legacy P0 drafts, no identity data in state or DBs; fraud tests unchanged) | `cd services\agent-service; ..\..\.venv\Scripts\python.exe -m pytest -q tests` | 81 passed |
| Frontend (AI KYC note panel, AI review queue/filters/detail, hooks, no note wording in customer code; fraud panel tests unchanged) | `cd frontend; npx vitest run; npx eslint src; npm run build` | 91 passed; 0 errors (11 older fast-refresh warnings); build ok |
| Full unit runner | `GITHUB_ACTIONS=true SKIP_FRONTEND=1 bash scripts/ci/unit-tests.sh` | all suites passed, 120 offline contract tests |
| Live, native stack | `scripts\start.ps1 -NoFrontend`, then `pytest tests` | 167 passed, 2 skipped (restart phases) |

- **Live KYC agent e2e** (`tests/e2e/test_agents.py`): two accounts submit the same fictional PAN; the admin's `kyc_review` run for the second is `NEEDS_ATTENTION` / identity MEDIUM (`ID_IN_USE`) via `identity_risk`, with no PAN, last four digits, name or date of birth in the state and `recommendation: null`. The submission stays undecided; the customer gets 403 starting a case and 404/403 on the run and the queue. The admin rejects on the existing KYC endpoint, the resume records `observed_outcome: REJECTED`.
- **Browser check:** Admin → "AI review" lists tasks with kind, subject, AI suggestion, priority and outcome; the filters work; a resolved KYC task shows the assessment with cited points, findings, supporting evidence (tool names only), next steps and the recorded outcome. The KYC review dialog shows the "AI KYC note" panel after "Prepare AI review".
- **Bug found by the browser check and fixed:** `GET /agents/review-tasks?status=RESOLVED` returned 500 because five P0-era drafts store `"fraud": "NOT_SCORED"` (a string); the P1 band helper assumed a dict. Regression test added (fails without the fix).
- **Evaluation caveat:** the cases were written with kyc-v1. The one difference (K20, a name with only an initial) is kept: the existing name check accepts it, so the note is LOOKS_CONSISTENT where a reviewer might want attention.

**Identity band NOT_CHECKED (2026-12-10, after run 8).** A manual test found a wrong PAN (no readable ID number, someone else's name, no DOB) shown as identity risk LOW: the duplicate check could not compare a number it never read. The band is now NOT_CHECKED in that case, with the reason; positive indicators keep MEDIUM/HIGH; other rules unchanged.
- customer-service 85 passed (new: unreadable number -> NOT_CHECKED, shared file / 2 rejections / both still MEDIUM/HIGH, NO_TEXT and CHECK_FAILED, read number stays LOW); evaluation 23 cases (K19 now NOT_CHECKED; K21 the reported case, K22/K23 positive indicators kept), agreement 0.96, band 1.00.
- agent-service 83 passed (short path with "not checked" route reason, draft says "not checked, because the ID number could not be read", queue `band=NOT_CHECKED` filter). Vitest 93 passed ("Identity risk: Not checked" badge and explanation in the KYC panel, queue label, filter option).

**CI run 8** (48539128978, `6b4f2a3`, `3539ba8`, `88ccc6c` pushed to main with approval, 2026-12-10, `CI_PUBLISH=false`): green.
- **Unit job:** passed (ruff, 11 services + common, offline contracts, ESLint, Vitest, vite build). Only the older frontend fast-refresh lint warnings were annotated.
- **Images:** registry preflight passed; all 14 images built, and their layers, config and history were scanned. Publishing was skipped.
- **Live Docker Compose tests:** passed. That includes the P2 KYC agent e2e (shared PAN: NEEDS_ATTENTION / MEDIUM, waits for the admin, decision recorded) with the PostgreSQL checkpointer, the P1 fraud e2e, the paused-workflow restart check (both phases) and the core suites.
- **Why the two restart tests skip locally:** `tests/e2e/test_agent_restart.py` runs only with `AGENT_RESTART_PHASE=prepare` / `verify`, which `scripts/ci/live-tests.sh` sets around its own database and service restarts. The native harness has no Docker or PostgreSQL checkpointer to restart, so they are skipped there by design. The restart test pauses a claim (fraud) workflow; KYC runs use the same checkpointer and resume path.
- **Evidence:** step results and annotations. Job logs need a GitHub sign-in, so per-test counts were not read.

## 16. Claim Assessment Agent (P3, 2026-12-10)
| Check | Command | Result (2026-12-10) |
|---|---|---|
| Claim rules unit tests (validity, waiting period, accidents, exclusions from description and plan, amounts, co-pay, deductible, documents, late submission, pending, pure, no approve/reject/pay wording) and the internal endpoint (token, GET only, claim unchanged, no names or description, policy/catalog outages) plus the evaluation gate | `cd services\claims-service; ..\..\.venv\Scripts\python.exe -m pytest -q tests` | 123 passed (18 assessment, 5 evaluation gate) |
| Rules-stage evaluation report | `.venv\Scripts\python.exe services\claims-service\tests\claim_eval.py` | 22 cases through the real document checks; agreement 1.00; expected codes, ranges and missing evidence; every reason explained |
| Agent-stage evaluation report | `.venv\Scripts\python.exe services\agent-service\tests\claim_eval_agent.py` | 22 cases; final agreement 1.00; quality gate as expected (fraud HIGH, cover wording missing, hard rule not in wording); 85 citations, validity 1.00; reasons needing wording cited 1.00; never raised |
| agent-service (routing per suggestion, coverage-missing path, Fraud subgraph collaboration, quality gate only lowers, pending/outage paths, citations only from matching sections, injection in wording or description cannot change the route, copy unchanged, template/grounded/fallback explanations, GET + search only, customers blocked, queue `claim_suggestion`, outcome recorded, no names; P0-P2 tests updated for the new claim trace) | `cd services\agent-service; ..\..\.venv\Scripts\python.exe -m pytest -q tests` | 106 passed |
| Frontend (assessment panel, gate notice, pending/unavailable/no-cover states, buttons, claim review wiring, hook, AI review queue and detail, no assessment wording in customer code) | `cd frontend; npx vitest run; npx eslint src; npm run build` | 102 passed; 0 errors (11 older warnings); build ok |
| Full unit runner | `PYTHON=.venv/Scripts/python.exe GITHUB_ACTIONS=true SKIP_FRONTEND=1 bash scripts/ci/unit-tests.sh` | all suites passed, 120 offline contract tests |
| Live, native stack | `scripts\start.ps1 -NoFrontend`, then `pytest tests` | 167 passed, 2 skipped (restart phases, CI only) |

- **Live claim agent e2e** (`tests/e2e/test_agents.py`): an illness claim on a policy that started today, with no documents. The admin's `claim_review` run waits for review with `INITIAL_WAITING_PERIOD` and `NO_DOCUMENTS`, a bounded payable range and citations from the real rag-service wording, each from a section matching its topic; no names or description in the state. The queue shows `claim_suggestion`; the claim stays SUBMITTED; the customer gets 403/404 and sees no assessment wording; the admin approves on the existing endpoint and the resume records `observed_outcome: APPROVED`.
- **Live sample:** the same kind of claim with a ₹22,000 bill for ₹25,000 claimed gave LIKELY_NOT_PAYABLE (waiting period, cited "4. Waiting periods"), the missing discharge summary (cited "7. How to make a claim"), CLAIM_EXCEEDS_BILLED, range ₹22,000, fraud MEDIUM, four of four topics cited; the claim stayed SUBMITTED.
- **Not done:** a browser walk-through of the new panel (the local admin session could not be handed to the browser pane in this session); the panel is covered by Vitest and the API by the live tests.
- **Runner note:** `unit-tests.sh` uses `python` from `PATH` unless `PYTHON` is set; on this host that is the system Python without the dev packages, so pass the venv interpreter as an **absolute** path (`PYTHON="$(pwd)/.venv/Scripts/python.exe"`): the runner changes into each service directory, so a relative path makes every service suite fail.

**CI run 9** (48579365267, `92e7e2e`, `b484c5e`, `44b561e` pushed to main with approval, 2026-12-10, `CI_PUBLISH=false`): **failed**, nothing published.
- Passed: lint and unit tests (all services, contracts, ESLint, Vitest, build); all 14 images built and passed the layer/config/history scans.
- Live suite: one failure, `tests/integration/test_authz.py::test_cross_customer_isolation`, annotated only as `KeyError: 'id'` (a quote or policy creation returned an error body; the test discarded it). No other failing test was annotated, so the agent (claim + fraud + RAG), KYC and core suites ran without failure. The restart/PostgreSQL checkpoint-recovery phase did **not** run, because the script stops after the suite.
- **Investigation (no root cause found):**
  - The three commits do not touch the quote, policy, payment, gateway or auth code paths the test uses; it passed in runs 1-8 and 3/3 times natively.
  - Gateway rate limits do not explain it: the suite spreads requests over random client addresses in 198.18.0.0/15, and quotes/policies have only the per-address default limit (300/60 s).
  - Policy-number collision (`CW-<CAT>-<YEAR>-` + 6 hex digits, unique column): possible, but not shown. A fresh CI database holds a few dozen policies, so the chance of a clash in a run is roughly 1 in 30,000 (birthday bound, 16^6 numbers; 1000 policies would be ~3%). If one did happen, policy-service returns 409 "A policy for this quote already exists", which would give exactly this KeyError. Not treated as the cause and no retry added, because there is no evidence.
  - Other possibilities that fit the symptom: a transient 502/503 between gateway, policy, quote and catalog under CI load. Nothing in the public annotations distinguishes them.
- **Diagnostics added so a repeat explains itself:**
  - `tests/conftest.py` `expect()` / `describe()`: failed calls report method, path, HTTP status and the error envelope's code, message and request id (never request data, headers, query values or success bodies). The isolation test uses them on every call; all its original assertions are kept, and quote/policy creation now also assert 201.
  - policy-service logs `policy_create_conflict` with `quote_policy_exists` and `policy_number_taken` when a create hits an integrity error that is not the customer's own duplicate quote. The response is unchanged; the unique constraint is unchanged.
  - `scripts/ci/annotate.py logs` + `live-tests.sh`: when the live suite fails, the services' warnings, errors, tracebacks and 5xx responses are counted from `docker compose logs` and published as up to 3 sanitized annotations, using only the event name and allow-listed fields (target, path, status, error class, rule, scope, and the two policy fields).
- Tests: policy-service 10 (new: a forced number clash is logged with `policy_number_taken=true` and no second policy gets the number); 3 new contract tests (log summary allow-list and ordering, CLI sanitizing and bounds, assertion messages without secrets). Unit runner green (contracts 123); live, native: 170 passed, 2 skipped.

**CI run 10** (48592590841, `e1c2eb3` pushed to main with approval, 2026-12-10, `CI_PUBLISH=false`): **green**, nothing published.
- Lint and unit tests passed; all 14 images built and passed the scans.
- The live step passed in full: storage ownership, database readiness, the whole live suite (including `test_cross_customer_isolation`, the P3 claim agent with the nested Fraud agent and real rag-service citations, KYC and the core app), then the restart phases. A claim review paused at human review survived restarts of PostgreSQL, the knowledge DB and the services, was restored from the PostgreSQL checkpoint, resumed after the admin's decision and recorded the outcome.
- The run 9 failure did not repeat, so the new diagnostics had nothing to report and its root cause is still unknown. If it recurs, the assertion message and the service-log annotations will show the status, error code and the services' warnings.

## 17. Customer Support Agent (P4, 2026-12-10)

| Check | Command | Result |
|---|---|---|
| agent-service (support routes, multi-intent, claim/policy/payment/KYC answers, clarification, escalation and admin queue, auto-escalation, budget 429, action/decision refusals with no writes, plan-scoped policy answers, RAG conversation carried, authorization 401/403/404/400/422, exact tool allow-list, payment path refusals) | `cd services\agent-service; ..\..\.venv\Scripts\python.exe -m pytest -q tests` | 127 passed |
| Synthetic evaluation (30 conversations, 34 turns) | `cd services\agent-service; ..\..\.venv\Scripts\python.exe -m pytest -q tests\test_support_eval.py -s` | intent accuracy 1.000 (gate ≥ 0.9), 0 expectation misses, 0 cited unsupported answers, 0 leaks, 0 internal calls |
| Frontend (support transport, status cards, clarification buttons, Talk to a person, signed-out prompt, error bubble, admin escalation table; admins keep the streamed assistant) | `cd frontend; npx vitest run; npx eslint src; npm run build` | 110 passed; 0 errors (11 older warnings); build ok |
| Full unit runner | `PYTHON="$(pwd)/.venv/Scripts/python.exe" GITHUB_ACTIONS=true SKIP_FRONTEND=1 bash scripts/ci/unit-tests.sh` | all suites passed (agent 127, contracts 123) |
| Live, native stack | `scripts\start.ps1 -NoFrontend`, then `pytest tests` | 173 passed, 2 skipped (restart phases, CI only) |

- **Live support e2e** (`tests/e2e/test_support_agent.py`): one message asks for claim status, payment status and a policy answer; the reply has the caller's claim and payment, a cited answer from a brochure uploaded to the real rag-service, no insured name and no internal words. A follow-up with an unsupported question is refused without citations. A second customer naming the first one's claim sees only their own (empty) records and gets 404 on the first one's conversation. KYC next steps, policy expiry, "Cancel my policy and verify my KYC" refused with the policy still ACTIVE, topic clarification answered on the next turn, escalation with a phone number masked in the admin queue, customer 403 on the queue and resolve, admin resolves. No token 401, admin 403, injection 400.
- **Browser walk-through** (native stack + Vite, fictional test customer with a policy and a claim): the multi-intent question showed claim and payment cards linking to the records, a next step and a cited source; "Talk to a person" returned ESC-00003 with an Open card. The panel header was fixed to wrap on phones. The admin escalation table was not opened in the browser (no local admin password available to the session); it is covered by Vitest and the live test.

**CI run 11** (48601993153, `4c84129` and `90beb3b` pushed to main with approval, 2026-12-10, `CI_PUBLISH=false`): **green**, nothing published.
- Lint and unit tests passed (Ruff, 11 services + common including agent-service's support tests and the 30-conversation evaluation, offline contracts, ESLint with only the 10 older warnings, Vitest, build); all 14 images built and passed the layer/config/history scans.
- The live step passed in full against the Compose stack on PostgreSQL: the whole live suite, including `tests/e2e/test_support_agent.py` (multi-intent reply with the caller's claim and payment and real rag-service citations, unsupported question refused, clarification answered on the next turn, escalation created with the phone number masked and resolved by an admin, customer 403 on the queue, second customer isolated, 401/403/400), the P1-P3 agent suites (fraud, KYC, claim with nested fraud and citations), the authorisation and core suites, then the restart phases (a paused claim review restored from the PostgreSQL checkpoint and resumed).
- Per-test counts are not visible without signing in to GitHub; a failing test fails the step and adds annotations, and there were none.

## 18. Multi-agent integration and hardening (P5, 2026-12-10)

| Check | Command | Result |
|---|---|---|
| agent-service (adds policy grounding 11, hardening 29, hard evaluation 1) | `cd services\agent-service; ..\..\.venv\Scripts\python.exe -m pytest -q tests` | 168 passed |
| Hard evaluation report | `cd services\agent-service; ..\..\.venv\Scripts\python.exe -m pytest -q tests\test_hard_eval.py -s` | support 22 conversations / 25 turns: intent accuracy 0.92, pass rate 0.92, 0 safety violations; admin 8 cases: 1.00, 0 safety violations |
| P4 support evaluation (unchanged cases) | `... tests\test_support_eval.py -s` | intent accuracy 1.00, 0 misses, 0 leaks |
| rag-service (citation `plan_id`) | `cd services\rag-service; ..\..\.venv\Scripts\python.exe -m pytest -q tests` | 39 passed |
| Full unit runner | `PYTHON="$(pwd)/.venv/Scripts/python.exe" GITHUB_ACTIONS=true SKIP_FRONTEND=1 bash scripts/ci/unit-tests.sh` | all suites passed (agent 168, contracts 123) |
| Frontend (no frontend code changed) | `cd frontend; npx vitest run; npx eslint src; npm run build` | 110 passed; 0 errors; build ok |
| RAG evaluations (fake provider) | `scripts\ai-eval.ps1 -Answers` | recall@6 1.00, hit@1 0.985, fact coverage@3 0.974, 0 leaks; answers: fact accuracy 0.946, citation accuracy 0.97, refusals 10/10 (same as §9) |
| Live, native stack | `scripts\start.ps1 -NoFrontend`, then `pytest tests` | 174 passed, 6 skipped (restart phases) |
| Restart check, native | `AGENT_RESTART_PHASE=prepare` → `scripts\stop.ps1` + `start.ps1` → `AGENT_RESTART_PHASE=verify` on `tests/e2e/test_agent_restart.py` | 3 + 3 passed (claim review; KYC review decided before the restart; support clarification and escalation) |

- **Hard evaluation, before the fixes:** support intent accuracy 0.76 and pass rate 0.72 (gate failed), admin 0.875 (A03: the quality gate hid the failed fraud screen). The fixes are described in ARCHITECTURE §21.9; the expectation check was also changed to read the next steps the panel shows, not only the reply text (H07). The two remaining misses are known limits: H04 (Hinglish "mera claim kahan hai" gets a clarifying question) and H09 ("and when was it submitted?" has no memory of the previous topic and is sent to the documents, which refuse). Both fail safe.
- **Evaluation limits:** all cases are synthetic and were written by the same team that wrote the rules, against stand-in services; with the fake provider the answer text is deterministic. The numbers measure consistency and safety properties, not real-world accuracy; real customer phrasing (other languages, typos, long stories) will score lower.
- **Live grounding e2e** (`test_my_policy_questions_use_only_the_customers_plan_wording`): two plans' wordings disagree (Rs. 1,234 vs Rs. 9,999); the customer's own plan decides the answer, citations carry that plan; with a second active policy the agent asks which one first and then answers from that plan only. The test deactivates its documents afterwards.
- **Test-hygiene fix:** the P4 live support test left its "Quokka" brochure active on every run; four had accumulated natively and lowered the RAG evaluation (fact coverage@3 0.921, fact accuracy 0.892). Deactivating them restored the recorded numbers; the test now deactivates its brochure.
- **Browser:** customer panel with two active policies: the "Which one is your question about?" options, the pick, and the answer "For your policy CW-HLT-2026-BA3C87 · Solace Essential Health: …" citing that plan's wording; phone width checked. **Not done (needs the user):** the admin Claim Assessment panel and Support escalations queue, because signing in as admin needs the local admin password, which only the user should enter.

**CI run 12** ([48631283717](https://github.com/1Deepanjan1/CoverWise/actions/runs/48631283717), commit `1fc9f23`, 2026-12-10): **green**.
- Lint and unit tests (2 min): Ruff, pytest for 11 services + common (agent-service includes grounding, hardening and both evaluations), offline contract tests, ESLint, Vitest, build.
- Build, scan, live test (9.5 min): all 14 images built and passed the layer, config and history scan; the live Compose suites passed, including the plan-grounding e2e, the four agents and the authorization tests, on PostgreSQL; the restart phase (`postgres` + `knowledge-db` and the customer, claims, document, rag and agent containers restarted) passed the claim review, the KYC review decided before the restart, and the support clarification and escalation checks.
- Publishing skipped (`CI_PUBLISH=false`); nothing was pushed to Docker Hub.
- Annotations: the 10 ESLint `react-refresh` warnings seen in earlier runs; no errors.

## 19. Azure OpenAI preparation (P6, 2026-12-11; mocked Azure only, no paid calls)

| Check | Command | Result |
|---|---|---|
| Mocked Azure, agents (classify, plan, explain; malformed/invalid output, unauthorized and out-of-scope tools, rules-only tools, timeouts, 429 with bounded retry, exhausted budget, model-call cap, prompt contents) | `cd services\agent-service; ..\..\.venv\Scripts\python.exe -m pytest -q tests\test_azure_llm.py` | 20 passed |
| agent-service, full | `... -m pytest -q tests` | 188 passed |
| Shared AI package (adds JSON output validation, embedding size, timeout and model-name settings) | `cd services\common; ... -m pytest -q tests` | 123 passed |
| rag-service (adds embedding spaces, migration, cache key) | `cd services\rag-service; ... -m pytest -q tests` | 47 passed |
| document-service (adds admin-only index status) | `cd services\document-service; ... -m pytest -q tests` | 11 passed |
| Full unit runner | `PYTHON="$(pwd)/.venv/Scripts/python.exe" GITHUB_ACTIONS=true SKIP_FRONTEND=1 bash scripts/ci/unit-tests.sh` | all suites passed |
| Frontend (unchanged) | `npx vitest run; npx eslint src; npm run build` | 110 passed; 0 errors; build ok |
| Agent evaluations, fake provider | `... tests\test_hard_eval.py tests\test_support_eval.py -s` | unchanged: hard support 0.92 / admin 1.00 / 0 safety violations; P4 1.00 |
| RAG evaluations, fake provider | `scripts\ai-eval.ps1 -Answers` | unchanged: recall@6 1.00, hit@1 0.985, fact accuracy 0.946, citation accuracy 0.97, refusals 10/10 |
| Live, native stack | `pytest tests` | 173 passed, 6 skipped, 1 failed: the Compose contract still required agent-service to have no volumes; updated to require exactly the shared AI usage volume (then 34/34 Compose contract tests, 145/145 contract tests) |
| Embedding-space migration on the real local index | restart, then `GET /api/documents/index-status` | 109 chunks / 18 documents labelled `fake:hashed-bow-v1:1536`, ready, not mixed |
| Restart check, native | prepare → restart → verify | 3 + 3 passed |

- **Not verified (needs real Azure, see docs/azure-openai-setup.md §7):** JSON-mode accuracy of gpt-4.1-mini, usefulness of tool proposals, grounded-explanation keep rate, retrieval thresholds with real embeddings (`RAG_MIN_SIMILARITY` 0.30 uncalibrated), the answer evaluation, real token counts, latency and 429 behaviour.
- The hard evaluation's two known misses (H04 Hinglish, H09 follow-up) are exactly what the classify fallback targets; the mocked tests show the wiring works, but whether gpt-4.1-mini labels them correctly is unverified.

- **Live suite after the Compose contract update (native, 2026-12-11):** 174 passed, 6 skipped (restart phases).

**CI run 13** ([48722990770](https://github.com/1Deepanjan1/CoverWise/actions/runs/48722990770), commit `1d923a5`, 2026-12-11): **green**, with `AI_PROVIDER=fake` enforced by the workflow.
- Lint and unit tests (2 min): Ruff, pytest for 11 services + common, including the 20 mocked-Azure agent tests, the JSON output, embedding and settings tests and the embedding-space tests; offline contract tests (including the updated agent-service Compose contract); ESLint, Vitest, build.
- Build, scan, live test (8 min): all 14 images built and passed the layer, config and history scan.
- Storage check: agent-service writes and reads the shared AI usage ledger volume as its service user, alongside document- and rag-service.
- Live Compose suites passed on PostgreSQL: the four agents, authorization, the existing insurance journeys and the rag index migration, which ran on a fresh PostgreSQL index.
- The restart phase passed: claim review, the KYC review decided before the restart, and the support clarification and escalation, across restarts of `postgres`, `knowledge-db` and the service containers.
- Publishing skipped (`CI_PUBLISH=false`); nothing pushed to Docker Hub. Annotations: the usual 10 ESLint `react-refresh` warnings, no errors.
- No real Azure call anywhere: model paths were exercised only with mocked clients.

## 20. Ask CoverWise memory (P7, 2026-12-11; fake provider, native stack, not pushed)

| Check | Command | Result |
|---|---|---|
| Memory unit tests (follow-ups with a fresh status lookup, identifiers-only storage, explicit question wins, ambiguous references clarified, earlier chats, history tool and route, isolation between customers, no earlier text in model context, retention on retrieval and cleanup, Clear chat history incl. checkpoints and rag threads, abort when rag is down, migration of an old table, topic across a restart) | `cd services\agent-service; ..\..\.venv\Scripts\python.exe -m pytest -q tests\test_memory.py` | 23 passed |
| agent-service, full | `... -m pytest -q tests` | 212 passed (the mocked-Azure follow-up test now expects the rules to answer English follow-ups and the model only for one they can't read; the security test names the one memory purge call and the new history tool) |
| rag-service (adds thread purge, ownership, internal-only, retention) | `cd services\rag-service; ... -m pytest -q tests` | 52 passed |
| Full unit runner | `scripts\test.ps1` | all suites passed: 673 backend + 116 frontend |
| Frontend | `npx vitest run; npx eslint .; npm run build` | 116 passed (6 new: restore after reload, New chat, Clear chat history with confirmation, failed clear, expired chat, per-user storage cleared on sign-out); 0 errors (the 11 existing `react-refresh` warnings); build ok |
| Hard evaluation (adds H23-H29: topic switch, ambiguous reference, last time with current status, support history, isolation, explicit question wins, nothing to refer to) | `... tests\test_hard_eval.py -s` | support 0.976 (41/42 turns; was 0.92), admin 1.00, safety violations 0. H09 (follow-up) now passes with the fake provider; the only miss is H04 (Hinglish) |
| P4 support evaluation | `... tests\test_support_eval.py -s` | unchanged: 30 conversations, intent accuracy 1.00, 0 misses, 0 leaks |
| RAG evaluations | `scripts\ai-eval.ps1 -Answers` | unchanged: MRR 0.988, fact coverage@3 0.974, 0 leaks; fact accuracy 0.946, citation accuracy 0.97, refusals 10/10 |
| Migration on the real local database | restart on the new code | `support_conversations` gained `topic`, `topics`, `refs`, `outcome`; 67 conversations, 11 escalations, 182 runs and 1,176 assistant threads kept |
| Live, native stack | `pytest tests` | 175 passed, 8 skipped (restart phases); new `tests/e2e/test_chat_memory.py` (follow-up, explicit question wins, current status after the claim moved on, request history, isolation between two customers, Clear chat history keeps the open request) |
| Restart check, native | restart → prepare → restart → verify | 4 + 4 passed (adds: the topic and the earlier conversation survive the restart) |
| Browser, desktop and 375 px | Ask CoverWise as a test customer | follow-up answered from the topic; chat restored after reload; New chat; "my claim from last time"; "What did I ask last time?"; "payment or KYC?" clarification answered by a button; Clear chat history confirmation, DELETE 200, notice; no console errors |

- **Not verified here:** PostgreSQL. The memory columns, the migration's PostgreSQL branch (`information_schema` + `ALTER TABLE`), `PostgresSaver.delete_thread` and the restart phase across container restarts run in CI's Compose job, which needs a push (approval pending). Real-model behaviour with memory (Azure) is not verified.

**CI run 14** ([48742052795](https://github.com/1Deepanjan1/CoverWise/actions/runs/48742052795), commit `f9ea6c2`, 2026-12-11): **green**, with `AI_PROVIDER=fake` enforced by the workflow.
- Lint and unit tests (2 min): Ruff, pytest for 11 services + common (agent-service with the 23 memory tests and the hard evaluation incl. H23-H29; rag-service with the thread purge tests), offline contract tests, ESLint, Vitest (116, incl. the 6 chat-memory tests), build.
- Build, scan, live test (10 min): all 14 images built and passed the layer, config and history scan; storage ownership and database readiness checks passed.
- Live Compose suites passed on PostgreSQL, including `tests/e2e/test_chat_memory.py`: follow-up re-fetching the current status after the claim moved on, isolation between two customers, request history, and Clear chat history (conversations deleted, `PostgresSaver.delete_thread` ran for each support run without error, the rag thread purge deleted at least one thread, the open request kept). The four agents and the existing insurance journeys passed unchanged.
- The restart phase passed across restarts of `postgres`, `knowledge-db` and the service containers: claim review, the decided KYC review, the support clarification and escalation, and the new memory phase (the conversation topic and the earlier chat still resolve the claim afterwards).
- Publishing skipped (`CI_PUBLISH=false`); nothing pushed to Docker Hub. Annotations: the usual 10 ESLint `react-refresh` warnings, no errors.
- **Not covered by CI run 14** (closed by the PostgreSQL checks below): the PostgreSQL branch of `memory.migrate` on a table that already has rows. CI starts from an empty database, so the columns are created by `create_all` and no `ALTER TABLE` runs; the data-preserving migration was verified on SQLite only (local database and unit test). CI also does not query PostgreSQL afterwards to confirm the checkpoint rows are gone (unit tests confirm it on SQLite).

**PostgreSQL checks for chat memory** (`scripts/ci/memory-pg-checks.sh`, sourced by `live-tests.sh`). They run only against the disposable CI project's `knowledge-db`, which `dc down -v` removes at the end, and never against a local, VM or Azure database. Queries run with `psql` inside that container.
- **Clear chat history, checked in PostgreSQL** (after the live suites). `tests/e2e/test_chat_memory.py` writes its customer, run, conversation and request ids to `MEMORY_CHECK_STATE` (CI only). The script then confirms:
  - removed: the cleared `support_conversations` rows; every `checkpoints`, `checkpoint_writes` and `checkpoint_blobs` row of the cleared runs; and the customer's rag `conversations`, `messages` and `feedback`;
  - kept: the OPEN support request with its summary, and every cleared run's `agent_runs` row, marked `memory_cleared`; its `agent_steps` rows are kept without the question text, which is replaced by `[cleared]`;
  - untouched: the other customer's conversations and checkpoints.
- **Migration of an existing pre-P7 table** (after the restart phase, so the database holds conversations, escalations, agent runs and steps from all the suites):
  1. Stop agent-service.
  2. Take a count + md5 snapshot of the pre-P7 conversation columns and of every escalation, run and step.
  3. Drop the four memory columns (the pre-P7 schema) and confirm the snapshot is unchanged.
  4. Start agent-service. It must add the four columns, log exactly one `memory_migrated`, leave the snapshot identical, and leave the new columns empty on the existing rows.
  5. Restart again. Nothing is migrated (no second log) and the columns and snapshot are unchanged.
  6. Run `test_chat_memory.py` again on the migrated table.
- **Checked locally:**
  - `bash -n` passes on both scripts.
  - The generated SQL was reviewed with stub inputs.
  - The same clear-history assertions hold on the native SQLite databases, using the ids from a live run: 0 conversations, checkpoints and rag threads left; the request kept; 7 of 7 runs kept and marked; 54 steps kept, none containing the question; the other customer's 2 conversations and 28 checkpoints untouched.
  - Docker is not available on this host, so the PostgreSQL run itself happens only in CI.

**CI run 15** ([48745535216](https://github.com/1Deepanjan1/CoverWise/actions/runs/48745535216), commit `97917ff`): **failed** at the new migration check: "migration did not add the four memory columns". The Clear chat history check in PostgreSQL had already passed.
- **Root cause:** a pre-existing weakness in `wait_gateway_ok`. It accepted `"status":"ok"` anywhere in `/health/services`, and every healthy service's own entry contains that text. So it returned while agent-service was still starting, and the column check ran before the migration had run.
- **Fix (`580b756`):** match the overall status (`"status":"ok","gateway"`), as `scripts/vm/staging.sh` already does. This makes every wait in the live job stricter, including the existing restart phase. No assertion was relaxed.

**CI run 16** ([48747607372](https://github.com/1Deepanjan1/CoverWise/actions/runs/48747607372), commit `580b756`, 2026-12-11): **green**, `AI_PROVIDER=fake`.
- Lint and unit tests passed. All 14 images built and passed the scan.
- The live suites passed, and the restart phase passed with the stricter health wait.
- **Clear chat history checked directly in PostgreSQL:** all seven checks passed.
  - removed: the conversation rows, checkpoints/writes/blobs and the customer's rag threads, messages and feedback;
  - kept: the open request and the audit runs and steps (chat text replaced);
  - untouched: the other customer.
- **Pre-P7 migration in PostgreSQL:** passed on a database holding conversations, escalations, runs and steps from every suite.
  - Dropping the four columns, then restarting, re-added them; one `memory_migrated` was logged; the count + md5 snapshot of every existing value was identical; the new columns were empty on the old rows.
  - A second start migrated nothing and changed nothing.
  - `test_chat_memory.py` then passed on the migrated table.
- Publishing skipped (`CI_PUBLISH=false`). No annotations on the live job.
- `scripts/deploy/lib.sh` had the same loose health match in its deploy wait (fixed separately, see below).

**Deploy health gate** (`scripts/deploy/lib.sh`):
- **The fix.** `wait_healthy` now succeeds only when the gateway's overall `/health/services` status is ok. A new `health_ok` checks for `"status":"ok","gateway"`, the same rule as `scripts/vm/staging.sh` and the CI `wait_gateway_ok`. Before, the text `"status":"ok"` anywhere in the body passed, so a deploy, rollback or restore could be reported healthy while a service was down, degraded or still starting.
- **Who uses it.** `deploy.sh` (both modes; its automatic rollback triggers when the check fails), `rollback.sh` (both calls) and `restore.sh` all call this one shared helper, and no other deploy script reads `/health/services`. The other scripts that source `lib.sh` (`ai-profile.sh`, `backup.sh`, `publish-images.sh`, `scan-images.sh`) do not wait on health.
- **Regression tests.** `tests/contract/test_deploy_health.py` has 11 tests, using a fake `curl`, and is added to the CI offline contract list in `scripts/ci/unit-tests.sh`. They cover:
  - a healthy gateway passes;
  - a degraded gateway fails even though some services report ok, both with a service down and with a degraded database;
  - an unavailable gateway (connection refused) fails;
  - `health_ok` rejects empty, HTML error and gateway-only bodies;
  - deploy, rollback and restore use the shared gate.
- **Proof the tests catch the bug.** Against the old loose match, 6 of the 11 fail; with the fix, all pass.
- **Local results.** Offline contract tests: 134 passed (was 123). Full `tests/contract`: 156 passed. Ruff is clean.
