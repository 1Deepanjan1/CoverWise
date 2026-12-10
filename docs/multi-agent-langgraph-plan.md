# CoverWise: multi-agent AI with LangGraph (implementation plan)

*Drafted 2026-12-09 on `feature/enterprise-ai` (`main` = `555c03c`, CI/CD green, `CI_PUBLISH=true`). **Approved 2026-12-09. P0 on `main` (CI run 6 green). P1 Fraud Detection Agent on `main` (CI run 7 green). P2 KYC Verification Agent and Admin AI review on `main` (CI run 8 green). P3 Claim Assessment Agent on `main` (CI run 10 green). P4 Customer Support Agent on `main` (CI run 11 green). P5 integration and hardening on `main` (CI run 12 green). P6 Azure OpenAI preparation implemented and mock-tested (local commit, not pushed); real-Azure verification (G2 resource, G3 paid evaluation, calibration) still pending. P6 deviation: the model assists the rules (intent fallback, added lookups, explanations) instead of replacing the deterministic planners, so every decision path stays rule-based. P5 followed the user's focus list instead of the original row: policy-specific grounding, restart coverage for KYC and support, cross-agent security tests, a hard evaluation set and two fixes (quality gate, support classifier). Not done from the original row: cross-case fraud flagging, stale-draft handling, trace viewer polish and an `ai-eval.ps1 -Agents` report (the agent evaluations run as pytest suites). P4 deviations: support chat returns JSON, not SSE; escalations live in agent-service's own table and notify no one (admins see the queue); Ask CoverWise stays sign-in only, so signed-out visitors get the public catalog, not the agent; `/support/messages` kept for compatibility. P3 deviations: the claim rules live in claims-service (`claim_assessment.py`, like fraud and KYC) instead of the agent; the Fraud agent runs nested inside the claim subgraph so the quality gate can use its band; 22 evaluation cases instead of 20.** See ARCHITECTURE §21 for what was built.

**P2 deviations:** the KYC agent's `identity_risk` step uses deterministic duplicate-identity bands from the KYC signals instead of calling the Fraud subgraph in identity mode, and there is no automatic re-poll for pending checks (the run finishes with "recheck later" and the admin prepares it again).

**P0 deviations from this plan:**
- The `coverwise_agent` database lives in the AI profile's knowledge-db, not the main PostgreSQL. The idempotent `knowledge-db-init` job covers existing volumes.
- The fraud-input endpoints (`fraud-signals`, `kyc-signals`) move to P1 with the scorer. P0 ships `review-bundle` and the KYC `summary`, and reuses the existing KYC status endpoint.

*Original plan: It replaces steps 2 and 4 of [implementation-plan-next-features.md](implementation-plan-next-features.md) (§5 fraud signals and §3 claim assessment) and adds a KYC agent and a support agent. Step 3 (plan recommendations) and step 5 (real Azure OpenAI) are unchanged.*

## 0. Principles (unchanged from earlier AI work)

- **AI advises; people decide.** No agent approves, rejects, pays, prices, verifies KYC or changes a policy, claim or customer record. Every critical outcome goes through the existing admin endpoints, which stay exactly as they are.
- **Reuse before building.** The agents orchestrate what already exists:
  - the OCR and KYC checks (`kyc_checks.check_document`);
  - the claim document checks (`verification.check_document`, `claim_summary`);
  - RAG retrieval (`rag-service /internal/search`) and the assistant pipeline;
  - `coverwise_ai`: fake and Azure providers, token budget, guardrails, grounding, PII masking;
  - the gateway, harness, Compose profile `ai`, deploy kit and CI.
- **Free and local by default.** `AI_PROVIDER=fake` stays the default everywhere, including CI. Azure OpenAI is a configuration switch after gate G2, with no code changes.
- **Deterministic first, LLM second.** Scores, routing and limits come from code. The model only summarises and explains evidence that has already been computed, and its output is grounded against that evidence.

## 1. What we reuse

| Existing piece | Where | Used by |
|---|---|---|
| KYC OCR, field extraction, Verhoeff/format checks, name and DOB match, expiry, duplicate file and duplicate ID-hash signals, masked OCR text | `customer-service/app/kyc_checks.py`, `kyc_routes.process_submission` | KYC agent, Fraud agent (identity signals) |
| Claim document OCR, invoice fields, duplicate file and invoice, name mismatch, invoice date vs. policy start, billed vs. claimed | `claims-service/app/verification.py`, `document_routes.process_document` | Claim agent, Fraud agent (document signals) |
| Policy, coverage limits, dates | `policy-service` internal API (`clients.get_policy`) | Claim, Fraud, Support |
| Hybrid retrieval with role and plan filters, citations | `rag-service /internal/search`, `retrieval.search` | Claim agent (coverage evidence), Support agent |
| Assistant: scope classification, refusals, grounding, streaming, conversations, feedback | `rag-service/app/assistant.py`, `coverwise_ai.guardrails`, `grounding` | Support agent |
| Fake and Azure chat models, daily token cap, retries, concurrency | `coverwise_ai.chat`, `usage.guarded_call` | All agents |
| Admin review endpoints | `POST /claims/{id}/review`, `POST /customers/kyc/{id}/review`, document review and recheck | Human decisions (unchanged) |
| Admin UI: claim review, claim documents, KYC queue and review, assistant panel | `frontend/src/components/admin/*`, `assistant/*` | Advisory panels are added beside these |
| Compose profile `ai`, `GATEWAY_AI_ROUTES`, `VITE_ENABLE_AI_FEATURES`, deploy, backup, CI build, scan and live tests | `docker-compose.yml`, `scripts/deploy/*`, `scripts/ci/*` | The new service joins these |

## 2. Architecture

### 2.1 Where the agents run: a new `agent-service` (recommended)

The earlier plan put claim assessment inside claims-service. With four agents spanning customers, claims, policies and RAG, one orchestration service is cleaner:

- **`services/agent-service`** (port 8011, Compose profile `ai`). It runs the LangGraph graphs, keeps run state and an audit trail, and serves the advisory API.
- **It owns no business data.** It reads through each owning service's internal API, and it can only write to its own tables (runs, steps, checkpoints, review tasks, support escalations).
- **The core stack is untouched.** Without `--profile ai`, nothing changes; the agent routes are off, the same as the assistant today.
- **LangGraph stays out of the core images.** Only agent-service installs it.
- **Small additions to the owning services.** Each gets **read-only internal endpoints** (§2.5) and the deterministic fraud scorer stays in claims-service, which owns the claim data.

The alternative, modules inside claims-service and customer-service, would mean two LangGraph runtimes, duplicated orchestration code, and no single place for cross-agent collaboration. I don't recommend it.

### 2.2 Graph layout

```
                         ┌──────────────── agent-service ────────────────┐
 trigger ─► supervisor ─►│ route by case kind                             │
 (admin     (router)     │  ├─ kyc_review      ─► KYC Verification Agent ─┼─► Fraud Agent (identity)
  button,                │  ├─ claim_review    ─► Claim Assessment Agent ─┼─► Fraud Agent (claim)
  event,                 │  ├─ fraud_screen    ─► Fraud Detection Agent   │
  customer               │  └─ customer_message─► Customer Support Agent ─┼─► RAG / status tools / escalation
  message)               │                                                │
                         │ human_review (interrupt) ─► record_outcome     │
                         └────────────────────────────────────────────────┘
        read-only tools ─► customer-service · claims-service · policy-service · rag-service (internal APIs)
        decisions       ─► admin uses the EXISTING review endpoints (agents never call them)
```

- **Supervisor:** a small deterministic router node (no LLM) that picks the agent from the case kind and checks limits, permissions and "one active run per subject".
- **Agents** are compiled **subgraphs**, so they can be reused (the Fraud agent runs alone or inside the KYC and Claim agents) and tested on their own.
- **Persistence:**
  - LangGraph checkpointer: SQLite natively, PostgreSQL in containers;
  - app tables (`agent_runs`, `agent_steps`, `review_tasks`, `support_escalations`): SQLAlchemy in the service's own database, the same pattern as every other service.

### 2.3 Shared state

One typed state (Pydantic) that all agents read and extend. Each node returns only the keys it changes, and list fields use append reducers.

| Field | Contents |
|---|---|
| `run_id`, `case_kind`, `subject` | Run id; `kyc_review` / `claim_review` / `fraud_screen` / `customer_message`; `{type: claim\|kyc_submission\|conversation, id}` |
| `actor` | Who started the run: role and user id. Customer runs carry the customer's own JWT for scoped reads |
| `evidence` | Facts gathered by tools, keyed by source (`claim`, `policy`, `documents`, `kyc`, `coverage`, `history`). Each item has `source`, `ref` (id or chunk id), `fetched_at` and **masked** content |
| `findings` | Deterministic findings from existing checks (code, severity, message, admin-only detail) |
| `fraud` | `{score 0–100, band LOW/MEDIUM/HIGH, signals[{code, weight, reason}]}`, admin-only |
| `draft` | Agent output: recommendation, reasons, citations to `evidence` refs, confidence band |
| `route` | Next step chosen by conditional edges, plus the reason it was taken (for the trace) |
| `guard` | Injection and exfiltration flags, grounding report, dropped sentences |
| `hitl` | `pending / approved_by_human / overridden / expired`, the review task id, the reviewer's note |
| `budget` | Steps used, tokens used, deadline; checked before every node |
| `errors` | Tool failures (type only, no payloads). Any error routes to human review, never to a silent result |

Separate views are filtered from the same state:
- **admin view:** everything;
- **customer view:** support answers, customer-visible statuses and templated next steps only. No fraud data, admin findings or other people's data.

A test enforces this split.

### 2.4 Agents: responsibilities, tools, routing

All tools are **read-only** and registered per agent in an allow-list. A test fails if any agent can reach a write route.

#### A. KYC Verification Agent (admin advisory)
**Trigger:** a submission's automatic check finished (`VERIFIED`, `REVIEW` or `REJECTED` status from `kyc_checks`), or an admin clicks "Prepare AI review".

| Node | Does | Tools |
|---|---|---|
| `gather_kyc` | Submission, masked fields, finding codes, profile match results, and how many other submissions share the same file or ID hash (counts only) | `GET /internal/customers/kyc/{id}/summary` (new, read-only) |
| `wait_or_recheck` | If the check is still `PENDING`, schedules a re-poll; never re-runs OCR itself | same |
| `identity_risk` | Calls the Fraud agent in identity mode (duplicate ID across accounts, rejected history) | Fraud subgraph |
| `draft_kyc_note` | A short note for the admin: `LOOKS_CONSISTENT` / `NEEDS_ATTENTION` / `LIKELY_INVALID`, with each reason cited to a finding code | Chat model (fake: template) |
| `human_review` | **Interrupt.** A review task appears in the admin KYC queue | — |
| `record_outcome` | After the admin decides through the **existing** KYC review endpoint, stores agreement or override and the note | own DB |

**Routing:**
- `CHECK_FAILED` or OCR unreadable → skip the draft and go to `human_review` with "manual check needed";
- duplicate ID hash on another account → `identity_risk` is mandatory and the band is at least MEDIUM;
- all findings `ok` → short path.

**Never:** sees raw ID numbers or unmasked OCR text (the summary endpoint returns masked values only); calls the KYC review endpoint; shows anything to the customer.

#### B. Fraud Detection Agent (admin advisory)
**Core:** a **deterministic scorer** in `claims-service/app/fraud.py` (pure functions, weights in config), exposed as `GET /internal/claims/{id}/fraud-signals`. It is the §5 design from the earlier plan:
- document signals from the existing findings;
- timing (soon after start, near expiry);
- amount (near the sum insured, high for the category);
- frequency (claims per customer or policy in 12 months);
- identity (KYC status and duplicate counts via a status-only customer-service endpoint).

| Node | Does | Tools |
|---|---|---|
| `score` | Gets the score, band and signals (claim mode) or the identity signals (identity mode) | fraud-signals endpoint; KYC summary counts |
| `explain` | Turns signals into plain-language reasons for admins; numbers come only from the signals | Chat model (fake: template); grounding against the signals |
| `escalate?` | **HIGH band** → creates a review task "high fraud risk" (still advisory); LOW/MEDIUM → returns to the caller | own DB |

**Guarantees:**
- no protected attributes (gender, religion, caste, location as a proxy);
- the score never auto-rejects a claim or delays payment;
- the score is never visible to customers;
- a code test proves no status change follows from the score.

#### C. Claim Assessment Agent (admin advisory)
**Trigger:** an admin clicks "Prepare AI assessment", or (optionally, `AGENT_AUTO_RUN=true`) all of the claim's documents have finished their checks.

| Node | Does | Tools |
|---|---|---|
| `gather_claim` | Claim, events, policy and limits, KYC status, documents with their findings and `claim_summary` | `GET /internal/claims/{id}/review-bundle` (new, read-only); policy internal API; KYC status |
| `documents_ready?` | Any document `PENDING` → wait (bounded re-poll). `CHECK_FAILED` → note "manual document review" | same |
| `coverage_evidence` | Searches the policy wording for waiting periods, exclusions and sub-limits relevant to the claim type and diagnosis, with citations | `rag-service /internal/search` with `role=admin`, `plan_id` |
| `fraud_check` | Runs the Fraud agent in claim mode | Fraud subgraph |
| `draft_assessment` | `LIKELY_PAYABLE` / `NEEDS_INFORMATION` / `LIKELY_NOT_PAYABLE`, a suggested payable amount **range** with arithmetic from the evidence, and reasons with citations | Chat model; `ground_answer`, `check_model_output`, `validate_citations` |
| `quality_gate` | Drops uncited sentences. If too much is dropped, or the evidence conflicts, it downgrades to `NEEDS_INFORMATION` | code |
| `human_review` | **Interrupt.** The task appears on the admin claim review screen | — |
| `record_outcome` | After the admin uses the **existing** `POST /claims/{id}/review`, stores agreement, override and note (for evaluation) | own DB |

**Routing:**
- no RAG hit above the threshold → the "coverage evidence missing" path, which forces `NEEDS_INFORMATION`;
- fraud HIGH → the recommendation cannot be `LIKELY_PAYABLE` without a "fraud review" flag;
- claimed amount above the limit → reason added automatically.

#### D. Customer Support Agent (customer-facing, extends the existing assistant)
Today the assistant refuses account-specific questions (`classify_scope → account_specific`). The support agent answers them safely with tools scoped to the signed-in customer.

| Node | Does | Tools |
|---|---|---|
| `guard_input` | `check_user_input` (injection, exfiltration, length), PII masking | `coverwise_ai.guardrails` |
| `classify_intent` | `policy_question` / `my_status` (claim, KYC, policy, payment) / `how_to` (deep links) / `claim_decision_or_advice` (polite refusal, as today) / `human` (asks for a person) | Rules first (`classify_scope` plus keywords); the LLM only for ambiguous cases, choosing from a fixed enum |
| `answer_policy` | The **existing RAG pipeline** (`assistant.prepare` / `finalize`), unchanged, with citations and grounding | rag-service |
| `lookup_status` | Reads **only the caller's own** records through the public APIs, forwarding the customer's JWT, so each service's ownership checks apply (`GET /claims`, `/claims/{id}`, `/customers/me/kyc`, `/policies`) | Gateway or service APIs with the user's token |
| `compose_reply` | A templated, customer-safe reply: statuses, missing documents, next steps. Never fraud data, admin findings or other customers | Templates; LLM rewording optional (after G2), grounded |
| `escalate` | Creates a support escalation (topic, conversation id, masked summary) for an admin. The customer sees "a member of our team will contact you" | own DB plus a notification to admins |

**Routing:**
- `my_status` with no records → a friendly "nothing found" reply;
- repeated low-confidence answers or an explicit request → `escalate`;
- injection detected → refusal, with nothing else from the turn used.

### 2.5 New read-only internal endpoints (owning services keep their data)

All use the existing `X-Internal-Token` and are not routed by the gateway.

| Service | Endpoint | Returns |
|---|---|---|
| customer-service | `GET /internal/customers/kyc/{submission_id}/summary` | Status, doc type, **masked** extracted fields, finding codes and messages, counts of duplicate file and ID-hash matches, review state. No file, no raw number, no OCR text |
| customer-service | `GET /internal/customers/{user_id}/kyc-signals` | Verified or not, rejected history count, duplicate-ID count (for the fraud scorer) |
| claims-service | `GET /internal/claims/{id}/review-bundle` | Claim, events, documents with findings, `claim_summary`, claim history counts |
| claims-service | `GET /internal/claims/{id}/fraud-signals` | Deterministic score, band, signals |

### 2.6 Multi-agent collaboration

- **Subgraph calls, not chat between agents.** The KYC and Claim agents call the Fraud agent as a compiled subgraph with a typed input and output, so its result lands in the shared `fraud` field.
- **One shared, auditable state.** Every handoff appears in `agent_steps`, so the admin trace shows "Claim agent → Fraud agent (score 62, MEDIUM) → back".
- **Cross-case signals.** When a KYC run finds an ID hash shared across accounts, the supervisor flags open claims of those users for a fraud screen (a review task, not an action).
- **Support stays separate.** The support agent never reads admin advisory data. It can tell a customer only the customer-visible status ("under review").

### 2.7 Human in the loop

- **Critical decisions stay human-only:**
  - claim approve, reject or approved amount;
  - KYC verify or reject;
  - acting on a HIGH fraud band;
  - closing a support escalation.

  Agents produce a draft and stop.
- **Mechanism:**
  - every admin graph ends in `interrupt()` at `human_review`, with the state checkpointed;
  - a `review_tasks` row appears in an **AI review queue**;
  - the admin decides through the **existing endpoint**, then the UI calls `POST /agents/runs/{id}/resume` with `{agreed: bool, note}`;
  - `record_outcome` stores it.
- **Overrides are first-class.** Disagreeing is one click, with an optional reason. Agreement rates feed the evaluations.
- **Expiry and re-runs:**
  - tasks expire after N days (config);
  - new documents or a changed claim invalidate the draft ("stale — re-run"), and re-runs happen only on admin request or new evidence.
- **Restart-safe:** a run waiting for review survives a service restart (checkpoint). A test covers this.

### 2.8 Frontend integration (behind `VITE_ENABLE_AI_FEATURES`)

| Where | What |
|---|---|
| **Admin › AI review** (new tab) | A queue of review tasks (KYC, claim, high fraud, escalations) with filters by kind and band, age and status |
| **Admin › Claims › review** | An "AI assessment (advisory)" panel next to the existing approve/reject form: recommendation, amount range, reasons with clickable citations (policy chunk, document finding), fraud band and signals, "Agree / Disagree + note" controls that appear after the admin decision, and a step-by-step trace |
| **Admin › KYC › review** | An "AI KYC note (advisory)" panel with the finding-based reasons and identity-risk band |
| **Customer assistant panel** | The same launcher. It now answers status questions ("Where is my claim CW-…?") with cards linking to the claim or KYC page, plus a "Talk to a person" button for escalation |
| Everywhere | A clear "AI suggestion: a person makes the decision" label. Loading, empty and error states follow `.claude/frontend/skills.md`. No fraud wording anywhere in customer views (Vitest checks) |

API (through the gateway, AI routes only):
- admin: `POST /api/agents/cases` `{kind, subject_id}`, `GET /api/agents/runs/{id}`, `GET /api/agents/review-tasks`, `POST /api/agents/runs/{id}/resume`;
- customer: `POST /api/agents/support/chat` (SSE streaming like the assistant).

### 2.9 Security and guardrails

| Risk | Control |
|---|---|
| An agent changes a decision | No write tools. The tool allow-list has only GET routes plus `/internal/search`. A contract test scans the agent-service code and the tool registry for review, activate and payment routes. Existing endpoints still require an admin |
| Prompt injection via documents or chat | Document and OCR text reaches the model only as delimited, masked `<document>` data. `scan_retrieved_text` and `check_user_input` run first. Routing is deterministic, so injected text can't pick tools or branches. Injection test corpus per agent |
| PII leakage | Masked fields only (`kyc_checks.mask_text`, existing PII masking). Logs hold ids and codes, never names, numbers or text. No raw ID numbers leave customer-service |
| Hallucinated facts | Every factual sentence is cited to evidence and checked with `ground_answer`. Numbers must appear in the evidence. Uncited sentences are dropped, and the quality gate downgrades the recommendation |
| Cross-customer access | Support tools forward the customer's own JWT, so the owning services enforce ownership. Admin agents require the admin role at the gateway and in agent-service |
| Fraud bias or harm | Rule weights documented; no protected attributes; never shown to customers; HIGH is "review", never "reject" |
| Runaway cost or loops | Per-run step limit, deadline and token cap, on top of the shared daily budget (`AI_DAILY_TOKEN_LIMIT`). One active run per subject. Rate limits on the support chat (existing gateway limiter) |
| Auditability | Every node writes `agent_steps` (input summary, output, tool calls, model, tokens, duration, route reason). Runs are linked to the admin's final decision |
| Secrets | Same `.env` and CI rules. New variables go through `generate-env.sh` and `.env.example`; nothing hard-coded |

### 2.10 Docker and CI/CD compatibility

- **New image `agent-service`** (Dockerfile in the same pattern: python:3.12-slim, uid/gid 10001, healthcheck, read-only where possible). This makes **14 images**. Updates needed:
  - `lib.sh` `AI_SERVICES`;
  - `publish-images.sh` list (write-once tags unchanged);
  - the image scanner;
  - `ai-profile.sh`;
  - the backup and restore of its database.
- **Compose** (profile `ai`): the `agent-service` service with memory and CPU limits and `depends_on` claims, customer, policy and rag (healthy); the gateway `AI_ROUTES` set gains `agents`.
- **Database:** a new `coverwise_agent` database and `cw_agent` user in the main PostgreSQL. A small idempotent `agent-db-init` one-shot job creates them when missing, so **existing volumes on the VM work too** (the init script only runs on a fresh volume). Covered by `storage_check.py` and the readiness healthcheck in the same way as the other services.
- **CI:**
  - `unit-tests.sh` picks up the new service directory automatically;
  - `live-tests.sh` already starts the `ai` profile (the knowledge seed runs in CI today), so the new live tests run there with the fake provider;
  - the workflow and contract tests are updated for 14 images.

  Expected runner time: +1 to 2 minutes.
- **Dependencies for approval:**
  - `langgraph` and `langgraph-checkpoint-sqlite` (MIT, approved earlier as G1);
  - **new:** `langgraph-checkpoint-postgres` (MIT), for checkpoints in containers.

  No LangChain model packages are needed: nodes call our own `coverwise_ai` chat interface, so the Azure switch and token budget keep working as they are.

### 2.11 Azure OpenAI later

- **Unchanged switch:** `AI_PROVIDER=azure` switches every agent at once through the existing `AzureChatModel`.
- **Model output format:** nodes that need structure (intent, recommendation) request JSON with a fixed schema, validated with Pydantic. On a parse failure the node falls back to the template path.
- **Cost controls:**
  - per-agent token caps (`AGENT_MAX_TOKENS_PER_RUN`) inside the shared daily cap;
  - admin agents run on demand by default;
  - the support agent uses the LLM only where the rules can't decide.
- **Gates:** G2 (resource) and G3 (paid evaluation runs) stay as before. A cost estimate goes with G3.

## 3. Phased implementation

Every phase ends the usual way:
- unit, contract and live tests, plus the evaluation for that agent;
- lint;
- docs (ARCHITECTURE new §21, HARNESS, TASKS);
- a sensitive-data scan;
- a **local commit**; a push only with your approval.

| Phase | Scope | Main deliverables | Done when |
|---|---|---|---|
| **P0 Foundations** | agent-service skeleton and wiring | Service with health and DB readiness; shared state; tool registry with allow-list; read-only clients; `agent_runs`, `agent_steps`, `review_tasks` tables; checkpointer; supervisor router; gateway route; Compose and `agent-db-init`; CI and publish lists for 14 images; the 4 new internal endpoints (read-only) | Empty graphs run end to end with the fake provider; contract test "no write tools" passes; Compose and CI static tests pass |
| **P1 Fraud Detection Agent** | Deterministic scorer plus explain subgraph | `claims-service/app/fraud.py` with documented weights; `/internal/claims/{id}/fraud-signals`; KYC-signals endpoint; Fraud subgraph; admin band and signals on claim review; "high risk" filter | Unit tests per signal; synthetic scenario evaluation (recall ≥ 0.9 on HIGH, ≤ 10% of normal claims MEDIUM or above); no status change from the score (test) |
| **P2 KYC Verification Agent + HITL framework** | First interrupt and resume flow | KYC subgraph; review queue, resume endpoint and outcome recording; admin KYC advisory panel and AI review tab | Every run stops at human review; resume after restart works; no raw ID data in state or logs (test); 15 synthetic KYC cases agree with expected notes |
| **P3 Claim Assessment Agent** | Collaboration with Fraud and RAG | Claim subgraph using the review bundle, `/internal/search`, the Fraud subgraph and the quality gate; admin assessment panel with citations and trace | Every assessment cites evidence; injection inside a document can't change the route (test); 20 synthetic claims: agreement and citation validity recorded against thresholds |
| **P4 Customer Support Agent** | Extends the assistant | Intent router; status tools with the customer's JWT; escalations queue and admin view; assistant panel status cards and "Talk to a person" | Cross-customer access impossible (live test with two customers); customers never see fraud or admin data (tests); 30 scripted conversations meet intent accuracy ≥ 0.9; existing assistant evaluations unchanged |
| **P5 Multi-agent hardening** | Supervisor rules, cross-case signals, limits, observability | Cross-case fraud flagging; step, time and token limits; stale-draft handling; trace viewer polish; `ai-eval.ps1 -Agents` report | All evaluations green with the fake provider; full live suite plus CI green on a push (with approval) |
| **P6 (gated) Azure OpenAI** | Real model | G2 resource, G3 paid evaluation runs, calibration | Real-model evaluations meet the same thresholds; token use recorded |

Rough size: P0 M, P1 M, P2 M, P3 L, P4 M, P5 S–M, P6 S plus calibration.

## 4. Testing strategy

| Level | What |
|---|---|
| Unit | Each node with the fake model; conditional edges via parametrized states; scorer per signal; reducers; budget and step limits; JSON-schema fallback |
| Graph | Every admin path ends at `interrupt`; resume with agree and with override; resume after process restart (checkpoint); one active run per subject; subgraph handoffs recorded |
| Security | No write routes reachable (registry plus code scan); injection corpus (documents, chat, base64 variants); customer view filter; masked PII in state and logs; gateway authz (customer → admin agent routes is 403) |
| Contract | New internal endpoints: shape, internal token required, read-only; gateway route table; Compose, CI and publish lists for 14 images |
| Live (Compose, CI) | Admin runs a claim assessment, then approves through the existing endpoint, then the outcome is recorded; KYC note flow; support status question for the caller only; escalation reaches the admin queue |
| Evaluation | Synthetic, fictional datasets in `data-seed/agents/`: fraud scenarios, 15 KYC cases, 20 claims, 30 conversations. Metrics: agreement, recall and false-positive rate, citation validity, intent accuracy, refusal accuracy |
| Frontend | Vitest for the panels, queue and assistant cards; "AI suggestion" label present; no fraud wording in customer components |

## 5. Decisions needed from you

1. **Approve the plan and phase order** (P0 → P5; P6 stays gated by G2 and G3).
2. **New `agent-service`** (recommended) instead of modules inside claims-service and customer-service.
3. **Dependency:** `langgraph-checkpoint-postgres` (MIT) for container checkpoints, in addition to the already approved `langgraph` and `langgraph-checkpoint-sqlite`.
4. **Trigger mode:** admin agents run **on demand** by default, with an optional `AGENT_AUTO_RUN=true` to run automatically after checks finish (free with the fake provider; recommended off once on Azure).

Out of scope unless requested: autonomous decisions of any kind, real KYC or government APIs, paid OCR, Azure AI Search, model fine-tuning, or LangChain model wrappers.
