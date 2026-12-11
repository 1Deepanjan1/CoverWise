# Deploying CoverWise to an Azure VM (build on the VM, or via Docker Hub)

These scripts rebuild the single-VM deployment from nothing in about 20 minutes. The setup matches the old live VM: Docker Compose project `coverwise`, Nginx in front, ports bound to localhost, and the frontend built with `/api`.

Nothing here runs by itself. Each of these needs your approval first:
- `azure-create-vm.ps1 -Execute`, which creates billed Azure resources;
- `publish-images.sh` without `--dry-run`, which pushes images to Docker Hub.

| Where | Script | What it does |
|---|---|---|
| Laptop | `azure-create-vm.ps1` | Prints the `az` commands for one Ubuntu VM in the `Demo` resource group: SSH from your IP only, ports 80/443, daily auto-shutdown, tag `app=coverwise`. Runs them only with `-Execute`. `-Delete -Execute` removes them. |
| Laptop | `push-to-vm.ps1` | Ships `git archive <ref>` over SSH: committed files only, never `.env`, `data\` or uncommitted edits. Switches `/opt/coverwise/app` to the new release and deploys. `-Bootstrap` runs the first-time setup (`-WithAI` adds the AI profile). `-ShipOnly` unpacks without deploying. `-DryRun` shows the steps. |
| VM | `bootstrap-vm.sh` | Installs Docker Engine and the Compose plugin, Nginx, UFW and (optionally) Certbot. Writes the Nginx site, generates `.env`, runs the first deploy and adds a daily backup cron job. Safe to re-run. |
| VM | `generate-env.sh` | Creates `.env` (mode 600) with random secrets and per-install admin/demo passwords. Never overwrites an existing file. |
| VM | `deploy.sh` | **Build mode** (default): back up, keep the current images as `:previous`, build, start, health check, smoke test through Nginx. **Hub mode** (`IMAGE_SOURCE=hub`): back up, pull `<repo>:<service>-<commit>`, start, verify, then record the tag in `.env`. Either mode rolls back by itself if the new release is unhealthy (healthy = the gateway's overall `/health/services` status is ok, not just some services; the same check gates `rollback.sh` and `restore.sh`). |
| VM | `rollback.sh [<commit>]` | Build mode restarts the `:previous` images. Hub mode restarts the tag recorded as `IMAGE_TAG_PREVIOUS`, or any published commit you name. Data is untouched, because schema changes are additive only. |
| VM | `publish-images.sh` | Builds all images with the Docker Hub names, tags them with the git commit, runs `scan-images.sh`, and pushes to **one private repository**, refusing a public one. `--dry-run` builds and scans without pushing. |
| VM | `scan-images.sh` + `scan_image.py` | Security scan of each image from `docker save`: every layer on its own (files deleted in a later layer are still found), the config (Env, Labels, User) and the build history (ENV/ARG/RUN build arguments). Fails on `.env`, databases, keys, credentials, backups, token-shaped strings, or any secret value from `.env`. Never prints a secret. Empty mount points (`/data/kyc-documents`, `/data/claim-documents`) and `/var/backups` are allowed, but files inside them are not. Files over 20 MB are scanned in chunks. Reviewed dependency findings appear as "known"; list them with `SCAN_VERBOSE=1`. |
| VM | `backup.sh` / `restore.sh` | `pg_dump` of the 8 databases, plus tarballs of the claim and KYC document volumes, with checksums, keeping 7. With the AI profile on, they also cover the 3 knowledge databases (embeddings, conversations, document metadata, agent runs; older backups without the agent database still restore) and the `knowledgeblobs` and `aiusage` volumes. `restore.sh <dir>` is a dry run until you add `--yes`. |
| VM | `ai-profile.sh on\|off\|status` | Switches the optional AI services (pgvector knowledge base, document-service, rag-service, agent-service, init and seed jobs; fake provider) by editing `COMPOSE_PROFILES`/`COVERWISE_AI` in `.env`, then redeploys. In hub mode it keeps the same commit and switches the frontend image variant. `off` backs up first and keeps the AI volumes. |
| — | `docker-compose.prod.yml` | Overlay: no host ports for services or databases, gateway and frontend on 127.0.0.1 only, `VITE_API_URL=/api`, trusted proxy ranges for rate limiting. |
| — | `docker-compose.hub.yml` | Overlay that gives every custom image its Docker Hub name: `${DOCKERHUB_REPO}:<service>-${IMAGE_TAG}`, frontend `frontend[-ai]-<commit>`, and the seed job reusing the document-service image. |
| — | `nginx-coverwise.conf.template` | `/` → :5173, `/api/` → :8000 (21 MB on `/api/documents`). Adds `client_max_body_size 6m` (needed for 5 MB claim and KYC uploads), a replaced `X-Forwarded-For`, security headers and SSE-friendly proxying. |

## Recommended VM
`Standard_B2ms` (2 vCPU / 8 GB) with a 64 GB Standard SSD, Ubuntu 24.04, in RG `Demo`. That is enough to build all 14 images and run the core stack plus the AI profile.

```powershell
.\scripts\deploy\azure-create-vm.ps1 -Size Standard_B2ms -OsDiskGb 64
```

This prints the commands. Check the Linux price for South India in the Azure pricing calculator, then re-run with `-Execute`.

## Docker Hub flow (build once, push, pull, deploy)
Images live in **one private repository**, with the service name in the tag, e.g. `<user>/coverwise:auth-service-39ff5f9`. That is 13 images per commit: 11 backend images plus `frontend-<commit>` and `frontend-ai-<commit>`. The official `postgres` and `pgvector` images are pulled as they are. Tags are git commits; there is no moving `latest` tag, so a deploy or rollback always names an exact commit.

**0. You, in Docker Hub:**
1. Create the repository `coverwise` as **Private**.
2. Create two personal access tokens: `coverwise-push` (Read & Write) and `coverwise-pull` (Read-only), each with a short expiry.

Tokens are typed only at the `docker login` prompt on the VM. Never put them in `.env`, scripts, shell history or Git.

**1. Ship the code and prove the stack** (builds on the VM, no Docker Hub needed):
```powershell
.\scripts\deploy\push-to-vm.ps1 -VmHost <ip> -KeyPath $HOME\.ssh\coverwise -Bootstrap -WithAI -Domain <ip>
```
Then check on the VM: `docker version`, `docker compose version`, `docker run --rm hello-world`.

**2. Build, scan, push** (on the VM: `ssh -i $HOME\.ssh\coverwise azureuser@<ip>`, `cd /opt/coverwise/app`):
```bash
echo 'DOCKERHUB_REPO=<user>/coverwise' >> .env            # a name, not a secret
bash scripts/deploy/publish-images.sh --dry-run           # build + tag + scan; nothing pushed
docker login -u <user>                                    # paste the Read & Write token at the prompt
bash scripts/deploy/publish-images.sh --confirm-private   # refuses a public repo; scan must pass
docker logout
```

**3. Run one image as a container** (trainer task: image to container without Compose):
```bash
docker login -u <user>                                    # Read-only token
docker run -d --name catalog-demo -p 127.0.0.1:18003:8003 \
  -e CATALOG_DATABASE_URL=sqlite:////tmp/catalog.db <user>/coverwise:catalog-service-<commit>
curl -s http://127.0.0.1:18003/health && docker rm -f catalog-demo
```

**4. Deploy the whole application from Docker Hub.** Remove the locally built images first if you want to prove they come from the registry:
```bash
IMAGE_SOURCE=hub IMAGE_TAG=<commit> bash scripts/deploy/deploy.sh
```
After this, `.env` remembers `IMAGE_SOURCE=hub`, `DOCKERHUB_REPO`, `IMAGE_TAG` and `IMAGE_TAG_PREVIOUS`. Later `deploy.sh`, `rollback.sh`, `backup.sh` and `ai-profile.sh` runs stay in hub mode. Stay logged in with the Read-only token while you deploy or roll back, or run `docker logout` and log in again when needed. `docker login` stores the token base64-encoded in `~/.docker/config.json`.

**5. Later releases:**
```powershell
.\scripts\deploy\push-to-vm.ps1 -VmHost <ip> -KeyPath $HOME\.ssh\coverwise -ShipOnly
```
Then on the VM:
1. `publish-images.sh --confirm-private` (logged in with Read & Write);
2. `IMAGE_TAG=<new commit> bash scripts/deploy/deploy.sh` (logged in with Read-only).

## CI/CD with GitHub Actions (build, scan, test, publish; never deploys)
`.github/workflows/ci-cd.yml` runs on every push to `main` (documentation-only changes are skipped) and manually from the Actions tab. It reuses the scripts above; nothing in it touches the VM or Azure.

| Job | What it runs |
|---|---|
| Lint and unit tests | `scripts/ci/unit-tests.sh`: Ruff, pytest for `services/common`, the 10 services and the gateway, the offline contract tests, ESLint, Vitest, `vite build` |
| Build, scan, live test, publish | Throwaway `.env` (`generate-env.sh --with-ai`, fake AI provider, values masked in the public log) → Docker Hub login and read-only **preflight** (main only) → `publish-images.sh --dry-run` (13 images, layer/config/history scan) → `scripts/ci/live-tests.sh` → **publish** only if `CI_PUBLISH=true` → logout, `.env` removed |

**Publishing happens only when** every step before it passed, the run is on `main` and the repository variable `CI_PUBLISH` is exactly `true`. `publish-images.sh --no-build --confirm-private` then re-scans and checks again:
- the repository must not be public (an unauthenticated HTTP 200 stops it);
- **no tag may already exist.** Each of the 13 tags is looked up with the login, and only an explicit "no such manifest" counts as absent. An existing tag, or any inconclusive answer (no login, no access, missing repository, network error, timeout), stops the publish with nothing pushed. A push can therefore neither overwrite an image nor create a repository with default (possibly public) visibility.

**Live Docker Compose tests** (`scripts/ci/live-tests.sh`; project `coverwise-ci`; local images only, `--pull never`):
1. The four document volumes are pre-created owned by root, with a stray root-owned file. `storage-init` / `ai-storage-init` must repair them, and each service writes, reads and deletes a file in its volume as uid 10001 (owner `10001:10001`, mode `0700`).
2. No container restarted and no service logged a database wait: the PostgreSQL healthchecks held the services back until first-start initialisation had finished.
3. The live pytest suites pass: contract, authorisation, and the end-to-end journey with KYC, claim documents and the assistant.
4. Both databases and the document services restart cleanly, and the files are still there.

**Reading failures without signing in:** step logs on GitHub need a sign-in, so failures are also shown as error annotations on the run's summary page: failing tests, script errors and unhealthy containers. `scripts/ci/annotate.py` strips `.env` secret values and token-shaped strings from every annotation first. The CI gateway allows the CI frontend origin `http://localhost:5173` (`scripts/ci/docker-compose.ci.yml`). The VM keeps `CORS_ORIGINS=<scheme>://<domain>` from `generate-env.sh`.

**One-time setup (you, in GitHub → Settings → Secrets and variables → Actions):**
- Secrets: `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` (a Docker Hub access token, Read & Write, used only by the login step).
- Variables: `DOCKERHUB_REPO=1deepanjan1/coverwise` (optional; that is the default) and `CI_PUBLISH=false` for the first verification run. Set `CI_PUBLISH=true` once that run is green.

Deploy a CI-built image on the VM yourself, as before: `IMAGE_SOURCE=hub IMAGE_TAG=<commit> bash scripts/deploy/deploy.sh`. The tag is the first 7 characters of the commit.

## Rollback
| Mode | Command | Goes back to |
|---|---|---|
| Build | `bash scripts/deploy/rollback.sh` | Images tagged `:previous` by the last `deploy.sh`. AI images without a `:previous` are kept |
| Hub | `bash scripts/deploy/rollback.sh` | `IMAGE_TAG_PREVIOUS` from `.env`. Running it again rolls forward, because the tags swap |
| Hub | `bash scripts/deploy/rollback.sh <commit>` | Any commit published to the repository |
| Automatic | — | `deploy.sh` rolls back by itself when the new release fails its health check. In hub mode, `.env` keeps the old tag |
| Data | `bash scripts/deploy/restore.sh /opt/coverwise/backups/<stamp> --yes` | Databases and volumes from a backup (dry run without `--yes`) |

A failed `docker pull` changes nothing: `deploy.sh` stops before touching the running containers.

## Build-only recovery (no Docker Hub)
```powershell
.\scripts\deploy\push-to-vm.ps1 -VmHost <ip> -KeyPath $HOME\.ssh\coverwise -Bootstrap -Domain <ip-or-dns> -Email <you>
.\scripts\deploy\push-to-vm.ps1 -VmHost <ip> -KeyPath $HOME\.ssh\coverwise     # later updates
```
Without a DNS name, use the IP as `-Domain` and omit `-Email`; the site is then HTTP only. Read the generated admin password on the VM with `grep ADMIN_PASSWORD /opt/coverwise/app/.env`.

**End of training:**
1. Copy off any backups you need; they contain (fictional) personal data.
2. `docker logout`, and revoke the Docker Hub tokens.
3. `.\scripts\deploy\azure-create-vm.ps1 -Delete -Execute`. Deallocating alone still bills the disk and public IP.

## Notes
- AI uses the offline `fake` provider unless Azure OpenAI is deliberately configured later (paid, separate approval).
- Rate limits are in memory per gateway process and reset on restart. Nginx adds a coarse per-IP limit of 20 requests/s.
- **Storage and database readiness** (fixed after the first Azure deployment):
  - Every image runs as uid **and** gid 10001. The images create their data directories (`/data/kyc-documents`, `/data/claim-documents`, `/data/blobs`, `/data/ai-usage`) owned `10001:10001` with mode `0700`, and a new named volume copies that.
  - `storage-init` (core) and `ai-storage-init` (profile `ai`) are one-shot jobs on the official `postgres:16-alpine` image. They repair volumes created earlier or restored from a backup, with no network, a read-only root and only the `CHOWN`, `FOWNER` and `DAC_READ_SEARCH` capabilities. The services that write files start only after these jobs exit 0.
  - The PostgreSQL healthchecks now pass only when the final server accepts TCP connections and the init script's last step is visible (`coverwise_notification` exists; the `vector` extension exists). The services also wait up to `DB_STARTUP_TIMEOUT` (90 s) for their database instead of crashing.
- **Not yet run against a real VM or registry,** because there is no Docker engine on the development host. What has been checked:
  - the shell scripts pass `bash -n`;
  - the Compose configs were validated with `docker compose config`;
  - deploy, rollback and publish were exercised against a mock `docker`;
  - the scanner has unit tests on synthetic image archives.

  Treat the first real run as a rehearsal.
- The earlier staging-rehearsal tooling (`scripts/vm/staging.sh`, `docs/deployment-claim-documents.md`) is kept, for upgrading a running VM without downtime.
