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
| `scripts\test.ps1 [-SkipFrontend]` | All unit suites (9 pytest suites + Vitest) |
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

## 6. Latest validation results (2026-12-01)

| Check | Result |
|---|---|
| Ruff | 0 errors |
| ESLint | 0 errors (11 `react-refresh/only-export-components` warnings) |
| Backend unit tests | 64 passed (auth 9, customer 6, catalog 5, quote 8, policy 9, payment 10, claims 6, notification 4, gateway 7) |
| Frontend unit tests (Vitest) | 25 passed |
| Live contract + integration + e2e | 29 passed |
| Health | 8 services + gateway `ok`, all databases `up` |
| Manual browser journey | Login → browse → compare → quote → buy → pay → claim → admin approve → notifications ✔ |
