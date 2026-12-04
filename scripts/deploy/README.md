# Redeploying CoverWise after a training-environment reset

These scripts rebuild the single-VM deployment from nothing in about 20 minutes. The setup matches the old live VM: Docker Compose project `coverwise`, Nginx in front, ports bound to localhost and the frontend built with `/api`. Nothing here runs by itself. Only `azure-create-vm.ps1 -Execute` creates billed Azure resources, and it needs your approval first.

| Where | Script | What it does |
|---|---|---|
| Laptop | `azure-create-vm.ps1` | Prints the `az` commands for one Ubuntu VM in the `Demo` resource group: SSH from your IP only, ports 80/443, daily auto-shutdown, tag `app=coverwise`. Runs them only with `-Execute`. `-Delete -Execute` removes them. |
| Laptop | `push-to-vm.ps1` | Ships `git archive <ref>` (committed files only: never `.env`, `data\` or uncommitted edits) over SSH. Switches `/opt/coverwise/app` to the new release and deploys. `-Bootstrap` runs the first-time setup. `-DryRun` shows the steps. |
| VM | `bootstrap-vm.sh` | Installs Docker Engine and the Compose plugin, Nginx, UFW and (optionally) Certbot. Writes the Nginx site, generates `.env`, runs the first deploy and adds a daily backup cron job. Safe to re-run. |
| VM | `generate-env.sh` | Creates `.env` (mode 600) with random secrets and per-install admin/demo passwords. Never overwrites an existing file. |
| VM | `deploy.sh` | Backup, then keep the current images as `:previous`, then build, start, health check and smoke test through Nginx. Rolls back by itself if the new release is unhealthy. |
| VM | `rollback.sh` | Restarts the `:previous` images. Data is untouched, because schema changes are additive only. |
| VM | `backup.sh` / `restore.sh` | `pg_dump` of the 8 databases plus tarballs of the claim and KYC document volumes, with checksums, keeping 7. With the AI profile on, they also cover the 2 knowledge databases (embeddings, conversations, document metadata) and the `knowledgeblobs` and `aiusage` volumes. `restore.sh <dir>` is a dry run until you add `--yes`. |
| VM | `ai-profile.sh on\|off\|status` | Switches the optional AI services (pgvector knowledge base, document-service, rag-service, seed job; fake provider) by editing `COMPOSE_PROFILES`/`COVERWISE_AI` in `.env`, then redeploys. `off` backs up first and keeps the AI volumes. At first install use `push-to-vm.ps1 -Bootstrap -WithAI` (or `bootstrap-vm.sh --with-ai`). Plan for about 2 GB more RAM. |
| — | `docker-compose.prod.yml` | Overlay: no host ports for services or PostgreSQL, gateway and frontend on 127.0.0.1 only, `VITE_API_URL=/api`, AI off, trusted proxy ranges for rate limiting. |
| — | `nginx-coverwise.conf.template` | `/` → :5173, `/api/` → :8000. Adds `client_max_body_size 6m` (needed for 5 MB claim and KYC uploads, which the old VM lacked), a replaced `X-Forwarded-For`, security headers and SSE-friendly proxying. |

## Typical reset recovery

**1. VM** (billed; get approval and check the price for the size and region first):

```powershell
ssh-keygen -t ed25519 -f $HOME\.ssh\coverwise
.\scripts\deploy\azure-create-vm.ps1            # review
.\scripts\deploy\azure-create-vm.ps1 -Execute   # create; prints the public IP
```

Or create the VM in the portal with the same settings.

**2. First deploy.** It ships the commit you choose, so commit first:

```powershell
.\scripts\deploy\push-to-vm.ps1 -VmHost <ip> -KeyPath $HOME\.ssh\coverwise -Bootstrap -Domain <ip-or-dns> -Email <you>
```

Without a DNS name, use the IP as `-Domain` and omit `-Email`; the site is then HTTP only. Read the generated admin password on the VM with `grep ADMIN_PASSWORD /opt/coverwise/app/.env`.

**3. Later updates:**

```powershell
.\scripts\deploy\push-to-vm.ps1 -VmHost <ip> -KeyPath $HOME\.ssh\coverwise
```

**4. If something is wrong:** `ssh` in, `cd /opt/coverwise/app`, then run `bash scripts/deploy/rollback.sh`. To restore data, run `bash scripts/deploy/restore.sh /opt/coverwise/backups/<stamp> --yes`.

**5. End of training:** `.\scripts\deploy\azure-create-vm.ps1 -Delete -Execute`. Copy any backups you need off the VM first; they contain (fictional) personal data.

## Notes
- The stack is the core marketplace (8 services, gateway, frontend, PostgreSQL). The AI assistant needs the document and rag services plus a model provider. It stays off (`GATEWAY_AI_ROUTES=false`, `VITE_ENABLE_AI_FEATURES=false`) until that is planned and approved.
- Rate limits are in memory per gateway process and reset on restart. Nginx adds a coarse per-IP limit of 20 requests/s.
- Not yet run against a real VM: there is no Docker engine on the development host. The shell scripts pass `bash -n`, the merged Compose config was validated with `docker compose config`, and both PowerShell scripts were dry-run. The first real run should be treated as a rehearsal.
- The earlier staging-rehearsal tooling (`scripts/vm/staging.sh`, `docs/deployment-claim-documents.md`) is kept for upgrading a running VM without downtime.
