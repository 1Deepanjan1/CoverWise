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
| VM | `deploy.sh` | **Build mode** (default): back up, keep the current images as `:previous`, build, start, health check, smoke test through Nginx. **Hub mode** (`IMAGE_SOURCE=hub`): back up, pull `<repo>:<service>-<commit>`, start, verify, then record the tag in `.env`. Either mode rolls back by itself if the new release is unhealthy. |
| VM | `rollback.sh [<commit>]` | Build mode restarts the `:previous` images. Hub mode restarts the tag recorded as `IMAGE_TAG_PREVIOUS`, or any published commit you name. Data is untouched, because schema changes are additive only. |
| VM | `publish-images.sh` | Builds all images with the Docker Hub names, tags them with the git commit, runs `scan-images.sh`, and pushes to **one private repository**, refusing a public one. `--dry-run` builds and scans without pushing. |
| VM | `scan-images.sh` + `scan_image.py` | Security scan of each image from `docker save`: every layer on its own (files deleted in a later layer are still found), the config (Env, Labels, User) and the build history (ENV/ARG/RUN build arguments). Fails on `.env`, databases, keys, credentials, backups, token-shaped strings, or any secret value from `.env`. Never prints a secret. Empty mount points (`/data/kyc-documents`, `/data/claim-documents`) and `/var/backups` are allowed, but files inside them are not. Files over 20 MB are scanned in chunks. Reviewed dependency findings appear as "known"; list them with `SCAN_VERBOSE=1`. |
| VM | `backup.sh` / `restore.sh` | `pg_dump` of the 8 databases, plus tarballs of the claim and KYC document volumes, with checksums, keeping 7. With the AI profile on, they also cover the 2 knowledge databases (embeddings, conversations, document metadata) and the `knowledgeblobs` and `aiusage` volumes. `restore.sh <dir>` is a dry run until you add `--yes`. |
| VM | `ai-profile.sh on\|off\|status` | Switches the optional AI services (pgvector knowledge base, document-service, rag-service, seed job; fake provider) by editing `COMPOSE_PROFILES`/`COVERWISE_AI` in `.env`, then redeploys. In hub mode it keeps the same commit and switches the frontend image variant. `off` backs up first and keeps the AI volumes. |
| — | `docker-compose.prod.yml` | Overlay: no host ports for services or databases, gateway and frontend on 127.0.0.1 only, `VITE_API_URL=/api`, trusted proxy ranges for rate limiting. |
| — | `docker-compose.hub.yml` | Overlay that gives every custom image its Docker Hub name: `${DOCKERHUB_REPO}:<service>-${IMAGE_TAG}`, frontend `frontend[-ai]-<commit>`, and the seed job reusing the document-service image. |
| — | `nginx-coverwise.conf.template` | `/` → :5173, `/api/` → :8000 (21 MB on `/api/documents`). Adds `client_max_body_size 6m` (needed for 5 MB claim and KYC uploads), a replaced `X-Forwarded-For`, security headers and SSE-friendly proxying. |

## Recommended VM
`Standard_B2ms` (2 vCPU / 8 GB) with a 64 GB Standard SSD, Ubuntu 24.04, in RG `Demo`. That is enough to build all 12 images and run the core stack plus the AI profile.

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
- **Not yet run against a real VM or registry,** because there is no Docker engine on the development host. What has been checked:
  - the shell scripts pass `bash -n`;
  - the Compose configs were validated with `docker compose config`;
  - deploy, rollback and publish were exercised against a mock `docker`;
  - the scanner has unit tests on synthetic image archives.

  Treat the first real run as a rehearsal.
- The earlier staging-rehearsal tooling (`scripts/vm/staging.sh`, `docs/deployment-claim-documents.md`) is kept, for upgrading a running VM without downtime.
