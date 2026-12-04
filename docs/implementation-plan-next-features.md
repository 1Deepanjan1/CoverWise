# CoverWise: implementation plan for the remaining features

*Drafted 2026-12-04 on `feature/enterprise-ai` (`main` = `ded1bc4`). Plan only: nothing here has been built yet.*

**Principles:**
- **Reuse what exists:** services, `coverwise_ai` (fake/Azure providers, token budget, guardrails, grounding), the gateway, the harness and the deploy kit.
- **Local and free first.** Every feature works with `AI_PROVIDER=fake` and fictional data before any paid provider is used.
- **AI advises and people decide.** No AI component approves, rejects, pays, prices or changes a policy, claim or KYC record.
- **New dependencies are listed for approval** before they are added (AGENT.md §2).

## Approval gates

| Gate | What needs your approval | Cost |
|---|---|---|
| G1 | New Python dependencies: `langgraph`, `langgraph-checkpoint-sqlite` (both MIT) | Free |
| G2 | Create an Azure OpenAI resource in RG `Demo` and two Standard (pay-per-token) deployments with low TPM. Trainer confirmation, as before | No standing charge for Standard deployments; billed per token |
| G3 | Each paid run: re-indexing with real embeddings, the answer evaluation with the real model, and agent evaluations | Estimates in §1 |
| G4 | Creating the VM again and deploying (`scripts/deploy/`) | VM per-hour price, disk, public IP |

## Recommended order

| Step | Feature | Why this order | Size |
|---|---|---|---|
| 1 | §2 Containerized RAG assistant and knowledge base | Needed before the AI features can be deployed at all; fully local | M |
| 2 | §5 AI-assisted fraud signals | Deterministic and free; the agent (§3) consumes it | M |
| 3 | §4 Personalized plan recommendations | Independent; mostly catalog/quote logic | M |
| 4 | §3 Agentic claim assessment (LangGraph) | Builds on steps 1, 2 and the existing document checks | L |
| 5 | §1 Real Azure OpenAI | The code exists already; switching providers then lights up the AI in all features at once. It can move earlier whenever you approve G2 | S (+ calibration) |

Every step ends the usual way: unit, live, eval and lint runs; docs; TASKS; a local commit; a push only with approval.

---

## 1. Real Azure OpenAI integration

**Already in place:**
- `AzureChatModel` and `AzureEmbeddingModel` behind `AI_PROVIDER`;
- model options driven by env (`AZURE_OPENAI_*`);
- a daily token cap enforced before each call (`AI_DAILY_TOKEN_LIMIT`, `usage.guarded_call`);
- `scripts/check-azure-openai.ps1` and `scripts/ai-usage.ps1`;
- PII masking before prompts, and fictional data only.

**Work:**
1. G2: resource and deployments, guided as already planned:
   - `gpt-4.1-mini` (Global Standard) and `text-embedding-3-small` in South India;
   - lowest workable TPM;
   - tag `app=coverwise`.
2. Local `.env` only: endpoint, key and deployment names. Then the connectivity check, which makes one tiny call.
3. G3:
   - Re-index the 18 fictional documents: the embedding dimensions change, so the index is rebuilt and `index_version` bumped.
   - Run `ai-eval.ps1 -Answers` with the real model.
4. Calibrate and record:
   - `RAG_MIN_SIMILARITY` (default 0.30), `RAG_RELATIVE_CUTOFF` and `RAG_MIN_SUPPORT`, compared against the fake baseline;
   - real-model citation accuracy, grounding drop rate and refusal accuracy.
5. Resilience:
   - On provider errors or an exhausted budget, the assistant already returns a 503/429 message.
   - Add an `AI_FALLBACK=fake` option for demos, labelled "offline answer" in the UI.
6. Optional, not planned: Azure AI Content Safety Prompt Shields behind `check_user_input`. This is an extra paid service, so only on request.

**Cost estimate:** retail prices you verified (gpt-4.1-mini $0.40 in / $1.60 out per 1M tokens; embeddings about $0.02 per 1M). Re-check before G3.
- Re-indexing about 50k tokens: under $0.01.
- One answer evaluation (66 questions, about 3k in and 200 out each): about $0.10.
- Daily cap default 100k tokens: at most about $0.10/day for the assistant.

**Done when:**
- the real-model evaluation meets thresholds (answer rate ≥ 0.85, citation accuracy ≥ 0.90, refusals 10/10);
- the token use is recorded;
- `AI_PROVIDER=fake` still passes everything.

## 2. Containerized RAG assistant and knowledge base

> **Status (2026-12-04): implemented locally, not yet run.**
> - Done: Compose profile `ai`, one `COVERWISE_AI` switch, deploy, backup and restore, `ai-profile.sh`, and the static Compose tests. See ARCHITECTURE §20.1 and HARNESS §10.
> - Differs from the plan below: the seed job runs on every deploy. It is idempotent and skips titles already indexed, so no manifest-change detection is needed.
> - Still open: start the containers on a Docker host and check memory on the VM. This host has no Docker engine.

**Today:** `docker-compose.yml` runs the core platform only, with `GATEWAY_AI_ROUTES=false` and the AI UI off. The document and rag services have Dockerfiles, and the rag pgvector path is tested in `docker-compose.ai-test.yml`.

**Work:**
1. Add to `docker-compose.yml` under a Compose **profile `ai`**, so the core stack is unchanged unless you ask for `--profile ai`:
   - `knowledge-db`: `pgvector/pgvector:pg16`, its own volume and user `cw_rag`, no host port;
   - `document-service` (blob volume `knowledgeblobs`);
   - `rag-service`;
   - a one-shot `knowledge-seed` job that indexes `data-seed/knowledge/` the way `seed-knowledge.ps1` does;
   - memory and CPU limits on each.
2. Switches follow the profile:
   - the gateway gets `GATEWAY_AI_ROUTES=${GATEWAY_AI_ROUTES:-false}`;
   - the frontend build gets the `VITE_ENABLE_AI_FEATURES` build arg;
   - `scripts/deploy/docker-compose.prod.yml` and `push-to-vm.ps1` get an `-WithAI` option that sets both and adds the profile.
3. `AI_PROVIDER=fake` in containers by default. Azure only when the VM's `.env` is deliberately given Azure settings (after G2).
4. Backups:
   - `backup.sh` and `restore.sh` add the knowledge database and blob volume;
   - `deploy.sh` re-runs the seed job only when the manifest changes.
5. Sizing: check memory with the AI profile on a 4 GB VM (B2s). If it is too tight, the plan states the next size up and its price before G4.

**Tests:**
- `docker compose --profile ai config`, and the existing pgvector suite (`run-pgvector-tests.sh`).
- On the VM rehearsal, the live suite including `test_policy_assistant.py` through Nginx, plus `ai-eval.ps1 -Answers` against the containers.

**Done when:** `--profile ai` comes up healthy, the assistant answers with citations through Nginx, and the core stack without the profile is unchanged.

## 3. Agentic AI for claim assessment and document verification (LangGraph, human approval required)

**Goal:** give the claims team a prepared assessment for each claim: document check results, coverage and exclusion evidence with citations, fraud signals and a recommendation. The **admin's decision stays the only thing that changes a claim**.

**Where:** a module `services/claims-service/app/assessment/` in the claims-service, which already owns claims, documents and their checks. No new service and no new database: the new tables `claim_assessments` and `claim_assessment_steps` go in the claims database. Switch: `CLAIMS_AGENT_ENABLED` (default on locally with the fake provider).

**Graph** (LangGraph `StateGraph`, after G1). The state is the claim ID plus collected evidence, typed with Pydantic.

| Node | What it does | Tools (all read-only) |
|---|---|---|
| `gather` | Claim, policy and coverage limits, KYC status, documents and their automatic findings | Internal APIs: policy-service, customer-service `GET /internal/customers/{id}/kyc`, claims DB |
| `verify_documents` | Summarises existing document checks (OCR findings, duplicates, billed vs. claimed); re-runs checks only if a document is still `PENDING` | `verification.check_document` (existing) |
| `coverage_evidence` | Looks up waiting periods, exclusions and limits relevant to the claim in the policy wording, with citations | rag-service `/internal/search` (existing) |
| `fraud_signals` | Calls the fraud scorer (§5) | `fraud.score_claim` |
| `draft_assessment` | Writes a short summary and a recommendation (`LIKELY_PAYABLE` / `NEEDS_INFORMATION` / `LIKELY_NOT_PAYABLE`) with reasons. Every factual sentence is cited to evidence and goes through `ground_answer` and `check_model_output`; uncited sentences are dropped | Chat model (fake: a template from the evidence) |
| `human_review` | **Mandatory interrupt** (`interrupt_before`). The run is checkpointed (`langgraph-checkpoint-sqlite` locally, PostgreSQL in containers) and waits | — |
| `record_outcome` | After the admin decides through the **existing** `POST /claims/{id}/review`, stores whether they agreed, plus their note, for evaluation | Claims DB |

**Guardrails:**
- The agent has **no write tools** for claims, payments, policies or KYC. A test asserts that no node can change `Claim.status`.
- `POST /claims/{id}/review` is unchanged and needs an admin. The agent's recommendation is never applied automatically; the UI shows it as advice, and admins can disagree.
- Every step is stored (inputs summary, outputs, model, tokens, duration) as an audit trail. Prompts and outputs are PII-masked; document text goes to the model as `<document>` data only.
- Limits:
  - a step and time limit per run;
  - the shared token budget;
  - one active run per claim;
  - a re-run only on admin request or new documents.

**API and UI:**
- `POST /claims/{id}/assessment` (admin) starts a run in a background task. `GET /claims/{id}/assessment` returns the latest run with its steps.
- **Admin › Claims**: an "AI assessment (advisory)" panel with recommendation, reasons with citations, fraud signals and document summary. Admin approve/reject stays as it is.

**Tests:**
- Unit: each node with the fake model; the interrupt always reached; no status change without the admin endpoint; resume after restart (checkpoint); injection inside a document can't change the recommendation path.
- Live: an assessment on a fictional claim, then admin approval.
- Eval: about 20 synthetic claims with expected recommendations; measure agreement and citation validity.

**Done when:** every assessment stops at human review, the audit trail is complete, all tests pass with the fake provider, and the real-model run (G3) is evaluated before it is enabled anywhere shared.

## 4. Personalized insurance plan recommendations

**Approach:** transparent scoring, not a black box. The catalog-service owns the plans, so it computes the recommendations; an LLM is optional and only rewords already-computed reasons.

**Work:**
1. `POST /catalog/recommendations` (customer). Input:
   - an optional short questionnaire: category, members, budget, priorities such as cashless, maternity, low waiting period or senior cover;
   - the profile (age, city) with consent;
   - the customer's active policies through the policy-service internal API, to avoid suggesting duplicates.
2. Scoring (pure functions with weights in config):
   - eligibility filters: age band, category, sum insured available;
   - coverage fit;
   - premium against budget, using the **existing quote formula** from the quote-service for the estimate;
   - claim settlement ratio, waiting periods, network hospitals, rating.
3. Output: the top 3 plans, each with score and "why" bullets taken from plan facts. A link to compare them side by side on the existing Compare page.
4. Wording:
   - "Comparison aid based on the details you gave — not financial advice."
   - Consistent with the assistant's advice refusal; the assistant can link to the recommender instead.
5. Privacy: questionnaire answers aren't stored unless the customer saves them. No protected attributes (gender, religion) are used in scoring.
6. Optional with Azure: an LLM rewrites the bullets in plain language, checked by `ground_answer` against the plan facts. With the fake provider, the template text is used.

**Tests:** unit tests for the scoring and the filters; about 15 synthetic personas with expected top plans (precision@3); a live API test; Vitest for the UI.

**Done when:** recommendations are explainable, reproducible and labelled as a comparison aid, and the persona evaluation passes.

## 5. AI-assisted fraud detection

**Approach:** explainable risk signals that send claims for closer review. They never reject a claim, delay payment by themselves, or label a customer as fraudulent.

**Work:**
1. `services/claims-service/app/fraud.py` (pure functions): `score_claim(evidence) -> {score 0–100, band LOW/MEDIUM/HIGH, signals[]}`. Each signal has a code, weight, plain-language reason and admin-only details. Signals:
   - **Document:** existing document findings (duplicate file or invoice across claims, name mismatch, invoice date before the policy start, billed total far from claimed);
   - **Timing:** claim soon after policy start, or near expiry or lapse;
   - **Amount:** close to the sum insured, or high for the category (a percentile computed from the claims database);
   - **Frequency:** number of claims per customer or policy in 12 months;
   - **Identity:** KYC not verified or flagged, or the same ID hash on several accounts (existing KYC duplicate signals, via a status-only internal API).
2. Rules first; weights live in config and are documented. Optional later: an Isolation Forest on synthetic data (`scikit-learn`, needs approval). Only if rules prove insufficient.
3. Fairness and privacy:
   - no protected attributes (gender, religion, caste, location as a proxy);
   - signals are explained;
   - the score and its details are admin-only;
   - the customer sees nothing about a fraud score.
4. Admin UI: a risk band and reasons on the claim review screen, and a "high risk" filter on the claims queue. Decisions stay manual.
5. Evaluation: a fictional synthetic claim generator with labelled scenarios (duplicate invoice, staged early claim, inflated bill, normal claims). Report precision and recall per band, and the false-positive rate on normal claims.

**Tests:** unit tests per signal and for score banding; a test that no endpoint or code path changes claim status from the score; a live test.

**Done when:** every signal is explained, the synthetic evaluation meets agreed thresholds (for example, recall ≥ 0.9 on HIGH scenarios and ≤ 10% of normal claims MEDIUM or above), and the agent (§3) uses the scorer.

---

## Out of scope unless requested
- Real KYC providers or government APIs.
- Paid OCR (Azure Document Intelligence).
- Azure AI Search.
- Fine-tuning, multi-region setups, or Redis for rate limits.

The current interfaces (`OcrEngine`, `BlobStore`, the `chat` and `embeddings` providers, `SlidingWindowLimiter`) leave room for each of these later without redesign.
