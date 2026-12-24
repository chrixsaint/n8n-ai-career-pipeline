# AI Job & PhD Application Agent

**A self-hosted automation system that finds job and funded-PhD openings every day, decides which ones are a real fit, and drafts tailored application documents for me to review.**

> **Start here.** This is the main repository of the AI Job & PhD Application Agent, a personal project I built and use daily.
> It holds the n8n workflow setup, two Python services I wrote, and the Docker setup that runs it all.
> Two companion repositories belong to the same system: [ai-career-agent](https://github.com/chrixsaint/ai-career-agent) (a Python service that collects and classifies jobs) and [llm-automation-engine](https://github.com/chrixsaint/llm-automation-engine) (version 1, kept for history).
> The system drafts documents only. I review everything, and nothing is ever submitted automatically.

---

## In plain terms

Applying for jobs and PhD positions by hand means checking a dozen websites daily, reading hundreds of postings, and rewriting a CV and cover letter for every one. This project does that work automatically:

1. **Collects** new openings every day from 6 job sites across 8 countries: LinkedIn, Indeed, EURES, eJobs, Hipo and EURAXESS (the EU's official portal for research and PhD positions). A companion service, the AI Career Agent, adds more jobs.
2. **Cleans and de-duplicates** them into one consistent format, so the same job posted on two sites is handled only once.
3. **Filters** out anything that is ineligible, out of date, or has already been reviewed.
4. **Scores each remaining opening with an AI model** against the candidate's profile. Only positions scoring **55 or more out of 100** move on.
5. **Writes a tailored CV and cover letter** (and for PhD positions, a research statement) into Google Docs.
6. **Sends a Telegram notification** with the results.

The result is a short daily list of strong matches with application documents already drafted, instead of hours of manual searching. I review every draft myself. Nothing is submitted automatically.

## The system at a glance

```mermaid
flowchart TD
    subgraph SRC["Job sources"]
        LI["LinkedIn · Indeed"]
        EX["EURAXESS (PhD positions)"]
        DIRECT["EURES · eJobs · Hipo"]
    end

    LI --> JS["JobSpy service<br/>(my FastAPI wrapper)"]
    EX --> PC["PhD Collector<br/>(my FastAPI service)"]
    DIRECT --> N8N
    ACA["AI Career Agent<br/>(my companion service)"] --> N8N

    JS --> N8N["n8n workflow 'Job Agent'<br/>(my workflow, on n8n)"]
    PC --> N8N

    N8N --> F["Normalise → eligibility → freshness<br/>→ Seen Memory (Google Sheets)"]
    F --> OR["AI fit scoring via OmniRoute<br/>(55/100 threshold)"]
    OR --> OA["Drafting with OpenAI<br/>(CV, cover letter, research statement)"]
    OA --> GD["Google Docs / Drive"]
    GD --> TG["Telegram notification"]
    TG --> ME["I review every draft"]

    classDef mine fill:#d8f3dc,stroke:#2d6a4f,color:#081c15
    classDef third fill:#e9ecef,stroke:#6c757d,color:#212529
    class JS,PC,ACA,N8N,F mine
    class LI,EX,DIRECT,OR,OA,GD,TG third
```

Green boxes are code or workflow logic I wrote. Grey boxes are external sites and third-party tools I configured and connected.

### The repositories

| Repository | Role in the system | Status |
|---|---|---|
| [n8n-ai-career-pipeline](https://github.com/chrixsaint/n8n-ai-career-pipeline) | **Main repository, start here.** n8n setup, the PhD Collector and JobSpy services, the Docker Compose setup and the model test script. | Current, in daily use |
| [ai-career-agent](https://github.com/chrixsaint/ai-career-agent) | **Companion Python service.** Collects jobs from 8 public APIs and careers sites into PostgreSQL, classifies each posting with rule- and evidence-based checks, and validates generated documents. | Current |
| [llm-automation-engine](https://github.com/chrixsaint/llm-automation-engine) | **Version 1** of the n8n pipeline: n8n Cloud, Apify scrapers, 5 sources. Replaced by this repository. | Superseded, kept for history |

## What I built and what I used

**I built:**
- the n8n workflow ("Job Agent") that runs the whole pipeline
- the PhD Collector, a FastAPI service that parses EURAXESS postings
- the JobSpy service, a small FastAPI wrapper for LinkedIn and Indeed searches
- the AI Career Agent, the companion Python service in its own repository
- the OmniRoute model pools and the model test script that decides which models join them
- the self-hosted Docker Compose setup and the runbooks

**I used and configured (not written by me):**
- [n8n](https://n8n.io), a workflow-automation tool
- [JobSpy](https://github.com/speedyapply/JobSpy), an open-source job-search library
- [OmniRoute](https://github.com/cheaper-inference/OmniRoute), a third-party gateway that routes AI requests between providers
- OpenAI, Google Sheets, Docs and Drive, and Telegram

## What this project demonstrates

| Skill area | How it shows up here |
|---|---|
| **Workflow automation** | A multi-stage n8n pipeline joining 6 job sites (LinkedIn, Indeed, EURAXESS, EURES, eJobs, Hipo) across 8 countries, plus a companion service (AI Career Agent), with Google Sheets, Google Docs, Google Drive, OpenAI and Telegram |
| **Backend development** | Two Python **FastAPI** microservices that turn job-board pages into clean, structured data |
| **Web scraping and data extraction** | A ~2,500-line EURAXESS parser that pulls deadlines, funding, eligibility, supervisor, required documents and more out of free-text postings |
| **AI / LLM engineering** | An LLM router with automatic fallback across several model providers, so one provider's outage or rate limit doesn't stop the pipeline |
| **DevOps** | Containerised with Docker Compose. Migrated from n8n Cloud to a self-hosted Ubuntu server |
| **Reliability engineering** | Retries with exponential backoff, rate-limit handling, request caching, concurrency limits, and "seen memory" so nothing is processed twice |
| **Testing** | Unit tests for the application-requirements enrichment logic |
| **Security awareness** | Secrets kept in environment variables, and n8n's SSRF protection deliberately configured |
| **Documentation** | Detailed runbooks for daily operations, the migration, and troubleshooting |

---

## How it works

```text
 ┌──────────────── JOB SOURCES ────────────────┐
 │ LinkedIn · Indeed      → JobSpy service     │
 │ EURAXESS (PhD)         → PhD Collector      │
 │ EURES · eJobs · Hipo   → n8n directly       │
 │ AI Career Agent        → companion service  │
 └──────────────────────┬──────────────────────┘
                        ▼
              n8n workflow ("Job Agent")
                        │
     Normalise → Eligibility filter → Freshness filter
                        │
           Seen Memory (Google Sheets) skips
           anything already processed
                        ▼
          AI fit scoring via OmniRoute
          (only jobs scoring 55+ continue)
                        ▼
      Tailored CV + cover letter (OpenAI)
      Research statement for PhD positions
                        ▼
          Google Docs / Drive  →  Telegram
```

### The components

**1. n8n — the orchestrator.**
n8n is a visual workflow-automation tool, similar to Zapier but self-hosted. It runs the full pipeline above: calling each source, merging results, applying filters, calling the AI models, and writing the documents.

**2. PhD Collector ([phd-collector/](phd-collector/)), a custom FastAPI service.**
EURAXESS has no convenient public API, so this service searches it and turns each posting into a structured record with **60+ fields**, including:
- application deadline, start date, contract type and duration, salary
- **funding status**, classified as fully funded, partially funded, self-funded, or unclear
- research fields, tasks, required skills, education and language requirements
- supervisor and contact details, and the application link or email
- **required application documents** (CV, motivation letter, research proposal, transcripts, references, and so on). Where the posting points to an external university page, the service follows the link (at most 2 pages) to find the real document list, and flags anything that needs a manual check (for example login walls or CAPTCHAs).

Searches are defined as reusable **profiles** in [search_profiles.json](phd-collector/config/search_profiles.json), such as *Funded Biomedical PhD* or *MSCA Biomedical PhD* (Marie Skłodowska-Curie Actions, the EU's flagship doctoral programme).

**3. JobSpy service ([jobspy/](jobspy/)), a small FastAPI wrapper.**
Gives n8n one HTTP endpoint for searching LinkedIn and Indeed, using the open-source [JobSpy](https://github.com/speedyapply/JobSpy) library. It works out the correct Indeed country from the search location automatically.

**4. OmniRoute, the LLM router.**
A third-party gateway, which I configured, that puts several AI providers (NVIDIA NIM, Groq and OpenRouter) behind one OpenAI-compatible endpoint. n8n sends each task to a named pool of models (`job-matching-pool`, `emergency-fallback-pool`, `lightweight-pool`) that fall back in priority order. If one model is rate-limited or down (errors 429, 5xx, or a timeout), the request moves to the next model. This keeps the daily run working on free-tier models. A model that answers with HTTP 200 but returns broken JSON is a different problem: n8n catches that with its own validation.

The model test script ([test-omniroute-models.js](test-omniroute-models.js)) lists the available models and gives each one a basic chat test, a strict-JSON test and 5 repeated reliability runs. It measures response time and saves a report. Only models that pass join a pool.

**5. OpenAI, for document writing.**
CV and cover-letter generation is kept on OpenAI on purpose, because writing quality matters most at that stage. Cheaper routed models are used only for the high-volume scoring step.

---

## Tech stack

`n8n` · `Python 3.12` · `FastAPI` · `httpx` (async) · `BeautifulSoup` · `Pydantic` · `JobSpy` · `Docker` / `Docker Compose` · `OmniRoute` · `OpenAI API` · `Google Sheets / Docs / Drive APIs` · `Telegram Bot API` · `Node.js` (model testing script) · `Ubuntu 22.04`

---

## Repository layout

```text
.
├── compose.yaml                    # Runs n8n, OmniRoute and the PhD Collector
├── phd-collector/                  # EURAXESS PhD-position collector (FastAPI)
│   ├── Dockerfile
│   ├── app/
│   │   ├── main.py                 # Search, parsing, normalisation, enrichment
│   │   └── test_application_enrichment.py
│   └── config/search_profiles.json # Saved PhD search profiles
├── jobspy/                         # LinkedIn / Indeed search service (FastAPI)
│   ├── Dockerfile
│   ├── app.py
│   └── requirements.txt
├── test-omniroute-models.js        # Checks which routed LLM models are responding
├── workflow.md                     # Daily operating routine (runbook)
├── docker.md                       # n8n Cloud → self-hosted migration report
└── detail-guide-4-troubleshooting.md  # OmniRoute setup and troubleshooting guide
```

---

## Running it

### Requirements
- Docker and Docker Compose
- API keys for the services you use (see below)
- A Google Cloud OAuth client for the Sheets, Docs and Drive integrations in n8n

### 1. Configure secrets
Copy the template and fill in your keys. `.env` is git-ignored and must never be committed.

```bash
cp .env.example .env
openssl rand -hex 32        # paste the output into OMNIROUTE_JWT_SECRET
```

The main variables:

```env
OMNIROTER_API_KEY=          # OmniRoute gateway key
OMNIROUTE_JWT_SECRET=       # Required by compose.yaml
OMNIROUTE_INITIAL_PASSWORD= # First OmniRoute dashboard login; change it after
NVIDIA_API_KEY=
Groq_API_Key=
OPEN_ROUTER_API_KEY=
GEMINI_API_KEY=
JOOBLE_API_KEY=
Deepl_API_Key=              # Title translation
DATABASE_URL=
```

### 2. Start the services

```bash
# n8n, OmniRoute and the PhD Collector
docker compose up -d
docker compose ps

# JobSpy service (runs separately)
docker build -t jobspy-api ./jobspy
docker run -d --name jobspy-api --network host jobspy-api
```

| Service | URL |
|---|---|
| n8n | http://localhost:5678 |
| OmniRoute dashboard | http://localhost:20128 |
| JobSpy API | http://localhost:8001 |
| PhD Collector API | http://localhost:8002 (interactive docs at `/docs`) |

### 3. Try the APIs

```bash
# PhD positions matching a saved profile
curl -X POST http://localhost:8002/search/profile/funded_biomedical_phd

# Custom PhD search
curl -X POST http://localhost:8002/search \
  -H "Content-Type: application/json" \
  -d '{"research_fields": ["Biomedical engineering"], "countries": [], "keywords": [], "max_results": 20}'

# LinkedIn + Indeed jobs from the last 24 hours
curl "http://localhost:8001/search?search_term=data%20analyst&location=Bucharest,%20Romania&hours_old=24"
```

### 4. Run the tests

```bash
cd phd-collector/app
python -m unittest test_application_enrichment.py
```

---

## PhD Collector API reference

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Service health check |
| `GET` | `/profiles` | List saved search profiles |
| `POST` | `/search` | Search EURAXESS by research field, country and keywords |
| `POST` | `/search/profile/{profile_id}` | Run a saved search profile |
| `GET` | `/job/{job_id}` | Fetch and parse a single EURAXESS posting |

---

## Design decisions

- **Self-hosted rather than n8n Cloud.** n8n Cloud's SSRF protection blocked calls to the locally running Python services. Running n8n on the same machine fixed this without exposing those services to the internet. The [migration report](docker.md) has the details.
- **Each AI model does the job it is suited to.** High-volume scoring uses free-tier models with fallbacks. The final application documents use a stronger paid model.
- **Polite scraping.** The PhD Collector waits between requests, retries with exponential backoff on rate limits, caps parallel external fetches at 4, and caches pages it has already fetched.
- **Missing information is marked, not guessed.** When required documents or funding cannot be confirmed, the record says so (for example `FUNDING_UNCLEAR`, `manual_review_required`).
- **Each opening is processed once.** A Seen Memory sheet keyed on a stable fingerprint per job means re-running the workflow never drafts documents for the same job twice.

---

## Engineering problems solved

**1. Moving off n8n Cloud.**
n8n Cloud's SSRF protection (a security feature that blocks calls to internal addresses) stopped the workflow from reaching my local Python services. I moved n8n to a self-hosted Ubuntu server with Docker Compose. SSRF protection stays on, with only localhost allowed. I learned to document a migration step by step, in a [migration report](docker.md) and [runbook](workflow.md), so it can be repeated.

**2. Records attached to the wrong job.**
After merging workflow branches, n8n could not tell which record belonged to which item ("Multiple matching items for item [0]"). A `.first()` call hid the error but could attach the wrong record when a run had several records. I replaced it with an explicit Merge node (combine by position) that reattaches each record's context before the tracker is updated. I learned that hiding an error is not the same as fixing it.

**3. One document link overwriting another.**
Two document branches wrote to the same Google Drive field (`webViewLink`), so one link overwrote the other. I gave each branch its own preparation step and its own URL field. I learned to give every branch's output its own clearly named field.

**4. AI provider outages.**
Free AI models are often rate-limited or briefly down, which used to stop a run. I set up fallback model pools in OmniRoute and chose the models with a test script that checks each one before it joins a pool. One provider failing no longer stops the pipeline.

---

## Status and honest limitations

- **In daily use** as a personal project, built and run by me alone.
- **Drafts only.** Every document is a draft for me to review. Nothing is submitted automatically.
- **No measured accuracy yet.** I have not measured how accurate the AI scoring is, so I make no accuracy claims.
- **No checkpointing.** A run that stops halfway can repeat AI stages on the next run.
- **Google sign-in expires.** When the Google access token expires, runs stop until I reconnect it.
- **Sources run one after another**, not in parallel, so a full run takes time.
- **Depends on job-site page structure.** If a site changes its pages, its collector needs updating.
- **Not done yet:** continuous integration (CI), cloud deployment, and a Docker setup for the AI Career Agent.

---

## Documentation

- [workflow.md](workflow.md): the daily operating routine and first-response steps when something fails
- [docker.md](docker.md): the full n8n Cloud → self-hosted Docker migration, including Google OAuth setup
- [detail-guide-4-troubleshooting.md](detail-guide-4-troubleshooting.md): OmniRoute provider setup, model pools and troubleshooting
