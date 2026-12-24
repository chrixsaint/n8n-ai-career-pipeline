### The one thing to remember

Your system has **three separate layers**:

```text
AI Career Agent
    ↓
collects/refreshes jobs

n8n
    ↓
decides which jobs need processing

OmniRoute
    ↓
routes the LLM requests to the configured providers
```
##### Daily workflow starts here
=================================

1. Docker
   cd ~/n8n
   docker compose up -d
   docker compose ps

   cd ~/n8n
   docker compose restart phd-collectorííí
   docker compose build phd-collector
   docker compose up -d phd-collector
   docker compose up -d
   docker compose ps
   docker start jobspy-api
   docker ps

2. Verify OmniRoute
   curl -I http://127.0.0.1:20128

   ### Open ominiRoute on my browser
   http://127.0.0.1:20128/home


3. Load OmniRoute key
   set -a
   source .env
   set +a

4. Verify OmniRoute API
   curl -s \
     -H "Authorization: Bearer $OMNIROTER_API_KEY" \
     http://127.0.0.1:20128/v1/models \
     | python3 -c 'import sys,json; d=json.load(sys.stdin); print("OMNIROUTE MODELS:", len(d.get("data", [])))'

5. Verify JobSpy
   docker ps

   If missing:
   docker start jobspy-api
   docker ps

6. Start FastAPI
   cd ~/Projects/ai-career-agent
   PYTHONPATH=. uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

   KEEP THIS TERMINAL RUNNING.

7. Refresh jobs
   Open another terminal:

   cd ~/Projects/ai-career-agent
   PYTHONPATH=. uv run python -m app.cli.refresh

8. Check jobs
   curl -s "http://127.0.0.1:8000/api/v1/jobs/new?hours=24" \
   | python3 -c "import sys,json; x=json.load(sys.stdin); print('NEW JOBS:', len(x))"

9. Open n8n
   http://localhost:5678

10. Run:
    Job Agent

11. Check:
    n8n execution
    Job Matching
    documents
    Telegram

12. DO NOT:
    clear Seen Memory
    clear Google Sheets
    recreate OmniRoute
    change providers
    change combos
    change OpenAI Resume Builder
    change OpenAI Cover Letter Builder
Yes. Now that we have confirmed the terminal can authenticate to OmniRoute and that the Groq models are visible, let's make this the **actual day-to-day operating checklist**.

This is intentionally **not a technical report**. It is the checklist you can save and follow months from now.

##### Daily workflow ends here=================================




# AI Career Agent — Daily Operating Routine

> **Use this sequence every day.**
>
> You do not need to reconfigure OmniRoute, providers, Docker, pools, or n8n every day. Those are already configured.
>
> The daily job is simply: **start → refresh jobs → verify jobs → verify Docker services → verify OmniRoute → run Job Agent → check result.**

---

# 0. Start with Docker

Open **Terminal 1**.

```bash
cd ~/n8n
```

Start everything:

```bash
docker compose up -d
```

Check:

```bash
docker compose ps
```

You want the Docker services running, especially:

```text
n8n
omniroute
```

Then:

```bash
docker ps
```

---

# 1. Verify OmniRoute

Still in Terminal 1:

```bash
curl -I http://127.0.0.1:20128
```

You should get a response/redirect from OmniRoute.

Then verify the authenticated API:

```bash
set -a
source .env
set +a
```

Check that the key exists without displaying it:

```bash
if [ -n "$OMNIROTER_API_KEY" ]; then
  echo "OmniRoute API key: LOADED"
else
  echo "OmniRoute API key: NOT LOADED"
fi
```

You want:

```text
OmniRoute API key: LOADED
```

Then check that OmniRoute can see models:

```bash
curl -s \
  -H "Authorization: Bearer $OMNIROTER_API_KEY" \
  http://127.0.0.1:20128/v1/models \
  | python3 -c 'import sys,json; d=json.load(sys.stdin); print("OMNIROUTE MODELS:", len(d.get("data", [])))'
```

You should get a model count greater than zero.

**You do NOT need to list all models every day.**

---

# 2. Verify JobSpy

Still in Terminal 1:

```bash
docker ps
```

Make sure:

```text
jobspy-api
```

is running.

If it is not:

```bash
docker start jobspy-api
```

Then:

```bash
docker ps
```

---

# 3. Start the AI Career Agent FastAPI

Open **Terminal 2**.

```bash
cd ~/Projects/ai-career-agent
```

Start FastAPI:

```bash
PYTHONPATH=. uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```


Run:

```bash
PYTHONPATH=. uv run python -m app.cli.refresh
```
PYTHONPATH=. uv run python -m app.cli.jobs --location "bucuresti" --posted-within 1d --limit 20 --sort newest

### Important

**Leave this terminal running.**

Do not close it while you are using the AI Career Agent.

Your FastAPI service is now:

```text
http://127.0.0.1:8000
```

---

# 4. Verify FastAPI

Open **Terminal 3**.

Run:

```bash
curl -s http://127.0.0.1:8000/api/v1/jobs/new?hours=24
```

You don't need to inspect the entire response.

Instead run:

```bash
curl -s "http://127.0.0.1:8000/api/v1/jobs/new?hours=24" \
| python3 -c "import sys,json; x=json.load(sys.stdin); print('NEW JOBS:', len(x))"
```

You should get something like:

```text
NEW JOBS: 752
```

The number will naturally change from day to day.

**Do not interpret this as 752 jobs that you personally need to process.**

It means the AI Career Agent endpoint currently has that many jobs acquired within the requested 24-hour window.

Your n8n pipeline still applies:

```text
Eligibility
↓
Freshness
↓
Seen Memory
↓
LLM matching
```

---

# 5. Refresh the AI Career Agent jobs

Still in **Terminal 3**:

```bash
cd ~/Projects/ai-career-agent
```

Run:

```bash
PYTHONPATH=. uv run python -m app.cli.refresh
```

Wait for the refresh to finish.

This is the step that collects the latest jobs into the AI Career Agent database.

---

# 6. Check the newly acquired jobs again

After the refresh:

```bash
curl -s "http://127.0.0.1:8000/api/v1/jobs/new?hours=24" \
| python3 -c "import sys,json; x=json.load(sys.stdin); print('NEW JOBS:', len(x))"
```

---

# 7. Check today's jobs

If you want the exact **calendar-day** count for Europe/Bucharest:

```bash
curl -s "http://127.0.0.1:8000/api/v1/jobs/new?hours=24" \
| python3 -c "import sys,json; from datetime import datetime; from zoneinfo import ZoneInfo; x=json.load(sys.stdin); tz=ZoneInfo('Europe/Bucharest'); today=datetime.now(tz).date(); y=[j for j in x if j.get('created_at') and datetime.fromisoformat(j['created_at'].replace('Z','+00:00')).astimezone(tz).date()==today]; print('24H:',len(x)); print('TODAY:',len(y))"
```

You will get:

```text
24H: ...
TODAY: ...
```

---

# 8. Check Docker one more time before running n8n

Go back to **Terminal 1**:

```bash
cd ~/n8n
docker compose ps
```

You want:

```text
n8n          running
omniroute    running
```

And:

```bash
docker ps
```

should show your required containers, including JobSpy.

---

# 9. Open n8n

Open your browser:

```text
http://localhost:5678
```

---

# 10. Run the Job Agent workflow

In n8n:

```text
Job Agent
```

Run the existing workflow.

**Do not manually clear the Google Sheet.**

**Do not delete Seen Memory.**

The workflow itself decides which jobs need processing.

---

# 11. Understand what happens inside Job Agent

The daily workflow is:

```text
LinkedIn
Indeed
EURES
eJobs
Hipo
        +
AI Career Agent
        ↓
Normalization
        ↓
Eligibility filtering
        ↓
Freshness filtering
        ↓
Seen Memory
        ↓
ONLY jobs that need processing
        ↓
55+ LLM matching gate
        ↓
CV / Cover Letter
        ↓
Documents
        ↓
Telegram
```

The important part is that **the 752-type number is not the number of applications you will receive.**

The filters determine what actually reaches the expensive/important processing stages.

---

# 12. How the LLM part now works

You do **not** need to manually choose a provider each day.

For Job Matching:

```text
n8n
 ↓
omniRoute
 ↓
job-matching-pool
```

Then OmniRoute handles:

```text
Nemotron Ultra
 ↓
GPT-OSS 120B
 ↓
GPT-OSS 20B
 ↓
emergency-fallback-pool
```

The emergency pool handles:

```text
Nemotron Super
 ↓
GPT-OSS 20B
 ↓
Nemotron Lightning
```

So if a free provider has a temporary:

```text
429
500
502
503
504
timeout
```

OmniRoute can move through the configured fallback chain.

---

# 13. Resume Builder and Cover Letter Builder

These remain on:

```text
OpenAI
```

Do **not** change them to OmniRoute just because OmniRoute is available.

Your architecture intentionally separates:

```text
Job Matching / suitable reviewers
        ↓
OmniRoute free pools
```

from:

```text
Resume Builder
        ↓
OpenAI

Cover Letter Builder
        ↓
OpenAI
```

---

# 14. After the Job Agent finishes

Check the n8n execution.

You want to make sure:

```text
workflow completed
```

and that there aren't unexpected errors.

Pay particular attention to:

```text
Job Matching
```

because that is the stage currently using:

```text
job-matching-pool
```

If it succeeds, you normally don't need to do anything else with OmniRoute.

---

# 15. Check Telegram

If the workflow is supposed to notify you through Telegram, check the expected notification/result.

Your normal flow is:

```text
Jobs
 ↓
filters
 ↓
matching
 ↓
documents
 ↓
Telegram
```

---

# 16. What you DO NOT do every day

Do **not** do these things as part of the normal daily routine:

```text
❌ Recreate OmniRoute
❌ Re-add NVIDIA
❌ Re-add Groq
❌ Re-add OpenRouter
❌ Recreate combos
❌ Delete Seen Memory
❌ Clear Google Sheets
❌ Re-enter API keys
❌ Change the Job Matching model
❌ Change Resume Builder
❌ Change Cover Letter Builder
❌ Reinstall Docker
❌ Rebuild containers
❌ Test every model manually
```

Those are **maintenance/troubleshooting activities**, not daily activities.

---

# 17. If something fails

Don't start changing things randomly.

Use this quick decision tree.

### Docker problem

```bash
cd ~/n8n
docker compose ps
```

Then:

```bash
docker logs --tail 100 omniroute
```

or:

```bash
docker logs --tail 100 n8n
```

---

### OmniRoute problem

```bash
curl -I http://127.0.0.1:20128
```

Then:

```bash
cd ~/n8n

set -a
source .env
set +a

curl -s \
  -H "Authorization: Bearer $OMNIROTER_API_KEY" \
  http://127.0.0.1:20128/v1/models \
  | python3 -c 'import sys,json; d=json.load(sys.stdin); print("MODELS:", len(d.get("data", [])))'
```

If this works, OmniRoute itself is reachable and authenticated.

---

### FastAPI problem

```bash
curl -s http://127.0.0.1:8000/api/v1/jobs/new?hours=24
```

If that fails, check the FastAPI terminal.

---

### JobSpy problem

```bash
docker ps
```

If `jobspy-api` isn't running:

```bash
docker start jobspy-api
```

---

### n8n problem

Check:

```text
http://localhost:5678
```

and:

```bash
docker logs --tail 100 n8n
```

---

# 18. Only investigate providers when there is an actual problem

You now have:

```text
NVIDIA NIM
Groq
OpenRouter
```

connected to OmniRoute.

You **do not need to test all providers every morning**.

Only investigate them if:

* Job Matching starts failing;
* a provider reports repeated errors;
* a model disappears;
* a quota is exhausted;
* output quality becomes problematic;
* you are intentionally adding a new provider/model.

---

# 19. Weekly maintenance

Once a week, you can check:

```bash
cd ~/n8n
docker compose ps
```

Then:

```bash
docker logs --tail 100 omniroute
```

And look at the OmniRoute dashboard for provider health/usage.

You can also check whether new provider/model options have appeared.

---

# 20. When adding a new free model

This is **not daily**.

Use:

```text
Discover
 ↓
Connect
 ↓
/v1/models
 ↓
Basic test
 ↓
JSON test
 ↓
5× reliability
 ↓
Add to combo
 ↓
Test combo
```

For example, with your newly connected OpenRouter:

```text
OpenRouter
 ↓
find :free models
 ↓
test actual models
 ↓
only then
 ↓
add useful model to a combo
```
