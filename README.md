# AI Job & PhD Application Agent

**A self-hosted automation system that finds job and funded-PhD openings every day, decides which ones are a real fit, and drafts tailored application documents automatically.**

---

## In plain terms

Applying for jobs and PhD positions by hand means checking a dozen websites daily, reading hundreds of postings, and rewriting a CV and cover letter for every one. This project does that work automatically:

1. **Collects** new openings every day from LinkedIn, Indeed, EURES, eJobs, Hipo and EURAXESS (the EU's official portal for research and PhD positions).
2. **Cleans and de-duplicates** them into one consistent format, so the same job posted on two sites is handled only once.
3. **Filters** out anything that is ineligible, out of date, or has already been reviewed.
4. **Scores each remaining opening with an AI model** against the candidate's profile. Only positions scoring **55 or more out of 100** move on.
5. **Writes a tailored CV and cover letter** (and for PhD positions, a research statement) into Google Docs.
6. **Sends a Telegram notification** with the results.

The result is a short daily list of strong matches with application documents already drafted, instead of hours of manual searching.

## What this project demonstrates

| Skill area | How it shows up here |
|---|---|
| **Workflow automation** | A multi-stage n8n pipeline joining 7 job sources, Google Sheets, Google Docs, Google Drive, OpenAI and Telegram |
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
A gateway that exposes several AI providers (NVIDIA, Groq, OpenRouter and others) behind one OpenAI-compatible API. Job-match scoring goes to a pool of models with an automatic fallback chain. If one model is rate-limited or down (errors 429, 5xx, or a timeout), the request moves to the next model. This keeps the daily run working on free-tier models.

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

- **Self-hosted rather than n8n Cloud.** n8n Cloud's SSRF protection blocked calls to the locally running Python services, and self-hosting also removed subscription limits. The [migration report](docker.md) has the details.
- **Each AI model does the job it is suited to.** High-volume scoring uses free-tier models with fallbacks. The final application documents use a stronger paid model.
- **Polite scraping.** The PhD Collector waits between requests, retries with exponential backoff on rate limits, caps parallel external fetches at 4, and caches pages it has already fetched.
- **Missing information is marked, not guessed.** When required documents or funding cannot be confirmed, the record says so (for example `FUNDING_UNCLEAR`, `manual_review_required`).
- **Each opening is processed once.** A Seen Memory sheet keyed on a stable fingerprint per job means re-running the workflow never creates duplicate applications.

---

## Documentation

- [workflow.md](workflow.md): the daily operating routine and first-response steps when something fails
- [docker.md](docker.md): the full n8n Cloud → self-hosted Docker migration, including Google OAuth setup
- [detail-guide-4-troubleshooting.md](detail-guide-4-troubleshooting.md): OmniRoute provider setup, model pools and troubleshooting
