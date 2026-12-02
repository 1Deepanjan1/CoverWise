# CoverWise — Insurance Marketplace (microservices MVP)

CoverWise is a **fictional** insurance marketplace, inspired by aggregator sites, where customers browse, compare, quote, buy and claim against health, life, motor and travel plans from multiple (fictional) providers. Administrators manage the catalog and review claims. All companies, plans, people and payments are made up; payments are simulated.

- 8 FastAPI microservices + an API Gateway, React/Vite frontend
- JWT auth (Argon2id password hashing), role-based access, ownership checks
- Database-per-service (SQLite natively, PostgreSQL in containers)
- Docs: [ARCHITECTURE.md](ARCHITECTURE.md) · [AGENT.md](AGENT.md) · [HARNESS.md](HARNESS.md) · [TASKS.md](TASKS.md)

## Technology stack
| Layer | Tech |
|---|---|
| Frontend | React 18, Vite 6, React Router, plain CSS, Vitest, ESLint |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Pydantic v2, PyJWT, pwdlib (Argon2id), httpx, Pytest, Ruff |
| Data | SQLite (native, one file per service) · PostgreSQL 16 (Docker Compose) |
| Ops | PowerShell scripts, Dockerfiles, Docker Compose |

## ⚠️ Docker limitation on this machine
Docker Desktop is installed but cannot start here: **"Virtualization support not detected"** (Windows Server 2022 without nested virtualization). No PostgreSQL administrator credentials are available either, and the preinstalled PostgreSQL 16 on port 5432 is intentionally **left untouched**.

Therefore the app runs **natively**: each service is a Uvicorn process with its **own SQLite database** (`data/<service>.db`), and the frontend runs on the Vite dev server. All Dockerfiles and `docker-compose.yml` (PostgreSQL, one database + restricted user per service) are kept and ready for a host with virtualization.

## Prerequisites
- Windows PowerShell 5.1+
- Python **3.12** (via `py -3.12`)
- Node.js 20+ and npm
- Git (optional)
- Docker Desktop + Compose — only for containerized mode

## Local setup (native)
```powershell
.\scripts\setup.ps1
```
Creates `.venv`, installs Python deps, creates `.env` from `.env.example` with freshly generated secrets, and runs `npm install` in `frontend/`.

## Start / stop / monitor
```powershell
.\scripts\start.ps1
```
```powershell
.\scripts\status.ps1 -Watch
```
```powershell
.\scripts\stop.ps1
```
Logs: `logs\<service>.log` (JSON) and `logs\<service>.err.log`. To reset all data: stop, then delete the `data` folder (it is recreated and re-seeded on start).

## Service URLs
| Component | URL | Swagger / OpenAPI |
|---|---|---|
| Frontend | http://localhost:5173 | — |
| API Gateway | http://localhost:8000 (`/api/...`) | http://localhost:8000/docs · `/health/services` |
| auth-service | http://localhost:8001 | http://localhost:8001/docs |
| customer-service | http://localhost:8002 | http://localhost:8002/docs |
| catalog-service | http://localhost:8003 | http://localhost:8003/docs |
| quote-service | http://localhost:8004 | http://localhost:8004/docs |
| policy-service | http://localhost:8005 | http://localhost:8005/docs |
| payment-service | http://localhost:8006 | http://localhost:8006/docs |
| claims-service | http://localhost:8007 | http://localhost:8007/docs |
| notification-service | http://localhost:8008 | http://localhost:8008/docs |
| PostgreSQL (compose only) | localhost:5433 | — |

## Local demo credentials (fictional, local only)
Set in `.env` by `setup.ps1`; change them there (delete `data\auth.db` to re-seed).

| Role | Email | Password |
|---|---|---|
| Admin | `admin@coverwise.test` | `<random-per-install>` |
| Customer | `demo@coverwise.test` | `<random-per-install>` |

**Simulated payment test cards** (any future expiry, any 3-digit CVV):
`4111 1111 1111 1111` (Visa, approved) · `5555 5555 5555 4444` (Mastercard, approved) · `4000 0000 0000 0002` (declined)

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
`test.ps1` = unit tests (9 pytest suites + Vitest, no running stack needed). `e2e.ps1` = live contract, authorization and end-to-end journey tests against the running stack. Details in [HARNESS.md](HARNESS.md).

## Containerized mode (hosts with virtualization)
```powershell
docker compose --env-file .env up --build -d
```
```powershell
docker compose down
```

## Troubleshooting
| Problem | Fix |
|---|---|
| `start.ps1` says a service is not healthy | Read `logs\<service>.err.log`; usually a missing `.env` (run `setup.ps1`) or a port already in use (`Get-NetTCPConnection -LocalPort 8001`) |
| Port 5173 busy | Another Vite/preview server is running: `.\scripts\stop.ps1` stops leftover node processes on CoverWise ports |
| Frontend shows "cannot reach servers" | Gateway down — `.\scripts\status.ps1`, then `.\scripts\start.ps1` |
| Demo login fails | Passwords in `.env` changed after seeding — stop, delete `data\auth.db`, start again |
| Slow requests on Windows | Use `127.0.0.1` rather than `localhost` for service URLs (IPv6 fallback delay) — defaults already do |
| Scripts blocked by execution policy | `Set-ExecutionPolicy -Scope Process Bypass` in that PowerShell window |
| `docker` fails with virtualization error | Expected on this host — use native mode |
| Assistant always says "couldn't find this" | Knowledge base is empty: run `.\scripts\seed-knowledge.ps1` (stack running) |

## AI Policy Assistant (Phase 1, branch `feature/enterprise-ai`)
Customers can ask questions about plan coverage, waiting periods, exclusions and claims from the **Ask CoverWise** button. Answers come only from uploaded policy documents and show page citations, or the assistant says the documents don't cover it. Admins manage documents in **Admin › Knowledge base**.

| Component | Port | Swagger |
|---|---|---|
| document-service | 8009 | http://localhost:8009/docs |
| rag-service | 8010 | http://localhost:8010/docs |

```powershell
.\scripts\start.ps1
```
```powershell
.\scripts\seed-knowledge.ps1
```
```powershell
.\scripts\ai-eval.ps1
```
By default `AI_PROVIDER=fake`: deterministic offline models, so no Azure account or key is needed. To use Azure OpenAI, set `AI_PROVIDER=azure` and the `AZURE_OPENAI_*` variables in `.env` (see `.env.example`), restart, then run `.\scripts\seed-knowledge.ps1 -Reindex` to rebuild the embeddings. Details: ARCHITECTURE.md §15 and HARNESS.md §7.
