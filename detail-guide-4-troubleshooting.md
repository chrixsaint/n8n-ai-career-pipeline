
---

# OmniRoute + n8n Job Agent — Complete Setup & Troubleshooting Handoff

## 1. Project objective

The goal is to run an n8n-based Job Agent while reducing unnecessary paid LLM usage.

The architecture is:

```text
                    ┌─────────────────────────┐
                    │        n8n Job Agent     │
                    │                          │
                    │ Job Matching             │
                    │ Job Normalization        │
                    │ Classification            │
                    │ Reviewers                 │
                    │ Resume Builder            │
                    │ Cover Letter Builder      │
                    └────────────┬────────────┘
                                 │
                     OpenAI-compatible API
                                 │
                                 ▼
                    ┌─────────────────────────┐
                    │       OmniRoute         │
                    │      Docker container   │
                    │                         │
                    │  Provider routing       │
                    │  Priority fallback      │
                    │  Combos                 │
                    │  Health/circuit breaker │
                    └────────────┬────────────┘
                                 │
              ┌──────────────────┼──────────────────┐
              │                  │                  │
              ▼                  ▼                  ▼
          NVIDIA NIM           Groq             OpenRouter
          free models        free tier          free models
```

OmniRoute is acting as a **routing/proxy layer**, not as a local model runtime. No model weights are being downloaded to the laptop. OmniRoute exposes an OpenAI-compatible API, which is why n8n can use it through an OpenAI Chat Model credential. ([GitHub][1]) 

The underlying design goal was:

* keep the highest-value/most sensitive generation tasks on OpenAI;
* move suitable reasoning/review tasks to verified free providers;
* use multiple providers so one provider's rate limit or outage does not stop the workflow;
* keep the n8n workflow largely provider-independent by calling a named OmniRoute combo.

The original research also explicitly recommended this separation between critical OpenAI tasks and free-provider pools.

---

# 2. Existing Docker environment

The laptop already had an n8n Docker deployment.

Working directory:

```text
~/n8n
```

Compose file:

```text
~/n8n/compose.yaml
```

We added OmniRoute **alongside n8n in the same Docker Compose project** rather than creating a separate VM or local model server.

Current verified Compose configuration:

```yaml
services:
  n8n:
    image: docker.n8n.io/n8nio/n8n:latest
    container_name: n8n
    restart: unless-stopped
    network_mode: host
    environment:
      - N8N_HOST=localhost
      - N8N_PORT=5678
      - N8N_PROTOCOL=http
      - NODE_ENV=production
      - GENERIC_TIMEZONE=Europe/Bucharest
      - TZ=Europe/Bucharest
      - N8N_SSRF_PROTECTION_ENABLED=true
      - N8N_SSRF_ALLOWED_HOSTNAMES=localhost,127.0.0.1
      - N8N_SSRF_ALLOWED_IP_RANGES=127.0.0.1/32
    volumes:
      - n8n_data:/home/node/.n8n

  omniroute:
    image: diegosouzapw/omniroute:latest
    container_name: omniroute
    restart: unless-stopped
    network_mode: host
    environment:
      - OMNIROUTE_MEMORY_MB=1024
      - APP_LOG_TO_FILE=true
      - INITIAL_PASSWORD=CHANGE_ME_NOW
      - JWT_SECRET=${OMNIROUTE_JWT_SECRET}
    volumes:
      - omniroute_data:/app/data

volumes:
  n8n_data:
  omniroute_data:
```

The Compose configuration was validated with:

```bash
docker compose -f ~/n8n/compose.yaml config
```

Both containers use:

```yaml
network_mode: host
```

This is important.

Because n8n and OmniRoute are using host networking, n8n can reach OmniRoute through:

```text
http://127.0.0.1:20128/v1
```

rather than:

```text
http://omniroute:20128/v1
```

The latter would be appropriate for a bridge-network/container-DNS architecture, but **that is not our current architecture**.

The original research considered a bridge-network configuration, but the working implementation was kept on host networking.

---

# 3. Why OmniRoute was added to the existing Docker setup

We did **not** want:

```text
n8n → local LLM → laptop GPU/CPU
```

Instead:

```text
n8n → OmniRoute → hosted AI providers
```

This means the laptop is primarily running:

* n8n
* OmniRoute
* Docker

while the actual inference occurs at the external providers.

This is consistent with OmniRoute's architecture as an OpenAI-compatible routing layer rather than a local inference engine. ([GitHub][1])

---

# 4. OmniRoute persistent storage

The important volume is:

```yaml
omniroute_data:/app/data
```

This is critical because OmniRoute's provider/configuration information needs to persist across container restarts.

The conceptual architecture is:

```text
Docker container
     │
     ▼
/app/data
     │
     ▼
omniroute_data Docker volume
```

Do **not** remove the volume casually.

If the container is recreated but the volume remains, OmniRoute configuration can persist.

The n8n volume similarly stores n8n's own data:

```text
n8n_data:/home/node/.n8n
```

---

# 5. OmniRoute dashboard

OmniRoute is running on:

```text
http://127.0.0.1:20128
```

The API endpoint is:

```text
http://127.0.0.1:20128/v1
```

The dashboard redirects to:

```text
/dashboard
```

A health/basic connectivity check that worked:

```bash
curl -I http://127.0.0.1:20128
```

Expected result was a redirect:

```text
307 Temporary Redirect
```

toward:

```text
/dashboard
```

---

# 6. OmniRoute authentication

We initially logged into the OmniRoute dashboard using the default password and then changed it.

The new dashboard password is private and **must never be pasted into an AI conversation**.

There are several different types of credentials in OmniRoute, and this distinction caused some confusion during setup.

### Dashboard password

Used for:

```text
OmniRoute dashboard login
```

### API/Endpoint key

Used by:

```text
n8n → OmniRoute
```

### Management/API credentials

Used for programmatic administration of OmniRoute.

The official documentation distinguishes normal provider/API usage from management operations. ([GitHub][2])

---

# 7. OmniRoute n8n API key

We created an OmniRoute API key through the dashboard.

Name:

```text
n8n-omniroute
```

Type:

```text
Standard
```

Permissions:

```text
All models
```

The key is active.

The following settings were used:

```text
Management Access: Disabled
Own Cost and Token Usage: Enabled
Shared Account Quota: Disabled
Allow local usage command: Disabled
```

The actual secret is stored privately.

**Never put the actual secret into a troubleshooting prompt.**

---

# 8. Important environment-variable naming issue

Our existing environment variable is:

```text
OMNIROTER_API_KEY
```

Notice the spelling:

```text
OMNIROTER
```

not:

```text
OMNIROUTE
```

This is an existing naming convention in our setup.

If another AI suggests:

```text
OMNIROUTE_API_KEY
```

it must first check whether the local `.env` actually uses that name.

Do **not** rename it blindly because existing scripts may depend on:

```text
OMNIROTER_API_KEY
```

---

# 9. Current provider inventory

This is the important distinction between:

### A. Providers actually configured/tested

and

### B. Providers we researched but did not ultimately use.

---

## A. NVIDIA NIM — ACTIVE

Provider:

```text
NVIDIA NIM
```

OmniRoute model namespace:

```text
nvidia/...
```

This became one of the primary free-provider sources.

Verified models included:

```text
nvidia/nvidia/nemotron-3-ultra-550b-a55b
nvidia/nvidia/nemotron-3-super-120b-a12b
nvidia/nvidia/nemotron-3.5-lightning-30b-a3b
nvidia/google/gemma-4-31b-it
nvidia/google/diffusiongemma-26b-a4b-it
nvidia/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning
```

We also previously verified:

```text
nvidia/poolside/laguna-xs-2.1
```

but it subsequently encountered:

```text
503 ResourceExhausted
Worker local total request limit reached
```

That was treated as provider capacity exhaustion, not proof that the model itself was invalid.

### Important NVIDIA failures

These should **not** currently be treated as production candidates:

```text
nvidia/deepseek-ai/deepseek-v4-pro-0813
```

returned an upstream 410.

```text
nvidia/deepseek-ai/deepseek-v4-flash-0731
```

returned an upstream 410.

```text
nvidia/openai/gpt-oss-120b
```

returned an upstream 410 through NVIDIA.

```text
nvidia/moonshotai/kimi-k3
```

timed out.

---

# 10. Groq — ACTIVE

Provider:

```text
Groq
```

One connection:

```text
main
```

The connection initially appeared disabled, which caused the first automated benchmark to incorrectly make the Groq models look broken.

After enabling the connection, direct tests succeeded.

Verified models:

```text
groq/openai/gpt-oss-120b
groq/openai/gpt-oss-20b
groq/qwen/qwen3.8-27b
```

All three passed:

* basic chat;
* strict JSON;
* five repeated reliability tests.

Each achieved:

```text
5/5 reliability
```

We also tested:

```text
groq/llama-3.3-70b-versatile
```

and received:

```text
404
```

Therefore it was **not** included in our production pools.

---

# 11. OpenRouter — NOW ACTIVE

You have now added:

```text
OpenRouter
```

to OmniRoute.

The screenshot confirms:

```text
OpenRouter
1 connection
main
connected
```

The connection is active.

The next step is to query OmniRoute's model catalog and identify which OpenRouter models are actually exposed through this connection.

We should **not assume that every OpenRouter `:free` model is usable**.

The correct procedure is:

```text
OpenRouter
      ↓
OmniRoute
      ↓
/v1/models
      ↓
identify free models
      ↓
basic test
      ↓
JSON test
      ↓
reliability test
      ↓
only then add to combo
```

OmniRoute's current documentation specifically treats OpenRouter as an API-key provider and supports its provider connection. ([GitHub][3])

---

# 12. Providers researched but NOT currently part of the production configuration

## OpenCode Free

We investigated it.

It was a no-auth/free option.

However, when tested through OmniRoute, the model selector did not expose a usable model and requests resulted in:

```text
[Error: Missing model]
```

Therefore it was not selected as the first production provider.

---

## Pollinations

We investigated it.

Problems encountered included:

```text
401
```

through OmniRoute and Cloudflare-related access problems when trying direct access.

Therefore it was not selected for our production pools.

---

## LongCat

We investigated LongCat.

It appeared to provide signup/token credits, but this was not treated as a dependable recurring free provider.

Therefore it was not included in the production pools.

---

## Mistral

Mistral's API-key provider was found and configured during exploration.

However, the account showed that API-key activation required an upgrade.

Therefore:

```text
DO NOT use Mistral as a free provider
```

unless the account situation changes.

---

## xKiro

xKiro was researched as a potential free provider.

It was **not** made part of the current production fallback chain.

This is intentional. A provider should first be verified for:

* API access;
* terms;
* quota;
* reliability;
* model availability;
* compatibility.

The research itself emphasizes that "free" discovery metadata does not necessarily mean unlimited or recurring free API access. ([GitHub][4])

---

# 13. Providers you may add next

You mentioned these credentials:

```text
GEMINI_API_KEY
OPEN_ROUTER_API_KEY
Cerebras_API_ey
AGENT_ROUTER_API_KEY
```

These should be treated as **planned/additional credentials**, not as already verified production providers.

### Google Gemini

OmniRoute supports Gemini/API-key provider connections. ([GitHub][5])

Potential environment variable:

```text
GEMINI_API_KEY
```

Before adding it to production, verify:

1. API key works.
2. API access is enabled.
3. Current free quota.
4. Which models are available.
5. Which models OmniRoute exposes.
6. Whether the quota is recurring/free versus promotional.
7. Whether the model supports the API features required by the n8n task.

---

### OpenRouter

The user currently has this connected.

Potential variable name:

```text
OPEN_ROUTER_API_KEY
```

But this spelling should be verified against the actual `.env`.

Do not automatically change it to:

```text
OPENROUTER_API_KEY
```

unless the actual configuration uses that name.

---

### Cerebras

Potential variable:

```text
Cerebras_API_ey
```

This appears to contain a typo in the name (`API_ey` rather than `API_Key`), so **do not rename or use it until the actual `.env` name is confirmed**.

The provider itself can be evaluated later.

---

### Agent Router

Potential variable:

```text
AGENT_ROUTER_API_KEY
```

Again, this is a proposed credential, not a provider we have yet validated in the current setup.

---

# 14. How we test providers

We deliberately did not add models simply because a website says "free."

The testing process is:

### Test 1 — model discovery

```bash
curl http://127.0.0.1:20128/v1/models
```

or filtered with:

```bash
jq
```

---

### Test 2 — basic completion

Example:

```bash
curl -s \
  http://127.0.0.1:20128/v1/chat/completions \
  -H "Authorization: Bearer $OMNIROTER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "MODEL_ID",
    "messages": [
      {
        "role": "user",
        "content": "Reply with exactly: TEST OK"
      }
    ],
    "max_tokens": 20
  }'
```

Expected:

```text
HTTP 200
```

and a valid assistant response.

---

### Test 3 — strict JSON

We send a prompt requiring valid JSON.

For example:

```json
{
  "result": "PASS",
  "value": 4
}
```

The purpose is to check whether a model can reliably perform the structured output required by n8n.

---

### Test 4 — repeated reliability

We run the model repeatedly.

Current benchmark standard used:

```text
5 runs
```

We record:

* successes;
* failures;
* JSON validity;
* latency;
* error types.

---

### Test 5 — production suitability

Only after the above tests do we decide whether a model belongs in:

```text
job-matching-pool
```

or:

```text
lightweight-pool
```

or:

```text
emergency-fallback-pool
```

The original research explicitly recommends this sequence of discovery → testing → quality testing → combo placement → production monitoring.

---

# 15. Our reusable model test bench

We created:

```text
~/n8n/test-omniroute-models.js
```

Node version:

```text
v22.23.2
```

The script:

1. loads `.env`;
2. discovers OmniRoute `/v1/models`;
3. groups models by provider;
4. skips obvious non-chat models;
5. runs basic chat tests;
6. runs strict JSON tests;
7. performs five-run reliability testing;
8. measures latency;
9. saves JSON reports.

Reports are saved as:

```text
omniroute-<provider>-report-<timestamp>.json
```

This script is one of the most important troubleshooting assets in the setup.

---

# 16. The three production combos

We created three OmniRoute Priority combos.

---

## Combo 1 — `job-matching-pool`

Purpose:

```text
Job Matching
Job Matching Reviewer
Cover Letter Reviewer
other reasoning-heavy but non-generation tasks
```

Current order:

```text
1. nvidia/nvidia/nemotron-3-ultra-550b-a55b
2. groq/openai/gpt-oss-120b
3. groq/openai/gpt-oss-20b
4. emergency-fallback-pool
```

Strategy:

```text
Priority
```

Priority means:

```text
Try #1
  ↓ failure
Try #2
  ↓ failure
Try #3
  ↓ failure
Try emergency-fallback-pool
```

OmniRoute documents Priority as trying the first target and falling back on error. ([GitHub][2])

---

# 17. Emergency fallback pool

The emergency pool is:

```text
emergency-fallback-pool
```

Current order:

```text
1. nvidia/nvidia/nemotron-3-super-120b-a12b
2. groq/openai/gpt-oss-20b
3. nvidia/nvidia/nemotron-3.5-lightning-30b-a3b
```

This pool is nested inside:

```text
job-matching-pool
```

So the architecture is:

```text
job-matching-pool
│
├── Nemotron Ultra
├── GPT-OSS 120B
├── GPT-OSS 20B
│
└── emergency-fallback-pool
    │
    ├── Nemotron Super
    ├── GPT-OSS 20B
    └── Nemotron Lightning
```

This nested combo configuration was successfully tested.

The test actually showed all six targets executing successfully, including:

```text
Nemotron Super
GPT-OSS 20B
Nemotron Lightning
```

Therefore the nested combo reference is valid.

OmniRoute supports named combos and fallback chains, including combo references/routing structures. ([GitHub][6])

---

# 18. `lightweight-pool`

Purpose:

```text
Job normalization
Metadata extraction
Classification
Summarization
Formatting
Other lower-risk structured transformations
```

Current verified members:

```text
groq/qwen/qwen3.8-27b
nvidia/nvidia/nemotron-3.5-lightning-30b-a3b
```

We tested:

```text
nvidia/google/gemma-4-31b-it
```

but it timed out in the lightweight-pool test and also timed out in a direct terminal test.

Therefore:

```text
DO NOT put Gemma 4 in lightweight-pool
```

at the moment.

---

# 19. Why we keep Resume Builder and Cover Letter Builder on OpenAI

This is a deliberate architecture decision.

The workflow has different quality requirements.

The current plan is:

```text
Job Matching
    ↓
OmniRoute free pool
```

but:

```text
Resume Builder
    ↓
OpenAI
```

and:

```text
Cover Letter Builder
    ↓
OpenAI
```

The research recommended keeping those higher-value generation tasks on OpenAI while moving lower-cost/routing-suitable tasks to free pools.

Therefore another AI **must not automatically migrate every OpenAI node to OmniRoute**.

---

# 20. n8n connection

The n8n connection uses an OpenAI-compatible credential.

The important configuration is:

```text
Credential:
omniRoute
```

and:

```text
Model:
job-matching-pool
```

The Job Matching node is configured with:

```text
Use Responses API:
OFF
```

Why?

Because our successful terminal validation used:

```text
/v1/chat/completions
```

and OmniRoute exposes the OpenAI-compatible Chat Completions endpoint. ([GitHub][1])

So for the current Job Matching node:

```text
Credential = omniRoute
Model = job-matching-pool
Responses API = OFF
```

Do not change that unless there is a specific reason to move the workflow to the Responses API.

---

# 21. What n8n actually knows about providers

This is an important architectural advantage.

n8n does **not** need to know:

```text
NVIDIA API
Groq API
OpenRouter API
Gemini API
Cerebras API
etc.
```

Instead n8n knows:

```text
OmniRoute
```

and:

```text
job-matching-pool
```

So:

```text
n8n
 ↓
job-matching-pool
 ↓
OmniRoute
 ↓
provider selection/fallback
```

This means we can change the providers without rebuilding the n8n workflow.

---

# 22. Current successful Job Matching test

The production combo test showed:

```text
nvidia/nvidia/nemotron-3-ultra-550b-a55b
    2358 ms
    OK

groq/openai/gpt-oss-120b
    493 ms
    OK

groq/openai/gpt-oss-20b
    294 ms
    OK

nvidia/nvidia/nemotron-3-super-120b-a12b
    1076 ms
    OK

groq/openai/gpt-oss-20b
    285 ms
    OK

nvidia/nvidia/nemotron-3.5-lightning-30b-a3b
    8045 ms
    OK
```

The first three are the normal Job Matching pool.

The last three demonstrate that the nested emergency pool can also resolve and execute.

---

# 23. What constitutes a provider failure

This distinction is extremely important.

A provider failure can include:

```text
429
500
502
503
504
timeout
upstream unavailable
resource exhaustion
```

Those are the kinds of failures where routing fallback can be useful.

But:

```text
HTTP 200
```

with:

```text
bad JSON
missing fields
wrong structure
hallucinated fields
```

is a different problem.

The provider technically succeeded.

In that situation:

```text
OmniRoute
```

may not automatically know that the output is bad.

The n8n workflow needs validation.

This is why our Job Agent should have:

```text
LLM
 ↓
JSON/schema validation
 ↓
accept
```

or:

```text
LLM
 ↓
validation failure
 ↓
retry/recovery path
```

rather than assuming every HTTP 200 response is logically correct.

---

# 24. Current architecture diagram

The complete current design is:

```text
                         ┌─────────────────────┐
                         │       n8n           │
                         │                     │
                         │ Job Matching        │
                         │ Normalization       │
                         │ Classification      │
                         │ Reviewers           │
                         │ Resume Builder      │
                         │ Cover Letter Builder│
                         └─────────┬───────────┘
                                   │
                         OpenAI-compatible API
                                   │
                                   ▼
                     ┌──────────────────────────┐
                     │       OmniRoute           │
                     │                           │
                     │ Docker container          │
                     │ Port 20128                │
                     │ Persistent /app/data      │
                     │ API key authentication    │
                     │ Provider routing          │
                     │ Priority fallback         │
                     │ Combo references          │
                     └────────────┬──────────────┘
                                  │
             ┌────────────────────┼─────────────────────┐
             │                    │                     │
             ▼                    ▼                     ▼
        NVIDIA NIM              Groq               OpenRouter
        ACTIVE                  ACTIVE              ACTIVE
             │                    │                     │
             ▼                    ▼                     ▼
       Free models          Free-tier models       Free models
```

And eventually:

```text
             ┌───────────────┐
             │ Gemini        │
             │ Cerebras      │
             │ Agent Router  │
             │ etc.          │
             └───────┬───────┘
                     │
                     ▼
                 OmniRoute
```

---

# 25. Custom/public OmniRoute domain

This needs to be documented carefully.

### What is verified now

The working OmniRoute address is:

```text
http://127.0.0.1:20128
```

and:

```text
http://127.0.0.1:20128/v1
```

### What is NOT verified from our current setup

I do not have evidence that we have already configured:

```text
https://your-custom-domain.example
```

through:

* DNS;
* reverse proxy;
* TLS certificate;
* Cloudflare;
* Nginx;
* Caddy;
* Traefik;
* another public ingress layer.

Therefore another AI should **not assume a public OmniRoute domain is already configured**.

If you have since added one, the architecture becomes:

```text
Internet / n8n client
        │
        ▼
https://omniroute.yourdomain.example
        │
        ▼
Reverse proxy / TLS
        │
        ▼
127.0.0.1:20128
        │
        ▼
OmniRoute Docker
```

The internal API remains conceptually:

```text
/v1/chat/completions
/v1/models
```

OmniRoute is designed to expose an OpenAI-compatible API. ([GitHub][1])

---

# 26. If troubleshooting the custom domain

Check in this order:

### DNS

```bash
dig +short your-domain.example
```

### HTTPS

```bash
curl -I https://your-domain.example
```

### OmniRoute locally

```bash
curl -I http://127.0.0.1:20128
```

### Docker

```bash
docker ps
```

### Compose

```bash
docker compose -f ~/n8n/compose.yaml ps
```

### Logs

```bash
docker logs --tail 200 omniroute
```

### n8n logs

```bash
docker logs --tail 200 n8n
```

### Model catalog

```bash
curl -s http://127.0.0.1:20128/v1/models | jq .
```

The goal is to determine whether the failure is:

```text
DNS
 ↓
TLS
 ↓
reverse proxy
 ↓
Docker
 ↓
OmniRoute
 ↓
provider
 ↓
model
 ↓
n8n
```

rather than randomly changing configuration.

---

# 27. Important Docker troubleshooting commands

From:

```bash
cd ~/n8n
```

Check containers:

```bash
docker compose ps
```

Check configuration:

```bash
docker compose config
```

Restart only OmniRoute:

```bash
docker compose restart omniroute
```

View OmniRoute logs:

```bash
docker logs -f omniroute
```

View last 200 lines:

```bash
docker logs --tail 200 omniroute
```

Restart entire stack:

```bash
docker compose up -d
```

Check volume:

```bash
docker volume ls | grep omniroute
```

Do **not** run:

```bash
docker compose down -v
```

unless you intentionally want to remove the Docker volumes and understand the consequences.

---

# 28. Provider troubleshooting workflow

If a model suddenly stops working:

### Step 1

Check that the provider connection is enabled.

### Step 2

Check:

```text
Dashboard → Providers
```

### Step 3

Check the model exists:

```bash
curl -s \
  http://127.0.0.1:20128/v1/models \
  | jq -r '.data[].id' \
  | grep 'provider-name'
```

### Step 4

Test the exact model directly.

### Step 5

Determine whether the failure is:

```text
401 → authentication
403 → permissions/account
404 → model/route unavailable
410 → upstream/model retired or unavailable
429 → quota/rate limit
5xx → provider/upstream problem
timeout → latency/capacity/network
200 + bad JSON → model-output problem
```

### Step 6

Only then change the combo.

---

# 29. How we add a new free model

This is the procedure another AI should follow.

```text
1. Discover provider
        ↓
2. Confirm API access
        ↓
3. Confirm free status/quota
        ↓
4. Connect provider to OmniRoute
        ↓
5. Check /v1/models
        ↓
6. Select candidate model
        ↓
7. Basic chat test
        ↓
8. JSON test
        ↓
9. 5× reliability test
        ↓
10. Determine intended task
        ↓
11. Add to appropriate combo
        ↓
12. Test combo
        ↓
13. Monitor
```

The OmniRoute documentation itself recommends connecting multiple providers for fallback and cost/speed/quality optimization. ([GitHub][5])

---

# 30. Current combo allocation

| Task                      | Current routing     |
| ------------------------- | ------------------- |
| Job Matching              | `job-matching-pool` |
| Job Matching Reviewer     | `job-matching-pool` |
| Cover Letter Reviewer     | `job-matching-pool` |
| Job Normalization         | `lightweight-pool`  |
| Metadata Extraction       | `lightweight-pool`  |
| Classification            | `lightweight-pool`  |
| Lightweight summarization | `lightweight-pool`  |
| Resume Builder            | **OpenAI**          |
| Cover Letter Builder      | **OpenAI**          |

The original research similarly separates Job Matching/review work from lightweight extraction/classification and keeps high-value generation on OpenAI.

---

# 31. Planned OpenRouter investigation

The next task is specifically:

```text
OpenRouter
   ↓
OmniRoute
   ↓
discover :free models
   ↓
test actual models
   ↓
select useful candidates
```

The terminal discovery command is:

```bash
cd ~/n8n

set -a
source .env
set +a

curl -s \
  -H "Authorization: Bearer $OMNIROTER_API_KEY" \
  http://127.0.0.1:20128/v1/models \
  | jq -r '.data[].id | select(startswith("openrouter/"))' \
  | sort
```

Then specifically:

```bash
curl -s \
  -H "Authorization: Bearer $OMNIROTER_API_KEY" \
  http://127.0.0.1:20128/v1/models \
  | jq -r '.data[].id | select(startswith("openrouter/")) | select(contains(":free"))' \
  | sort
```

**Do not paste any API key into the chat.**

Only paste the resulting model IDs.

---

# 32. Future provider expansion

The intended future architecture is:

```text
                    OmniRoute
                       │
     ┌─────────────────┼───────────────────┐
     │                 │                   │
   NVIDIA             Groq             OpenRouter
     │                 │                   │
     └─────────────────┼───────────────────┘
                       │
                Future providers
                       │
            ┌──────────┼──────────┐
            ▼          ▼          ▼
          Gemini    Cerebras   Agent Router
```

The purpose is not to collect providers just for the sake of having many.

Each additional provider should provide one or more of:

* independent quota;
* useful model capability;
* speed;
* reliability;
* structured-output support;
* geographic/provider diversity;
* emergency fallback.

OmniRoute's current documentation explicitly describes multi-provider usage as a way to provide automatic fallback and optimize cost, speed and quality. ([GitHub][5])

---

# 33. The most important troubleshooting rule

If another AI takes over this project, tell it:

> **Do not immediately change n8n, Docker networking, or the production combos when a model fails. First determine whether the failure is caused by n8n, OmniRoute, authentication, the provider, the model, quota/rate limiting, or malformed output.**

The architecture deliberately separates these layers:

```text
n8n
 ↓
OmniRoute API
 ↓
Combo
 ↓
Provider connection
 ↓
Model
 ↓
Provider output
 ↓
n8n validation
```

A failure at one layer does not necessarily mean the other layers are wrong.

---

# 34. Current state — short version for another AI

If you want to give another AI only the essential handoff, give it this:

```text
I run n8n and OmniRoute in Docker on Linux.

Working directory:
~/n8n

Compose:
~/n8n/compose.yaml

Current Docker services:
- n8n
- omniroute

Both currently use:
network_mode: host

OmniRoute:
image: diegosouzapw/omniroute:latest
container: omniroute
port: 20128
data volume: omniroute_data:/app/data

n8n:
image: docker.n8n.io/n8nio/n8n:latest
container: n8n
data volume: n8n_data:/home/node/.n8n

OmniRoute local API:
http://127.0.0.1:20128/v1

Existing OmniRoute API-key environment variable:
OMNIROTER_API_KEY
Do not ask me for its value.

n8n connects to OmniRoute using an OpenAI-compatible credential called:
omniRoute

Job Matching n8n model:
job-matching-pool

Job Matching:
Use Responses API = OFF

Current production providers:
1. NVIDIA NIM
2. Groq
3. OpenRouter (recently added and connected)

Verified NVIDIA models:
- nvidia/nvidia/nemotron-3-ultra-550b-a55b
- nvidia/nvidia/nemotron-3-super-120b-a12b
- nvidia/nvidia/nemotron-3.5-lightning-30b-a3b
- nvidia/google/gemma-4-31b-it
- nvidia/google/diffusiongemma-26b-a4b-it
- nvidia/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning

Verified Groq models:
- groq/openai/gpt-oss-120b
- groq/openai/gpt-oss-20b
- groq/qwen/qwen3.8-27b

Groq llama-3.3-70b-versatile failed with 404 and should not be used.

Combos:

job-matching-pool:
1. nvidia/nvidia/nemotron-3-ultra-550b-a55b
2. groq/openai/gpt-oss-120b
3. groq/openai/gpt-oss-20b
4. emergency-fallback-pool

Strategy:
Priority

emergency-fallback-pool:
1. nvidia/nvidia/nemotron-3-super-120b-a12b
2. groq/openai/gpt-oss-20b
3. nvidia/nvidia/nemotron-3.5-lightning-30b-a3b

lightweight-pool:
1. groq/qwen/qwen3.8-27b
2. nvidia/nvidia/nemotron-3.5-lightning-30b-a3b

Gemma 4 timed out in lightweight-pool and should currently not be used there.

The nested emergency fallback was successfully tested. The test traversed:
Nemotron Ultra → GPT-OSS 120B → GPT-OSS 20B → emergency pool → Nemotron Super → GPT-OSS 20B → Nemotron Lightning

Resume Builder and Cover Letter Builder intentionally remain on OpenAI paid/high-quality models.

Do not migrate every OpenAI node to OmniRoute.

Providers investigated but not selected:
- OpenCode Free: missing model
- Pollinations: authentication/Cloudflare problems
- LongCat: signup-credit situation, not treated as dependable recurring free pool
- Mistral: account required upgrade for API activation
- xKiro: researched but not currently production
- NVIDIA DeepSeek models listed above had upstream 410s
- NVIDIA Kimi K3 timed out

Future credentials/providers I may add:
GEMINI_API_KEY
OPEN_ROUTER_API_KEY
Cerebras_API_ey
AGENT_ROUTER_API_KEY

These are not all verified/connected yet. Check actual .env variable names before changing them.

Never ask me to paste secrets.

For any new provider/model:
1. verify provider/API access
2. verify free tier/quota
3. check OmniRoute /v1/models
4. basic chat test
5. strict JSON test
6. 5-run reliability test
7. evaluate latency
8. add to appropriate combo
9. test combo
10. monitor

Important:
HTTP provider failures such as 429/5xx/timeout are different from HTTP 200 with malformed JSON. OmniRoute handles provider routing/fallback; n8n validation must handle logically bad model output.

Current OpenRouter task:
discover actual OpenRouter :free models exposed by OmniRoute and test them before adding them to any combo.
```

That is the **canonical state I would use for future troubleshooting**. The most important correction for a future AI is that the **currently verified internal endpoint is `127.0.0.1:20128`**; if you have since put a custom public domain/reverse proxy in front of it, that should be treated as an additional layer rather than assuming it was part of the original Docker configuration.
