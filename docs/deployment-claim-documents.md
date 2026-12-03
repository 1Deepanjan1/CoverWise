# Deployment and rollback plan: claim supporting documents

**Scope:** release the claim document upload and OCR checks to the live CoverWise VM.
- Uses the existing VM and Docker only: **no new Azure resources**, no paid APIs.
- Nothing in this plan runs without the owner's explicit approval at each gate below.

## 1. What changes on the live stack

| Item | Change | Risk |
|---|---|---|
| `claims-service` image | New code, plus Tesseract (Debian package) and four Python packages | Rebuilt and recreated |
| `api-gateway` image | 6 MB limit on `/claims/{id}/documents`. `GATEWAY_AI_ROUTES=false` keeps the AI routes off, because the AI services aren't deployed | Rebuilt and recreated |
| `frontend` image | Claim document UI. `VITE_ENABLE_AI_FEATURES=false` (Dockerfile default) hides Ask CoverWise and Knowledge base | Rebuilt and recreated |
| PostgreSQL `coverwise_claims` | New table `claim_documents`, created on claims-service startup. **Additive only**: no existing table or column is altered | Old code ignores it |
| Docker volume | New named volume `claimdocs` for uploaded files. `pgdata` is untouched | Additive |
| Other 7 services + postgres | **Not rebuilt, not restarted** (`--no-deps`) | None |

**Expected downtime:**
- API: about 10–20 s while claims-service and api-gateway are recreated.
- Site: a few seconds while the frontend restarts.
- Images are built *before* the swap, with the old containers still serving.

## 2. Approval gates

| Gate | What it allows | Touches production? |
|---|---|---|
| G1 | Copy the code to the VM as a git bundle and run the staging rehearsal (§4) | No: separate directory, Compose project, network, volumes and image tags, localhost ports, and its own random secrets |
| G2 | Push `feature/enterprise-ai` → GitHub `main` (only if the live directory updates from GitHub; see §3, A5) | No |
| G3 | Production deployment (§5), including the Nginx upload-size change if needed (§3, A6) | **Yes** |
| G4 | Rollback (§6), if a trigger is hit | **Yes** |

## 3. Phase A: read-only inspection of the live VM (before G1)

These commands only read. Run them in `/home/azureuser/coverwise` and keep the output for the next steps.

```bash
cd /home/azureuser/coverwise
sudo docker compose version --short                          # A1: staging needs v2.24.0+
sudo docker compose ps --format 'table {{.Service}}\t{{.Image}}\t{{.Status}}'   # A2: names, images, health
free -m; df -h / "$(sudo docker info -f '{{.DockerRootDir}}')"           # A3: about 1.5 GB RAM, 5 GB disk free
git rev-parse HEAD 2>/dev/null && git status --short             # A4: is this a git checkout? local edits?
sudo docker inspect "$(sudo docker compose ps -q frontend)" -f '{{range .Config.Env}}{{println .}}{{end}}' | grep VITE_   # A5: live VITE_API_URL
sudo nginx -T 2>/dev/null | grep -nE 'client_max_body_size|location|proxy_pass'   # A6: upload size limit at Nginx
```

What each answer decides:
- **A1:** if older than 2.24.0, stop. The staging override needs `!reset`; ask before changing anything on the VM.
- **A4:**
  - A git checkout with no local edits: §5 updates the code with `git` after G2.
  - Local edits (often `docker-compose.yml` or `frontend/Dockerfile`): they must be carried over. Review `git diff` before updating anything.
  - Not a git checkout: §5 copies files from the staging checkout instead.
- **A5:** the production frontend is rebuilt with this exact `VITE_API_URL`.
- **A6:** Nginx's default `client_max_body_size` is **1 MB**, which would block 5 MB uploads before they reach the gateway.
  - Staging bypasses Nginx, so it can't catch this.
  - If no larger limit is set for the API location, §5 adds `client_max_body_size 6m;` there. The reload is zero-downtime.

## 4. Phase B and C: staging rehearsal (gate G1)

### B. Get the code to the VM without pushing

On the dev machine, after the release commit:
```powershell
git bundle create $env:TEMP\coverwise-staging.bundle feature/enterprise-ai
scp $env:TEMP\coverwise-staging.bundle azureuser@<vm-address>:~/
```
On the VM:
```bash
git clone -b feature/enterprise-ai ~/coverwise-staging.bundle ~/coverwise-staging
cd ~/coverwise-staging && git log --oneline -1          # must match the local release commit
```

### C. Rehearse, test and verify

```bash
cd ~/coverwise-staging
bash scripts/vm/staging.sh all        # or step by step: preflight, up, upgrade, test, rollback-drill
```

`scripts/vm/staging.sh` (with `docker-compose.staging.yml`):

| Step | What it does |
|---|---|
| preflight | Refuses to run from the live directory or with Compose < 2.24. Checks memory, disk and ports. Saves a snapshot of the live containers (ids, start times, restart counts) |
| up | Tags **copies of the current live images** as `coverwise-staging/<svc>:live` (tags only). Generates a staging `.env` with random secrets. Starts the old version on 127.0.0.1:18000 and creates test data with the customer-journey e2e |
| upgrade | Builds the new claims, gateway and frontend images one at a time. Swaps claims and gateway with `up --no-deps`, exactly like production, and measures the API gap. Verifies the 8 core services are healthy, AI routes return 404, the table is created, Tesseract is present, the volume is writable and **row counts are unchanged** |
| test | Unit tests inside the new claims image (all 3 real-Tesseract tests must run, none skipped) and the gateway image. Live e2e (customer journey + claim documents) inside the staging network. Frontend check |
| rollback-drill | Swaps back to the live images: verifies health, runs the journey e2e and lists claims as admin. Then rolls forward again and checks that uploaded documents are still there |
| down | Removes staging containers, volumes and `coverwise-staging/*` tags only |

Every step ends by comparing the live containers with the snapshot and fails if anything changed.

**Manual admin check** (`bash scripts/vm/staging.sh tunnel` prints the SSH tunnel; then browse `http://localhost:15173`). Use only fictional documents.

- [ ] Admin login works. Claims review lists existing claims.
- [ ] As a new customer:
  - buy a policy and submit a claim with 1–2 fictional invoices (PDF/PNG/JPG, ≤ 5 MB);
  - try a 6th file, a 6 MB file and a renamed `.txt`: all are refused with clear messages.
- [ ] Customer claim page:
  - document statuses go from Checking… to Checks passed / Flagged / Manual review, each with a plain reason;
  - the disclaimer is shown.
- [ ] Admin claim review:
  - document list, extracted fields, findings and OCR preview;
  - the download saves a file and does not open inline.
- [ ] Admin actions:
  - Verify, and Reject (a note is required);
  - Re-run checks.
  - The attention notice doesn't block Approve/Reject.
  - The claim status changes only when the admin decides.
- [ ] No Ask CoverWise button, no Knowledge base tab, no console errors. The layout works at phone width.

Afterwards: `bash scripts/vm/staging.sh down`. Optionally `rm -rf ~/coverwise-staging ~/coverwise-staging.bundle`.

## 5. Phase D: production deployment (gate G3)

Choose a quiet time and announce a short maintenance blip. `TS` ties the backups and rollback tags together.

```bash
cd /home/azureuser/coverwise
TS=$(date +%Y%m%d-%H%M); echo "$TS" | tee ~/last-deploy-ts
mkdir -p ~/backups && chmod 700 ~/backups

# D1 Backups (no downtime)
sudo docker compose exec -T postgres pg_dumpall -U postgres | gzip > ~/backups/coverwise-db-$TS.sql.gz
gunzip -t ~/backups/coverwise-db-$TS.sql.gz && ls -lh ~/backups/coverwise-db-$TS.sql.gz
sudo cp .env ~/backups/env-$TS && sudo chown azureuser: ~/backups/env-$TS && chmod 600 ~/backups/*
cp docker-compose.yml ~/backups/docker-compose-$TS.yml
git rev-parse HEAD > ~/backups/commit-$TS.txt 2>/dev/null || sudo tar czf ~/backups/app-dir-$TS.tgz --exclude=.env -C /home/azureuser coverwise

# D2 Baseline row counts (compare after deploy)
for q in "coverwise_auth:users" "coverwise_policy:policies" "coverwise_payment:payments" "coverwise_claims:claims"; do
  echo "${q#*:}=$(sudo docker compose exec -T postgres psql -U postgres -d ${q%%:*} -tAc "select count(*) from ${q#*:}")"
done | tee ~/backups/counts-$TS.txt

# D3 Rollback tags for the three images being replaced
for s in claims-service api-gateway frontend; do
  c=$(sudo docker compose ps -q $s)
  sudo docker tag "$(sudo docker inspect -f '{{.Image}}' $c)" coverwise-rollback/$s:$TS
  echo "$s $(sudo docker inspect -f '{{.Config.Image}}' $c)" >> ~/backups/images-$TS.txt   # image name Compose uses
done
sudo docker images 'coverwise-rollback/*'; cat ~/backups/images-$TS.txt
```

**D4. Update the code** (the path decided by A4):
- Git checkout: `git fetch origin && git merge --ff-only origin/main` (after G2). Re-apply any live-only edits recorded in A4.
- Otherwise: `rsync -a --exclude .git --exclude .env --exclude .staging ~/coverwise-staging/ ./`. Then restore live-only edits from `~/backups/docker-compose-$TS.yml`.
- Either way, check: `git diff`/`diff` shows only the expected changes, and `sudo docker compose config --quiet` passes.

```bash
# D5 Nginx upload size, only if A6 showed no limit of 6 MB or more for the API location
#     add inside that location block:  client_max_body_size 6m;
sudo nginx -t && sudo systemctl reload nginx            # zero-downtime reload

# D6 Build new images while the old containers keep serving (no downtime)
sudo docker compose build claims-service api-gateway
sudo docker compose build --build-arg VITE_API_URL=<value from A5> frontend

# D7 Swap only the three services (the downtime window, about 10-20 s)
sudo docker compose up -d --no-deps --no-build claims-service api-gateway frontend
```

**D8. Smoke tests (read-only):**
```bash
sudo docker compose ps                                                   # all healthy, 7 others not restarted
curl -s http://127.0.0.1:8000/health/services                            # "status":"ok", 8 services, no document/rag
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/api/documents     # 404 (AI routes off)
sudo docker compose exec -T claims-service tesseract --version | head -1
sudo docker compose exec -T postgres psql -U postgres -d coverwise_claims -tAc "select to_regclass('public.claim_documents')"
# re-run the D2 loop and compare with ~/backups/counts-$TS.txt (must be identical)
curl -sI https://<domain>/ | head -1                                      # 200
sudo docker compose logs --since 10m claims-service api-gateway | grep -iE 'error|traceback' || echo "no errors"
```

Then in the browser:
- admin login, existing claims visible, no AI button or Knowledge base tab;
- optionally one fictional upload on the demo customer's open claim. This adds a row to production, so it's your call.

Watch the logs for about 15 minutes.

## 6. Rollback (gate G4)

**Triggers:**
- health not `ok` 2 minutes after D7;
- login or claims pages broken;
- row counts differ;
- repeated 5xx errors;
- an upload problem that can't be fixed forward quickly.

```bash
cd /home/azureuser/coverwise; TS=$(cat ~/last-deploy-ts)
while read -r s name; do sudo docker tag coverwise-rollback/$s:$TS "$name"; done < ~/backups/images-$TS.txt
sudo docker compose up -d --no-deps --no-build claims-service api-gateway frontend      # about 10-20 s
curl -s http://127.0.0.1:8000/health/services
```
This points each service's image name (recorded in D3) back at the pre-deployment image, and then recreates only those three containers.

**What stays, deliberately:**
- The new compose settings work with the old images: the staging rollback drill runs exactly this combination.
- The `claim_documents` table and `claimdocs` volume are harmless to old code and keep customers' uploads for the roll-forward.
- **No database restore** is needed for a code rollback.

**Afterwards, align the code with what's running:**
- `git checkout $(cat ~/backups/commit-$TS.txt)`, or restore `app-dir-$TS.tgz`;
- `cp ~/backups/docker-compose-$TS.yml docker-compose.yml`.
- A later `docker compose up --build` then rebuilds the old version. Compose never deletes the volume by itself.
- Revert the Nginx line only if it causes a problem; a larger upload limit is harmless.

**A database restore** (from `coverwise-db-$TS.sql.gz`) is only for data corruption. It overwrites production data, so it is a separate decision with its own approval and is not part of a normal rollback.

## 7. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Live configuration differs from the repo (compose edits, build args) | A4/A5 record them; D4 carries them over; `docker compose config` before the swap |
| Nginx blocks uploads over 1 MB | A6 check; D5 adds `client_max_body_size 6m` with a zero-downtime reload |
| Build pulls newer base-image patches | Staging tests exactly the images the same build produces. Build production on the same day |
| VM memory/CPU pressure from OCR | Staging measures it with limits. OCR is one background task per upload, max 5 pages. Add a `cpus` limit to claims-service later if needed |
| Uploaded files aren't in `pg_dumpall` | Back up the volume separately when needed: `sudo docker run --rm -v coverwise_claimdocs:/v:ro -v ~/backups:/b alpine tar czf /b/claimdocs-$TS.tgz -C /v .` |
| Real personal documents on a demo site | Checks are advisory. Ask demo users to upload fictional documents only |

## 8. Cost

- No new Azure resources, SKUs, disks, IPs or paid APIs.
- Tesseract is open source and runs on the existing VM.
- Disk impact: roughly 1 GB of image layers during staging (removed by `down`), plus about 150 MB for the new claims image layers and small backups.
