# Rumi: application design document

Rumi picks the day's arXiv papers that fit a researcher's work, says why, and answers questions about each paper in a chat.

| MS4 requirement | Section |
|---|---|
| UI mockups and wireframes from MS1/MS2, plus the primary user flows | [1. Wireframes and user flows](#1-wireframes-and-user-flows) |
| Solution architecture | [2. Solution architecture](#2-solution-architecture) |
| Technical architecture | [3. Technical architecture](#3-technical-architecture) |
| Data flow diagram (ingestion → preprocessing → model → API → frontend) | [4. Data flow](#4-data-flow) |
| Sequence diagram | [5. Sequence diagrams](#5-sequence-diagrams) |
| API contract summary | [6. API contract](#6-api-contract) |
| Code organization that separates frontend, backend and data science | [7. Code organization](#7-code-organization) |

## 1. Wireframes and user flows

**MS2 wireframes** (designed with Google Stitch):

| Sign-in | Onboarding | Daily digest | Paper | Weekly email |
|---|---|---|---|---|
| ![Sign-in](wireframes/00-signin.png) | ![Onboarding](wireframes/01-onboarding.png) | ![Daily digest](wireframes/02-digest.png) | ![Paper](wireframes/03-item-detail.png) | ![Weekly email](wireframes/04-weekly-email.png) |

**Primary user flows:**

```mermaid
flowchart LR
    landing[Landing page] --> signin[Sign in<br/>Google or GitHub]
    signin -->|new user| sources[Onboarding 1<br/>share sources]
    sources --> topics[Onboarding 2<br/>pick topics]
    topics --> front[Front page<br/>today's picks]
    signin -->|returning user| front
    front --> paper[Paper page]
    paper --> chat[Paper chat]
    front --> saved[Saved, Search]
    front --> account[Account<br/>sources, topics, preferences,<br/>delete my data]
```

- **First visit:** sign in, share sources (GitHub, Semantic Scholar, a PDF, links, notes, their own words), then pick topics.
- **Every day:** read the front page, vote or save papers, open a paper and ask about it.
- **Account:** change sources, topics and preferences, or delete everything.

## 2. Solution architecture

```mermaid
flowchart LR
    user([Researcher]) --> app[Web app]
    app --> api[API<br/>ranking, accounts, chat]
    arxiv[(arXiv)] --> pipeline[Daily pipeline<br/>ingest, process, index]
    pipeline --> db[(Papers, vectors,<br/>accounts)]
    api --> db
    api --> embed[Embedding model]
    pipeline --> embed
    api --> llm[Gemini<br/>headlines, chat]
    training[Training pipeline] --> embed
```

- **Daily pipeline:** turns each day's papers into chunks, then vectors.
- **API:** ranks the papers against the researcher's profile, and serves every page.
- **Models:** an embedding model ranks; Gemini writes headlines and answers in the chat. A training pipeline fine-tunes the embedding model.

## 3. Technical architecture

```mermaid
flowchart LR
    browser([Browser]) --> frontend
    browser -.-> firebase[Firebase Auth]
    subgraph gcp[Google Cloud]
        frontend[Cloud Run: frontend<br/>Next.js, public] --> api[Cloud Run: api<br/>FastAPI, private]
        api --> sql[(Cloud SQL<br/>Postgres + pgvector)]
        api --> embed[Cloud Run: embed<br/>Qwen3, L4 GPU]
        api --> gemini[Vertex AI<br/>Gemini]
        vertex[Vertex AI Pipelines<br/>training] --> registry[Model Registry]
    end
    github[GitHub Actions] -->|CI, deploy| gcp
```

| Layer | Technology |
|---|---|
| Frontend | Next.js 16, Tailwind 4 |
| Backend | FastAPI (Python 3.12) |
| Database | Postgres 17 + pgvector |
| Models | Qwen3-Embedding-0.6B; Gemini on Vertex AI |
| Sign-in | Firebase Authentication |
| Hosting and CI/CD | Cloud Run, GitHub Actions |

- **Locally:** `make app` runs the same services with Docker Compose: frontend on http://localhost:3000, API on http://localhost:9000.

## 4. Data flow

```mermaid
flowchart LR
    arxiv[(arXiv)] --> ingestion[Ingestion<br/>download papers]
    ingestion --> preprocessing[Preprocessing<br/>text and chunks]
    preprocessing --> model[Model<br/>embed chunks]
    model --> db[(Postgres<br/>+ pgvector)]
    db --> api[API<br/>rank against the profile]
    api --> frontend[Frontend<br/>front page]
```

| Step | Service | Output |
|---|---|---|
| Ingestion | `ingest_papers` | The day's papers (HTML or PDF) and their metadata |
| Preprocessing | `process_papers` | Chunks of at most 512 tokens |
| Model | `index` + `embed` | One vector per chunk, in Postgres |
| API | `api` | The papers closest to the researcher's profile |
| Frontend | `frontend` | The front page |

## 5. Sequence diagrams

**The front page:**

```mermaid
sequenceDiagram
    actor U as Researcher
    participant FE as Frontend
    participant API as API
    participant DB as Postgres
    participant G as Gemini
    U->>FE: Open /
    FE->>API: GET /digest
    API->>DB: Closest chunks to the profile
    API-->>FE: Today's picks
    FE-->>U: Front page
    FE->>API: POST /digest/texts
    API->>G: Headlines and summaries
    API-->>FE: Done
    FE-->>U: Page with headlines
```

**The streaming paper chat:**

```mermaid
sequenceDiagram
    actor U as Researcher
    participant FE as Frontend
    participant API as API
    participant G as Gemini
    U->>FE: Ask a question
    FE->>API: POST /chat/{id}
    API->>API: Check the daily limit
    API->>G: Paper, profile, question
    loop While Gemini writes
        G-->>API: Text
        API-->>FE: Text
        FE-->>U: Answer grows on screen
    end
```

## 6. API contract

FastAPI on port 9000. Every route needs a sign-in (a Firebase token), except `/health`. Full interactive contract: http://localhost:9000/docs after `make app`.

| Area | Routes | Request → response |
|---|---|---|
| Health | `GET /health` | → status |
| Account | `GET /me`, `GET`/`PATCH /me/preferences`, `DELETE /me` | preferences → user, preferences |
| Onboarding | `GET /sources`, `POST /sources/{github,scholar,link,notes,file}`, `PUT /sources/description`, `DELETE /sources/{id}` | username, link, text or PDF → source |
| Topics | `GET /topics`, `GET /topics/picks`, `GET /topics/search`, `PUT /topics/followed` | topic ids → followed topics |
| Front page | `GET /digest`, `POST /digest/texts` | → today's picks |
| Papers | `GET /items/{id}`, `GET /items/{id}/related`, `POST /search/papers` | → paper, related papers |
| Votes, saved | `POST /feedback`, `DELETE /feedback/{id}`, `GET /saved`, `PUT`/`DELETE /saved/{id}` | vote → saved |
| Chat | `GET /chat/{id}`, `POST /chat/{id}`, `DELETE /chat/{id}/{mode}` | question → streamed answer |
| Search | `POST /search`, `POST /context-search` | profile text → closest chunks or papers |

## 7. Code organization

| Area | Folders |
|---|---|
| **Frontend** | [`src/frontend`](../../src/frontend/) |
| **Backend** | [`src/api`](../../src/api/), [`src/embed`](../../src/embed/) |
| **Data science** | Daily pipeline: [`src/ingest_papers`](../../src/ingest_papers/), [`src/process_papers`](../../src/process_papers/), [`src/index`](../../src/index/). Training: [`src/prepare_data`](../../src/prepare_data/), [`src/train`](../../src/train/), [`src/pipeline`](../../src/pipeline/) |
| **Shared and operations** | [`src/common`](../../src/common/), [`src/monitoring`](../../src/monitoring/), [`docker-compose.yml`](../../docker-compose.yml), [`.github/workflows`](../../.github/workflows/) |

- **Each service** has its own folder, Dockerfile, dependencies, README and tests.
- **Services share data, not code:** HTTP, the database or files.
