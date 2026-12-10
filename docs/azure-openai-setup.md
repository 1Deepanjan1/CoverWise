# Azure OpenAI setup for CoverWise (P6)

This guide covers the manual Azure steps and the local commands to switch CoverWise from the free fake provider to
Azure OpenAI (**gpt-4.1-mini** for reasoning and answers, **text-embedding-3-small** for retrieval). Everything on
the CoverWise side is already implemented and tested with mocked Azure responses. The items in
[What still needs real Azure](#7-what-still-needs-real-azure-verification) have never run against a real model.

Constraints that still apply:
- Shared EY training subscription, Contributor on resource group **Demo** only.
- Lowest cost: Standard (pay per token) deployments, small TPM limits, no provisioned throughput (PTU), no extra
  services.
- Don't touch colleagues' resources or the live CoverWise VM. The VM and CI keep `AI_PROVIDER=fake`.
- Keys only in your local `.env`, which is git-ignored. Never in chat, commits, CI or screenshots.

## 1. Cost, before you start

Prices are USD per 1M tokens, Global Standard, South India, as recorded on 2026-12-03:
- gpt-4.1-mini: $0.40 input, $0.10 cached input, $1.60 output.
- text-embedding-3-small: about $0.02–0.024.

| Step | Tokens (estimate) | Cost (estimate) |
|---|---|---|
| `check-azure-openai.ps1` (two tiny calls) | < 100 | < $0.0001 |
| Reindex the 18 active documents (109 chunks, ~30,000 characters) | ~7,500 embedding tokens | < $0.001 |
| One support chat turn with a policy question | ~2,500 | ~$0.001–0.002 |
| One admin claim review (up to 6 planning calls + 2 explanations) | ~6,000–9,000 | ~$0.004 |
| Retrieval evaluation (67 query embeddings) | ~1,500 | < $0.001 |
| Answer evaluation (66 chat calls, optional, see step 6) | ~150,000–170,000 | ~$0.07–0.10 |

The resource itself costs nothing while idle. Hard limits on the CoverWise side:
- **Daily token cap:** `AI_DAILY_TOKEN_LIMIT`, 100,000 by default (worst case about $0.16/day). It is shared by every
  local service, including agent-service.
- **Per call:** at most 500 output tokens.
- **Retries:** 1 retry after a 429, timeout or 5xx error.
- **Concurrency:** 2 simultaneous calls per service.
- **Model calls per agent run:** 6 classify/plan calls.

## 2. Azure portal (manual)

1. **Create the resource.** Portal → *Create a resource* → **Azure OpenAI**.
   - Subscription: *Azure subscription 1*. Resource group: **Demo**. Region: **South India**.
   - Name: for example `coverwise-openai-<initials>`. It must be globally unique and becomes the endpoint host.
   - Pricing tier: **Standard S0**. Networking: *All networks* (the simplest option for a local test; restrict it
     later if you keep the resource).
   - Review + create. Creating the resource is free; usage is billed per token.
   - If creation fails with a provider or quota error, a subscription admin has to register
     `Microsoft.CognitiveServices` or grant quota. Your role can't do this.
2. **Deploy the chat model.** Open the resource in Azure AI Foundry → *Deployments* → *Deploy model* →
   **gpt-4.1-mini**.
   - Version **2025-04-14**. Deployment type: **Global Standard**.
   - Deployment name: **`gpt-41-mini`**.
   - Tokens per minute: the lowest the dialog allows that you're comfortable with. 10K–20K TPM is plenty; quota is
     shared with colleagues.
   - Keep the default content filter.
3. **Deploy the embedding model.** *Deploy model* → **text-embedding-3-small**.
   - Deployment name: **`text-embedding-3-small`**.
   - Deployment type: Standard or Data Zone, whichever the region offers. Use about 10K TPM.
   - Do **not** set a custom `dimensions` value. CoverWise stores 1536-dimension vectors and refuses any other size.
4. **Copy the connection details.** Resource → *Keys and Endpoint*:
   - the **Endpoint**, `https://<name>.openai.azure.com/`;
   - **Key 1**;
   - optionally, the `api-version` from a deployment's code sample. `2024-10-21` works for gpt-4.1-mini, including
     JSON mode.

## 3. Local `.env`

Edit only your local `.env` and keep the other lines as they are.

```
AI_PROVIDER=azure
AZURE_OPENAI_ENDPOINT=https://<name>.openai.azure.com/
AZURE_OPENAI_API_KEY=<Key 1>
AZURE_OPENAI_API_VERSION=2024-10-21
AZURE_OPENAI_CHAT_DEPLOYMENT=gpt-41-mini
AZURE_OPENAI_EMBEDDING_DEPLOYMENT=text-embedding-3-small
AZURE_OPENAI_CHAT_MODEL=gpt-4.1-mini
AZURE_OPENAI_EMBEDDING_MODEL=text-embedding-3-small
AZURE_OPENAI_TEMPERATURE=0.2
AI_DAILY_TOKEN_LIMIT=100000
AGENT_LLM_FEATURES=classify,plan,explain
AGENT_MAX_MODEL_CALLS=6
```

`AZURE_OPENAI_REASONING_EFFORT` must stay unset or `none`, because gpt-4.1-mini is not a reasoning model.

## 4. Commands (PowerShell, from the repository folder)

1. Check the settings with two tiny calls. This prints the deployments, the JSON-mode check and the embedding size,
   never the key:
   ```powershell
   .\scripts\check-azure-openai.ps1
   ```
   You should see `[embeddings] OK ... dimensions=1536`, `[chat] OK` and `JSON mode: OK`.
2. Restart the stack so every service reads the new `.env`:
   ```powershell
   .\scripts\stop.ps1
   ```
   ```powershell
   .\scripts\start.ps1
   ```
3. See the index state. It reports **NOT READY**, because the documents still carry fake vectors:
   ```powershell
   .\scripts\seed-knowledge.ps1 -Status
   ```
4. Re-embed every active document with text-embedding-3-small. This takes about a minute and costs well under a
   cent. It exits with an error if any document is left in the old space.
   ```powershell
   .\scripts\seed-knowledge.ps1 -Reindex
   ```
5. Check the token use and the estimated cost so far:
   ```powershell
   .\scripts\ai-usage.ps1
   ```

**Between steps 2 and 4**, vector search only compares vectors from the current embedding space. Documents not yet
reindexed get no vector match, so answers can be thinner for a minute, but fake and real vectors are never mixed.
Cached answers are keyed by provider and embedding space, so a fake answer is never served after the switch.

## 5. Smoke test (a few cents at most)

Sign in to the app as a demo customer and as the admin, and try:
- **Ask CoverWise, customer:** "What is the waiting period for pre-existing diseases under my policy?". The answer
  should cite your plan's wording.
- **Ask CoverWise, customer:** "mera claim kahan hai". Expected: your claim status. With the fake provider this was
  a clarifying question.
- **Admin › AI review:** start a claim review and a KYC review. Expected:
  - each run still stops at **Waiting for review**;
  - the scores and suggestions are the same as with the fake provider;
  - the explanations may now be written by the model, and only grounded sentences are kept.
- Run `.\scripts\ai-usage.ps1` again.

## 6. Paid evaluations (optional; decide before running)

Retrieval evaluation, which costs less than $0.001:
```powershell
.\scripts\ai-eval.ps1
```

The answer evaluation makes about 66 chat calls, roughly 150,000–170,000 tokens (about $0.10). That is more than the
default daily cap, so it stops with `AI_BUDGET_EXCEEDED` partway through. To run it fully:
1. Set `AI_DAILY_TOKEN_LIMIT=250000` for that day (worst case about $0.40).
2. Restart the stack.
3. Run:
   ```powershell
   .\scripts\ai-eval.ps1 -Answers
   ```
4. Set the cap back to 100000 afterwards.

The thresholds were set with fake models, so real-model results need a review rather than a pass/fail reading.

## 7. What still needs real Azure verification

Implemented and tested with mocked Azure responses only:
- **JSON-mode intent labels:** whether they are accurate on real messages, such as Hinglish and follow-ups.
- **Tool proposals:** whether gpt-4.1-mini proposes useful extra lookups. Invalid ones are rejected, but their
  usefulness is untested.
- **Grounded explanations:** how often the model's sentences pass the grounding check rather than falling back to
  the template.
- **Retrieval quality with real embeddings:** `RAG_MIN_SIMILARITY` defaults to 0.30 for Azure and was never
  calibrated. The relative cutoff and context size may also need tuning.
- **Answer evaluation numbers** with the real model.
- **Real usage:** token counts against the estimates, latency against `AZURE_OPENAI_TIMEOUT_SECONDS=30`, and 429
  behaviour at your TPM limit.
- **Content-filter interactions** with insurance wording.

## 8. Roll back (free)

1. Set `AI_PROVIDER=fake` in `.env`. You can leave the Azure lines.
2. Restart the stack.
3. Run `.\scripts\seed-knowledge.ps1 -Reindex` to move the index back into the fake embedding space.

To remove Azure costs completely, delete the two deployments, or the whole resource, in the portal.

## 9. What this does not change

- The live CoverWise VM, its Docker images and its `.env`.
- CI, which keeps `AI_PROVIDER=fake` and `CI_PUBLISH=false`.
- Docker Compose, which reads the same `.env` variables if you use it locally. agent-service now shares the AI usage
  ledger volume, so its model calls count against the same daily cap.
