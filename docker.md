# n8n Cloud → Self-Hosted Docker Migration Report

## 1. Executive Summary

The existing **n8n Cloud job-application automation** was migrated to a **self-hosted n8n Community Edition instance running in Docker on Ubuntu 22.04.4 LTS**.

The migration was deliberately performed **without redesigning the existing workflow**.

The final architecture is:

```text
Ubuntu Server
│
├── Docker Engine
│
├── n8n container
│   ├── n8n Community Edition
│   ├── Host networking
│   └── Persistent Docker volume: n8n_data
│
└── FastAPI / ai-career-agent
    └── Port 8000
```

n8n runs locally on:

```text
http://localhost:5678
```

The Python/FastAPI application runs on:

```text
http://127.0.0.1:8000
```

Because n8n uses Docker **host networking**, the n8n container can communicate directly with the FastAPI application through:

```text
http://localhost:8000
```

This also solved the original n8n Cloud problem where requests to:

```text
http://127.0.0.1:8000
```

were blocked by the Cloud environment's SSRF protection.

---

# 2. Original Situation

The automation originally existed on **n8n Cloud**.

The workflow contained a substantial job-application automation pipeline, including:

* LinkedIn job collection
* Indeed job collection
* EURES
* eJobs
* Hipo
* Apify integrations
* Job normalization
* Job deduplication
* Freshness filtering
* Google Sheets state
* LLM job matching
* CV family selection
* Tailored CV generation
* Cover-letter generation
* Quality/retry gates
* DOCX/PDF generation
* Google Drive storage
* Telegram notifications
* Human review
* Job tracking

The original objective was **not to rebuild this workflow**.

The objective was:

> Move the existing workflow from n8n Cloud to a local/self-hosted n8n installation while preserving the existing workflow logic.

A second objective was to eventually connect the locally hosted n8n instance to the local `ai-career-agent` FastAPI application.

---

# 3. Why n8n Cloud Was Replaced

The major technical problem was local-network access.

The Python application was running locally on:

```text
127.0.0.1:8000
```

The Cloud-hosted n8n instance could not directly access that localhost service.

The Cloud workflow therefore encountered the equivalent of:

```text
SSRF protection / localhost access blocked
```

This made the planned architecture difficult because the workflow needed to call:

```text
http://127.0.0.1:8000/api/v1/jobs/new
```

from n8n.

Rather than redesigning the Python service or exposing it publicly, n8n was moved onto the same Ubuntu machine.

That resulted in:

```text
n8n
  │
  │ localhost:8000
  ▼
FastAPI / ai-career-agent
```

---

# 4. Server Environment

The server used for the migration was:

```text
Ubuntu 22.04.4 LTS
```

Docker Engine was installed from the official Docker repository.

The Docker Compose plugin was also installed.

The final Compose version confirmed during the migration was:

```text
Docker Compose v5.5.1
```

Docker itself was confirmed working using:

```bash
sudo docker run hello-world
```

The successful `hello-world` execution confirmed that Docker Engine was operational.

---

# 5. Configuring the Docker User

Initially Docker commands required `sudo`.

The user was added to the Docker group with:

```bash
sudo usermod -aG docker $USER
```

The new group membership was then activated in the current shell using:

```bash
newgrp docker
```

Docker was then tested without `sudo`:

```bash
docker ps
```

This confirmed that the user could operate Docker directly.

This is important because it avoids having to use:

```bash
sudo docker ...
```

for normal Docker administration.

---

# 6. Creating the n8n Docker Environment

A dedicated directory was used:

```text
~/n8n
```

The Docker Compose configuration was:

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
    volumes:
      - n8n_data:/home/node/.n8n

volumes:
  n8n_data:
```

The file was stored as:

```text
~/n8n/compose.yaml
```

---

# 7. Explanation of the Docker Compose Configuration

## n8n image

```yaml
image: docker.n8n.io/n8nio/n8n:latest
```

This uses the official n8n Docker image.

---

## Fixed container name

```yaml
container_name: n8n
```

This makes the container easy to reference:

```bash
docker exec n8n ...
```

and:

```bash
docker logs n8n
```

---

## Automatic restart

```yaml
restart: unless-stopped
```

This means Docker will automatically restart n8n after normal host/container failures.

It also means n8n will normally come back after a server reboot unless it was deliberately stopped.

---

# 8. Host Networking

The most important networking configuration was:

```yaml
network_mode: host
```

This was intentional.

Instead of placing n8n inside an isolated Docker bridge network, n8n uses the host's networking stack.

That means the n8n container can reach the FastAPI service running on the Ubuntu host through:

```text
localhost:8000
```

This was later explicitly verified.

---

# 9. n8n Configuration

The container uses:

```yaml
N8N_HOST=localhost
N8N_PORT=5678
N8N_PROTOCOL=http
```

Therefore the local n8n interface is:

```text
http://localhost:5678
```

The timezone was configured as:

```yaml
GENERIC_TIMEZONE=Europe/Bucharest
TZ=Europe/Bucharest
```

This is important for scheduled workflow executions.

---

# 10. SSRF Configuration

SSRF protection remained enabled:

```yaml
N8N_SSRF_PROTECTION_ENABLED=true
```

Allowed hostnames were explicitly configured:

```yaml
N8N_SSRF_ALLOWED_HOSTNAMES=localhost,127.0.0.1
```

This allows legitimate local HTTP requests while retaining n8n's SSRF protection.

---

# 11. Persistent n8n Storage

The Compose configuration uses:

```yaml
volumes:
  - n8n_data:/home/node/.n8n
```

and:

```yaml
volumes:
  n8n_data:
```

This is critical.

The n8n data is stored in a Docker named volume rather than inside the disposable container filesystem.

Therefore things such as:

* n8n configuration
* imported workflows
* credentials
* execution-related n8n data
* user configuration

are not lost simply because the container is recreated.

The volume is:

```text
n8n_data
```

---

# 12. Starting n8n

The Compose environment was brought down/up with:

```bash
docker compose down
```

and:

```bash
docker compose up -d
```

The `-d` flag runs n8n in the background.

The n8n interface then became available at:

```text
http://localhost:5678
```

---

# 13. n8n Initial Setup

The local n8n instance was opened in the browser:

```text
http://localhost:5678
```

The initial n8n onboarding process was completed.

The paid activation key was skipped.

The AI Assistant activation was also skipped.

The resulting installation is therefore intended to operate as a local **n8n Community Edition** installation rather than continuing the Cloud subscription/trial model.

---

# 14. Importing the Existing Workflow

The existing Cloud workflow was exported as JSON.

The workflow was then imported into the new local n8n installation.

The workflow imported successfully.

This was an important part of the migration because it preserved the existing automation rather than rebuilding it manually.

The workflow itself was not redesigned.

The imported workflow retained the existing structure, including nodes such as:

```text
Merge Job source
Filter Job Freshness
Loop Over Items - Indeed
Normalize Indeed Jobs
Build Master CV Profiles
Filter New Jobs
Update Job Tracker
```

and the downstream CV/application pipeline.

---

# 15. Important Credential Migration Detail

One important difference between n8n Cloud and self-hosted n8n is that **credentials do not automatically migrate with the workflow export**.

The workflow structure came across, but the local n8n instance needed its credentials connected again.

Therefore the credentials were re-established one by one.

This was intentionally done before executing the complete workflow.

---

# 16. Google OAuth Setup

A Google Cloud project named:

```text
Demo
```

was used.

The project ID was:

```text
grounded-primer-508308-n1
```

The Google Cloud interface was using the newer **Google Auth Platform** interface.

The application name was changed to:

```text
n8n Local
```

The OAuth application was configured as a testing application.

The user account was added as a test user.

---

# 17. Google APIs

The Google integrations required the relevant APIs.

Google Drive API was enabled.

Google Sheets functionality was also enabled and successfully tested.

The OAuth client was configured as a:

```text
Web application
```

The OAuth client was named:

```text
n8n Local Google Sheets
```

---

# 18. OAuth Redirect URI

The most important redirect URI was:

```text
http://localhost:5678/rest/oauth2-credential/callback
```

This was placed under:

```text
Authorized redirect URIs
```

It was **not** placed under Authorized JavaScript origins.

JavaScript origins were left empty.

This distinction was important for getting the local n8n OAuth flow working correctly.

---

# 19. Google Sheets Credential

The local n8n Google Sheets credential was configured using the Google OAuth client.

The OAuth redirect URL shown by n8n matched:

```text
http://localhost:5678/rest/oauth2-credential/callback
```

The Google OAuth Client ID and Client Secret were entered.

The Google sign-in authorization was completed.

The credential was then tested against the existing:

```text
Get row(s) in sheet
```

node.

The test successfully returned:

```text
116 items
```

from:

```text
Job Seen Memory
```

The returned data contained fields such as:

```text
row_number
job_key
source
first_seen
last_seen
status
```

This confirmed that Google Sheets was functioning correctly from the self-hosted n8n installation.

---

# 20. Google Drive Credential

The next credential was the Google Drive connection used by:

```text
Search All Master CVs
```

The same Google OAuth client was reused.

The OAuth redirect remained:

```text
http://localhost:5678/rest/oauth2-credential/callback
```

Google sign-in was completed.

The Google Drive credential was successfully connected and tested.

The existing `Search All Master CVs` node was **not redesigned**.

Its existing configuration was preserved, including:

```text
Search Query: MASTER
Folder ID: existing Master CV folder
Search File/Folder Name
Return All: enabled
```

---

# 21. Google Docs Credential

The next credential was required by:

```text
Read Master CV Content
```

The node was inspected before configuring the credential.

The node revealed that it calls:

```text
https://docs.googleapis.com/v1/documents/{{$json.id}}
```

Therefore it is a Google Docs API request.

The OAuth2 API credential was configured using Google's OAuth endpoints:

```text
Authorization URL:
https://accounts.google.com/o/oauth2/v2/auth
```

and:

```text
Access Token URL:
https://oauth2.googleapis.com/token
```

The scope used was:

```text
https://www.googleapis.com/auth/documents.readonly
```

The authentication method was:

```text
Header
```

The existing Google OAuth client was reused.

This credential was successfully configured.

---

# 22. OpenAI Credential

The workflow also contained an OpenAI node:

```text
Job Matching LLM Parser
```

The OpenAI account credential was configured with an OpenAI API key.

The Base URL was:

```text
https://api.openai.com/v1
```

The Organization ID was left empty.

The OpenAI credential was successfully connected.

The API key itself should remain private and should never be included in documentation, Git repositories, screenshots, or chat messages.

---

# 23. FastAPI / AI Career Agent

The second major component remained the Python application:

```text
ai-career-agent
```

It is a:

```text
Python
FastAPI
PostgreSQL
SQLModel
```

application.

The application was started with:

```bash
PYTHONPATH=. uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

The important part is:

```text
--host 0.0.0.0
--port 8000
```

This makes the application listen on port 8000.

---

# 24. Confirming FastAPI Was Listening

The server was checked with:

```bash
ss -ltnp | grep ':8000'
```

The result showed:

```text
0.0.0.0:8000
```

confirming that FastAPI was listening on port 8000.

---

# 25. Testing the AI Career Agent API from Ubuntu

The new API endpoint created specifically for the integration was:

```text
/api/v1/jobs/new
```

with:

```text
hours=24
```

The endpoint was tested with:

```bash
curl -s "http://127.0.0.1:8000/api/v1/jobs/new?hours=24" | head -c 500
```

The response contained actual job JSON.

For example, one returned job had the title:

```text
Abuse Investigator
```

This confirmed that the API itself was working.

---

# 26. Testing FastAPI from Inside the n8n Container

This was one of the most important migration tests.

The following command was executed:

```bash
docker exec n8n node -e "fetch('http://127.0.0.1:8000/api/v1/jobs/new?hours=24').then(async r => { console.log('STATUS:', r.status); console.log((await r.text()).slice(0,500)); }).catch(e => { console.error(e); process.exit(1); })"
```

The result was:

```text
STATUS: 200
```

followed by actual job JSON.

This proved that:

```text
n8n Docker container
        │
        │ HTTP localhost:8000
        ▼
FastAPI
```

was working.

This was the key reason for using:

```yaml
network_mode: host
```

---

# 27. Testing Through an n8n HTTP Request Node

The same endpoint was then tested through an n8n HTTP Request node using:

```text
http://localhost:8000/api/v1/jobs/new?hours=24
```

The node executed successfully.

It returned:

```text
658 items
```

of actual job data.

This was stronger than just testing with `curl`, because it confirmed that the actual n8n runtime could communicate with the FastAPI application.

---

# 28. Existing Workflow Preservation

A major principle throughout the migration was:

> Do not modify the existing job-application workflow unless absolutely necessary.

The existing logic was therefore retained.

In particular, the following existing components were not redesigned:

* Job freshness filtering
* Google Sheet seen-memory logic
* Existing job deduplication
* Existing LLM matching
* CV selection
* CV generation
* Cover-letter generation
* Quality gates
* Retry logic
* Google Drive storage
* Telegram notifications
* Human review
* Job Tracker
* Job Seen Memory

The new AI Career Agent integration is intended to be an **additional source**, not a replacement for the existing sources.

---

# 29. Existing Google Sheet Seen Memory

The workflow already maintains a Google Sheet:

```text
Job Seen Memory
```

with columns:

```text
job_key
source
first_seen
last_seen
status
```

This remains the workflow's existing memory mechanism.

The workflow uses it to determine whether a job has already been processed.

The existing behavior was preserved.

---

# 30. AI Career Agent Integration Design

The AI Career Agent endpoint was designed as:

```text
GET /api/v1/jobs/new?hours=24
```

The endpoint uses:

```text
Job.created_at
```

rather than the source posting date.

This is important.

`created_at` represents:

> when the AI Career Agent first inserted the job into its database.

Whereas:

```text
date_posted
```

represents the source/employer posting date.

For example:

```text
date_posted: 2026-09-18
created_at:  2026-09-21
```

means the job may have been posted earlier but was only newly acquired by the AI Career Agent on September 21.

The `/new` endpoint therefore answers:

> What jobs did AI Career Agent acquire during the last N hours?

---

# 31. AI Career Agent API Design

The new endpoint:

```text
GET /api/v1/jobs/new?hours=24
```

has:

* default window: 24 hours
* no pagination
* no writes
* no cursor
* no outbox
* no webhook
* no new processing-state system

The endpoint returns job information including:

```text
id
fingerprint
title
title_translated
description
company
company_id
company_website
location
remote_status
salary
date_posted
deadline
job_url
employment_type
experience_level
source
source_type
created_at
updated_at
status
```

This was intentionally kept simple.

---

# 32. Planned Workflow Integration

The planned addition to the existing workflow is:

```text
AI Career Agent - Get New Jobs
              │
              ▼
Normalize AI Career Agent Jobs
              │
              ▼
Existing Mark Fresh Jobs
              │
              ▼
Existing Merge Fresh Jobs + Sheet History
              │
              ▼
Existing Filter New Jobs
              │
              ▼
Existing workflow
```

The important point is that the existing downstream pipeline remains unchanged.

The AI Career Agent becomes another job source feeding into the existing processing pipeline.

---

# 33. Normalized AI Career Agent Fields

The mapping was designed to fit the existing normalized job schema.

| AI Career Agent    | Existing n8n field |
| ------------------ | ------------------ |
| `id`               | `source_job_id`    |
| `job_url`          | `job_url`          |
| `title`            | `job_title`        |
| `company`          | `company_name`     |
| `location`         | `location`         |
| `date_posted`      | `posted_at`        |
| `description`      | `job_description`  |
| `employment_type`  | `employmentType`   |
| `experience_level` | `seniorityLevel`   |
| `company_website`  | `companyWebsite`   |
| `fingerprint`      | `fingerprint`      |
| `created_at`       | `created_at`       |
| `source_type`      | `source_type`      |

The normalized source is:

```text
ai-career-agent
```

while the underlying provider/collector can remain in:

```text
source_type
```

---

# 34. Stable AI Career Agent Job Key

The proposed stable job key is:

```text
ai-career-agent:${j.id}
```

For example:

```text
ai-career-agent:9863a75d-d2c1-4620-b08c-fe129778ae86
```

This allows the existing Google Sheet memory system to recognize the same AI Career Agent job across workflow executions.

---

# 35. Existing Freshness Logic

The existing:

```text
Filter Job Freshness
```

node was intentionally **not changed**.

It already handles:

* LinkedIn
* Indeed
* EURES
* eJobs
* BestJobs
* Hipo
* unknown sources
* missing dates

AI Career Agent can pass through the existing system as an additional source.

Because the API itself already restricts the returned jobs to:

```text
created_at >= now - 24 hours
```

the endpoint is already providing a controlled acquisition window.

---

# 36. Testing Strategy

The migration was not tested by immediately running the entire production workflow.

Instead, testing was performed progressively.

### Infrastructure test

```bash
docker ps
```

### Docker test

```bash
sudo docker run hello-world
```

### FastAPI listener test

```bash
ss -ltnp | grep ':8000'
```

### FastAPI API test

```bash
curl -s "http://127.0.0.1:8000/api/v1/jobs/new?hours=24" | head -c 500
```

### n8n → FastAPI container test

```bash
docker exec n8n node -e "fetch('http://127.0.0.1:8000/api/v1/jobs/new?hours=24').then(async r => { console.log('STATUS:', r.status); console.log((await r.text()).slice(0,500)); }).catch(e => { console.error(e); process.exit(1); })"
```

### n8n HTTP Request test

```text
http://localhost:8000/api/v1/jobs/new?hours=24
```

### Google Sheets test

The existing:

```text
Get row(s) in sheet
```

successfully returned:

```text
116 items
```

### Google Drive test

`Search All Master CVs` successfully connected.

### Google Docs test

`Read Master CV Content` was configured with Google OAuth2.

### OpenAI test

`Job Matching LLM Parser` successfully received its OpenAI credential.

---

# 37. Current State

At the point of this report:

### n8n

```text
Self-hosted
Docker
Running locally
Community Edition
```

URL:

```text
http://localhost:5678
```

### Docker

Working without `sudo`:

```bash
docker ps
```

### n8n container

```text
n8n
```

### Persistent storage

```text
n8n_data
```

### FastAPI

Running on:

```text
0.0.0.0:8000
```

### n8n → FastAPI

Confirmed working:

```text
HTTP 200
```

### Google Sheets

Connected and tested.

### Google Drive

Connected and tested.

### Google Docs

OAuth credential configured.

### OpenAI

Connected successfully.

### Existing workflow

Imported successfully.

### Full workflow

Not redesigned.

---

# 38. Useful Administration Commands

## Check running containers

```bash
docker ps
```

---

## Check all containers

```bash
docker ps -a
```

---

## View n8n logs

```bash
docker logs n8n
```

For live logs:

```bash
docker logs -f n8n
```

---

## Restart n8n

From the n8n directory:

```bash
cd ~/n8n
docker compose restart
```

---

## Stop n8n

```bash
cd ~/n8n
docker compose down
```

---

## Start n8n

```bash
cd ~/n8n
docker compose up -d
```

---

## Recreate n8n

```bash
cd ~/n8n
docker compose down
docker compose up -d
```

Because the `n8n_data` volume is persistent, recreating the container does not intentionally remove the n8n data.

---

## Check Docker Compose configuration

```bash
cd ~/n8n
docker compose config
```

---

## Check Docker volumes

```bash
docker volume ls
```

The relevant volume is:

```text
n8n_data
```

---

## Check n8n container details

```bash
docker inspect n8n
```

---

## Test FastAPI

```bash
curl -s "http://127.0.0.1:8000/api/v1/jobs/new?hours=24"
```

For a shorter output:

```bash
curl -s "http://127.0.0.1:8000/api/v1/jobs/new?hours=24" | head -c 500
```

---

## Check port 8000

```bash
ss -ltnp | grep ':8000'
```

---

## Check port 5678

```bash
ss -ltnp | grep ':5678'
```

---

## Test FastAPI from n8n container

```bash
docker exec n8n node -e "fetch('http://127.0.0.1:8000/api/v1/jobs/new?hours=24').then(async r => { console.log('STATUS:', r.status); console.log((await r.text()).slice(0,500)); }).catch(e => { console.error(e); process.exit(1); })"
```

---

# 39. FastAPI Startup Command

When manually running the AI Career Agent:

```bash
PYTHONPATH=. uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

This should be run from the AI Career Agent project directory.

---

# 40. Important Operational Considerations

The current setup is intentionally simple.

There are two independently running services:

```text
FastAPI
  :8000

n8n
  :5678
```

They are not packaged into one Docker Compose stack.

That was deliberate because the immediate goal was to migrate n8n without unnecessarily changing the existing Python application.

The current architecture therefore looks like:

```text
                    Ubuntu 22.04
                         │
          ┌──────────────┴──────────────┐
          │                             │
          ▼                             ▼
    FastAPI app                    Docker Engine
      :8000                             │
                                        ▼
                                  n8n container
                                     :5678
                                        │
                                        │
                         ┌──────────────┼──────────────┐
                         ▼              ▼              ▼
                    Google APIs     OpenAI API      FastAPI
```

---

# 41. What Was Deliberately NOT Changed

The following were deliberately left alone:

* Existing n8n workflow architecture
* Existing job collectors
* Existing Apify integrations
* Existing freshness logic
* Existing Google Sheet state logic
* Existing job tracker
* Existing CV workflow
* Existing LLM matching logic
* Existing Telegram logic
* Existing Google Drive structure
* Existing workflow business rules

The migration was infrastructure/credential focused.

---

# 42. Current Migration Philosophy

The migration followed this sequence:

```text
1. Install Docker
       ↓
2. Verify Docker
       ↓
3. Configure Docker user
       ↓
4. Create ~/n8n
       ↓
5. Create compose.yaml
       ↓
6. Start n8n
       ↓
7. Complete local n8n setup
       ↓
8. Import existing Cloud workflow
       ↓
9. Reconnect credentials
       ↓
10. Test Google Sheets
       ↓
11. Test Google Drive
       ↓
12. Configure Google Docs
       ↓
13. Configure OpenAI
       ↓
14. Start FastAPI
       ↓
15. Test FastAPI directly
       ↓
16. Test FastAPI from n8n container
       ↓
17. Test FastAPI through n8n HTTP Request
       ↓
18. Integrate AI Career Agent
```

At this stage, steps **1–17 have been successfully established**, and the remaining work is the controlled integration of AI Career Agent into the existing workflow.

---

# 43. Final Architecture

The completed migration gives us:

```text
┌─────────────────────────────────────────────────────┐
│                    Ubuntu 22.04                     │
│                                                     │
│  ┌──────────────────────┐                           │
│  │  ai-career-agent     │                           │
│  │  FastAPI             │                           │
│  │  Port 8000           │                           │
│  │                      │                           │
│  │  PostgreSQL          │                           │
│  └──────────┬───────────┘                           │
│             │                                       │
│             │ localhost:8000                        │
│             │                                       │
│  ┌──────────▼───────────────────────────────────┐   │
│  │              Docker Engine                   │   │
│  │                                              │   │
│  │  ┌────────────────────────────────────────┐  │   │
│  │  │             n8n                        │  │   │
│  │  │                                        │  │   │
│  │  │  Existing Job Application Workflow     │  │   │
│  │  │                                        │  │   │
│  │  │  Google Sheets                         │  │   │
│  │  │  Google Drive                          │  │   │
│  │  │  Google Docs                           │  │   │
│  │  │  OpenAI                                │  │   │
│  │  │  Apify                                 │  │   │
│  │  │  Telegram                              │  │   │
│  │  │                                        │  │   │
│  │  │  Port 5678                             │  │   │
│  │  └────────────────────────────────────────┘  │   │
│  │                                              │   │
│  │  Persistent volume: n8n_data                │   │
│  └──────────────────────────────────────────────┘   │
│                                                     │
└─────────────────────────────────────────────────────┘
```

The key architectural result is that **the existing n8n automation is now local, persistent, and able to communicate directly with the local AI Career Agent API without exposing the API to the public internet.**

And, as you said, if something fails when we eventually run the upstream/downstream workflow, we can troubleshoot that specific node or credential rather than changing the architecture that is now working.
