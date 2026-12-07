# CoverWise: Docker Hub + Azure VM deployment plan (trainer exercise)

Status (2026-12-07):
- Plan **approved**: one private Docker Hub repository and an 8 GB VM.
- **Local preparation done:** overlay, publish, scan, hub deploy and rollback, docs. Committed locally.
- Still waiting:
  - you create the Docker Hub repository and tokens, and the VM;
  - pushing images needs your go.
- AI feature development (Steps 2–5) is paused. Nothing has been created, pushed or paid for.
- Operator guide: [scripts/deploy/README.md](../scripts/deploy/README.md), section "Docker Hub flow".
- Implementation differences from this plan:
  - no moving `latest` tag: rollbacks name an exact commit;
  - `push-to-vm.ps1 -ShipOnly` added for later releases;
  - the public-repository check uses Docker Hub's unauthenticated API, so a private repository needs `--confirm-private`.

## Goal (trainer's four tasks)
1. Build a Docker image for each microservice from its Dockerfile.
2. Push the images to Docker Hub.
3. Run the images as containers.
4. Deploy the whole application with Docker Compose. This includes the optional RAG services with the fake provider.

Docker Desktop doesn't run on our Windows Server host, so everything Docker-related happens on a new Azure Ubuntu VM.

## What we already have (reused as-is)
| Piece | Where | State |
|---|---|---|
| 12 Dockerfiles | `services/*/Dockerfile`, `api-gateway/`, `frontend/` | `python:3.12-slim` / `node:20-alpine`, non-root uid 10001, healthchecks, copy only `services/common` + the service's own `app/`; no `ARG`/`ENV` holds a secret |
| Compose stack | `docker-compose.yml` (+ profile `ai`), `scripts/deploy/docker-compose.prod.yml` | `docker compose config` validated in all 4 combinations (commit `39ff5f9`) |
| VM creation | `scripts/deploy/azure-create-vm.ps1` | Prints the `az` commands only, unless you pass `-Execute`. Creates Ubuntu 24.04 in RG `Demo`; NSG allows SSH from your IP only, plus 80/443 |
| Code shipping | `scripts/deploy/push-to-vm.ps1` | `git archive` of a commit over SSH: **no GitHub push needed**, and `.env`/`data/` are never shipped |
| VM setup | `scripts/deploy/bootstrap-vm.sh` | Installs Docker Engine and the Compose plugin from Docker's apt repo, plus Nginx, UFW, log rotation, optional TLS and a daily backup cron |
| Secrets | `scripts/deploy/generate-env.sh [--with-ai]` | Random secrets generated **on the VM** into `.env` (mode 600), injected at runtime via `env_file`, never baked into images |
| Operations | `deploy.sh`, `rollback.sh`, `backup.sh`, `restore.sh`, `ai-profile.sh` | Health wait, smoke test, automatic rollback |

## Gaps to close first (small, local changes; commit before shipping)
1. **Image names.** Compose services have `build:` but no `image:`, so `docker compose push` and `pull` have nothing to address. Add an overlay, `scripts/deploy/docker-compose.hub.yml`, that gives every custom service:
   - `image: ${DOCKERHUB_REPO}:<service>-${IMAGE_TAG}` (layout A below), or `${DOCKERHUB_USER}/coverwise-<service>:${IMAGE_TAG}` (layout B);
   - `pull_policy: missing`.

   The base file stays unchanged, so the native and local Compose flows keep working.
2. **Frontend variants.** `VITE_ENABLE_AI_FEATURES` and `VITE_API_URL` are baked in when the frontend is built. Publish two tags, `frontend-<tag>` (core) and `frontend-ai-<tag>`. Both use `VITE_API_URL=/api`, so they work on any host behind Nginx. The overlay picks the tag from `COVERWISE_AI`.
3. **Seed job image.** `knowledge-seed` reuses the published `document-service` image. It gets no separate build or push.
4. **`publish-images.sh`** (new, runs on the VM):
   1. `docker compose build` with the overlay;
   2. tag with the git commit SHA (from `.release`) and `latest`;
   3. run the secret scan (item 6);
   4. `docker compose push`.
5. **Pull-based deploy.** `deploy.sh` gets `IMAGE_SOURCE=hub`: `pull` replaces `build`, and rollback simply sets `IMAGE_TAG` to the previous SHA. The build-on-VM mode stays the default.
6. **Image hygiene before any push:**
   - Harden `.dockerignore`: add `.env.*` (keeping `.env.example`), `backups/`, `.claude/`, `**/*.db`, `*.pem`, `*.key`, `*.dump`, `*.tgz`. Add `.env.*` to `frontend/.dockerignore` too.
   - New `scripts/deploy/scan-images.sh` checks each image for:
     - any `.env*`, `*.db`, key or backup file in the filesystem;
     - secret-like values in `docker image inspect` env and `docker history --no-trunc`;
     - the configured `.env` values appearing anywhere in the image.

     Any hit blocks the push.
   - Pin `pgvector/pgvector:pg16` to a digest once it's validated.
7. **Tests:** extend `tests/contract/test_compose.py` with checks that every custom service in the hub overlay has an image name, no secret is in `build.args`, and the seed job reuses the document-service image. Validate with `docker compose config` locally, then run lint, unit, live and eval suites as usual.

## Decisions needed from you
| # | Decision | Options | Recommendation |
|---|---|---|---|
| D1 | **Docker Hub repository layout.** A free Personal account allows **1 private repository** and unlimited public ones. | **A:** one private repo `<user>/coverwise`, with the service in the tag (`coverwise:auth-service-39ff5f9`). Source code stays private. Storage cap of the free private repo is unverified; images total roughly 1–1.5 GB compressed. **B:** 12 public repos `<user>/coverwise-<service>`. Conventional, but anyone can pull the images and read the application code (no secrets inside, data is fictional) | **A**, because the GitHub repo is private. Switch to B only if the trainer requires one repository per service |
| D2 | **VM size** | `Standard_B2s` (2 vCPU / 4 GB): core only, and builds will be slow. `Standard_B2ms` (2 vCPU / 8 GB): building all images plus the `ai` profile (pgvector, rag, document) | **B2ms**, with a 64 GB Standard SSD (the script default of 30 GB is tight for 12 images, build cache and pgvector) |
| D3 | **Docker Hub account** | Your own Personal account, or one the trainer provides | Whichever the trainer expects. You create the access token yourself (see step 3) |

### Cost estimate (unverified, check before `-Execute`)
| Item | Estimate |
|---|---|
| B2ms, Linux, pay-as-you-go | Third-party listings show ~$0.09–0.18/h in Indian regions; South India ≈ $0.12/h (≈ $86/month if never stopped). B2s is about half |
| 64 GB Standard SSD + Standard public IP | ≈ $5 + ≈ $3.6 per month; both bill even while the VM is deallocated |
| Docker Hub Personal | Free (1 private repo, authenticated pull limits are more than enough for 13 pulls) |
| AI | $0: `AI_PROVIDER=fake`; no Azure OpenAI resource |

A one-day exercise (~8 h running, then `-Delete -Execute`) ≈ **$1–2**. Confirm the B2ms Linux South India price in the Azure pricing calculator first.

## Execution plan (after approval)

### 1. Local preparation (no cost)
1. Implement the gaps above, then run the full harness (lint, unit, live, evaluations, `docker compose config` with the hub overlay).
2. Scan the staged files for sensitive data, then commit locally. **No GitHub push**: `push-to-vm.ps1` ships the commit directly.

### 2. Azure VM (**billed: needs your explicit go**)
1. Create the SSH key (if not present): `ssh-keygen -t ed25519 -f $HOME\.ssh\coverwise`.
2. Review the printed commands: `.\scripts\deploy\azure-create-vm.ps1 -Size Standard_B2ms -OsDiskGb 64`.
3. After your approval: the same command with `-Execute` (needs `az login`). This creates Ubuntu 24.04 in RG `Demo`, South India. The NSG allows 22 from your IP only, plus 80/443. No other ports are opened: the gateway and frontend bind to 127.0.0.1 behind Nginx.

### 3. Docker install, code shipping and Docker Hub authentication
1. Ship the release and bootstrap it. This installs Docker Engine, the Compose plugin, Nginx and UFW, then generates `.env` with the AI profile:
   ```
   .\scripts\deploy\push-to-vm.ps1 -VmHost <ip> -KeyPath $HOME\.ssh\coverwise -Bootstrap -WithAI -Domain <ip>
   ```
   The first deploy builds locally on the VM (the existing mode), which proves the stack before anything is published.
2. Verify on the VM: `docker version`, `docker compose version`, `docker run --rm hello-world`.
3. **Docker Hub token (you do this; I never handle the token):**
   1. In Docker Hub, go to Account settings → Personal access tokens and create a **Read & Write** token named `coverwise-vm`, expiring in 30 days.
   2. On the VM, run `docker login -u <dockerhub-user>` and paste the token at the prompt. Never put it in a command line, `.env`, a script or Git.
   3. Note: `docker login` stores the token base64-encoded in `~/.docker/config.json`. Run `docker logout` after pushing. For pulls on the VM (private repo, layout A), log in again with a separate **Read-only** token.
4. With layout A, create the private repository `coverwise` in the Docker Hub UI first, so it isn't created public by default.

### 4. Build, tag, scan and push (**needs your go for the push**)
```
cd /opt/coverwise/app
DOCKERHUB_REPO=<user>/coverwise bash scripts/deploy/publish-images.sh --dry-run   # build + tag + scan, no push
DOCKERHUB_REPO=<user>/coverwise bash scripts/deploy/publish-images.sh             # push (after approval)
docker logout
```
- **Builds:** 10 Python images, 2 frontend variants (core and `-ai`).
- **Tags:** the git SHA (immutable) and `latest`.
- **Scan:** `scan-images.sh` must pass before anything is pushed.
- **Not pushed:** `postgres:16-alpine` and `pgvector/pgvector:pg16` are official images and are pulled from Docker Hub as they are.

### 5. Run the images as containers (trainer task 3)
Clean the local images to prove they come from Docker Hub: `docker image rm` the CoverWise images, then:
- **Single container:** run one image on its own with `docker run`. For example, `catalog-service` with its default per-container SQLite database:
  ```
  docker run -d --name catalog-demo -p 127.0.0.1:18003:8003 \
    -e CATALOG_DATABASE_URL=sqlite:////tmp/catalog.db <user>/coverwise:catalog-service-<sha>   # writable path for uid 10001
  curl http://127.0.0.1:18003/health
  docker rm -f catalog-demo
  ```
  This shows image to container without Compose, with a localhost-only port and no secrets passed.

### 6. Deploy the whole application with Docker Compose (trainer task 4)
```
IMAGE_SOURCE=hub IMAGE_TAG=<sha> DOCKERHUB_REPO=<user>/coverwise bash scripts/deploy/deploy.sh
```
1. Pulls all images from Docker Hub instead of building them.
2. Starts the core stack plus the `ai` profile: knowledge-db, document, rag and the knowledge-seed job.
3. Waits for `/health/services`: all 10 services ok, each database up.
4. Runs the smoke test through Nginx: the home page, the catalog, `/api/policies` returning 401, and `/api/assistant/chat` and `/api/documents` returning 401.
5. Waits for knowledge-seed to exit with code 0.

The data volumes persist across redeploys. `backup.sh` covers both databases and all file volumes.

### 7. Testing
| Test | How | Expected |
|---|---|---|
| Container health | `docker compose ps`; `curl 127.0.0.1:8000/health/services` | 15 services up (knowledge-seed exited 0), all `ok` |
| Live suite against the VM | From the VM, run `.venv` + `pytest tests` against `GATEWAY_URL=http://127.0.0.1:8000`, or from Windows through an SSH tunnel (`ssh -L 8000:127.0.0.1:8000`) | 49 passed, including the Policy Assistant, claim documents, KYC and security tests |
| RAG with the fake provider | `ai-eval.ps1 -Answers` through the tunnel | Same figures as natively: hit@1 0.985, citation accuracy 0.97, refusals 10/10, 0 leaks. Cost $0 |
| Browser walkthrough | `http://<ip>/`: register, then quote, buy, pay, claim; admin review; ask the assistant | Works; KYC shows "simulated" |
| Profile off | `ai-profile.sh off`, then redeploy | Core works; AI routes return 404 and the AI UI is hidden; AI volumes kept |
| Rollback and restore | `rollback.sh`; `backup.sh`, then `restore.sh <dir>` (dry run, then `--yes`) | Healthy afterwards |
| Image leak check | `scan-images.sh` on the pulled images, plus `docker history` | No secrets, no `.env`, no data files |
| Exposure | From Windows: `Test-NetConnection <ip> -Port 8000/5432/5433/8009` | Closed; only 22 (your IP), 80 and 443 open |

### 8. Wrap-up
- Record the results in TASKS.md and HARNESS.md.
- `docker logout`, and revoke the Docker Hub tokens when they're no longer needed.
- At the end of the training: copy off any backups you need, then run `.\scripts\deploy\azure-create-vm.ps1 -Delete -Execute`. Deallocating alone still bills the disk and IP.

## Security guardrails kept
- No secrets in images: no `ARG`/`ENV` secrets, `.dockerignore` hardened, scan gate before every push, `.env` created on the VM at runtime.
- Docker Hub token typed by you only, scoped (Read & Write for the push, Read-only for pulls), short expiry, `docker logout` after use.
- Only Nginx is public. The services, PostgreSQL and pgvector have no host ports. SSH is allowed from your IP only.
- AI stays on the fake provider. AI never approves or rejects claims or KYC. KYC is labelled simulated.
- No GitHub push, Azure resource, image push or paid call without your explicit approval at each gate.
