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
| ![Sign-in](../wireframes/ms2/00-signin.png) | ![Onboarding](../wireframes/ms2/01-onboarding.png) | ![Daily digest](../wireframes/ms2/02-digest.png) | ![Paper](../wireframes/ms2/03-item-detail.png) | ![Weekly email](../wireframes/ms2/04-weekly-email.png) |

**The app today** (from `make app`, on the example day 2026-10-09, as the local development user):

| Screen | Desktop | Phone |
|---|---|---|
| Landing | <img src="../wireframes/app/landing-1280.png" width="360"> | <img src="../wireframes/app/landing-375.png" width="140"> |
| Onboarding 1: sources, Gemini request | <img src="../wireframes/app/onboarding-sources-1280.png" width="360"> | |
| Onboarding 2: topics | <img src="../wireframes/app/onboarding-topics-1280.png" width="360"> | <img src="../wireframes/app/onboarding-topics-375.png" width="140"> |
| Front page | <img src="../wireframes/app/front-page-1280.png" width="360"> | <img src="../wireframes/app/front-page-375.png" width="140"> |
| Paper page and chat | <img src="../wireframes/app/paper-chat-1280.png" width="360"> | <img src="../wireframes/app/paper-chat-375.png" width="140"> |
| Account | <img src="../wireframes/app/account-1280.png" width="360"> | |
| Account: sources and connected accounts | <img src="../wireframes/app/account-sources-1280.png" width="360"> | |
| Admin: Gemini requests | <img src="../wireframes/app/admin-1280.png" width="360"> | |

**Primary user flows:**

```mermaid
flowchart LR
    landing[Landing page] --> signin[Sign in<br/>Google or GitHub]
    signin -->|new user| sources[Onboarding 1<br/>share sources,<br/>request Gemini]
    sources --> topics[Onboarding 2<br/>pick topics]
    topics --> front[Front page<br/>today's picks]
    signin -->|returning user| front
    front --> paper[Paper page]
    paper --> chat[Paper chat]
    front --> saved[Saved, Search]
    front --> account[Account<br/>sources, topics, preferences,<br/>delete my data]
    account -.->|admins| admin[Admin<br/>approve Gemini requests]
```

- **First visit:** sign in, then share sources: connect GitHub, Notion or Slack, find a Semantic Scholar profile, or add a PDF, links, notes or their own words. Then pick topics.
- **Gemini invite:** the Gemini features (headlines, the chat) are invite-only. A user asks once, and an admin approves them on `/admin` with a dollar credit.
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
    api --> accounts[GitHub, Notion, Slack,<br/>Semantic Scholar]
    training[Training pipeline] --> embed
```

- **Daily pipeline:** turns each day's papers into chunks, then vectors.
- **API:** builds the researcher's profile from their sources, ranks the papers against it, and serves every page.
- **Models:** an embedding model ranks; Gemini writes headlines and answers in the chat, for invited users only. A training pipeline fine-tunes the embedding model.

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
    api -->|OAuth, read once| oauth[GitHub, Notion, Slack]
    github[GitHub Actions] -->|CI, deploy| gcp
```

| Layer | Technology |
|---|---|
| Frontend | Next.js 16, Tailwind 4 |
| Backend | FastAPI (Python 3.12) |
| Database | Postgres 17 + pgvector |
| Models | Qwen3-Embedding-0.6B; Gemini on Vertex AI |
| Sign-in | Firebase Authentication |
| Connected accounts | OAuth apps for GitHub, Notion and Slack; no token is kept |
| Hosting and CI/CD | Cloud Run, GitHub Actions |

- **Locally:** `make app` runs the same services with Docker Compose: frontend on http://localhost:3000, API on http://localhost:9000.

## 4. Data flow

```mermaid
flowchart LR
    arxiv[(arXiv)] --> ingestion[Ingestion<br/>download papers]
    ingestion --> preprocessing[Preprocessing<br/>text, chunks, figures]
    preprocessing --> model[Model<br/>embed chunks]
    model --> db[(Postgres<br/>+ pgvector)]
    db --> api[API<br/>rank against the profile]
    sources[Researcher's sources] -->|embedded| api
    api --> frontend[Frontend<br/>front page]
```

| Step | Service | Output |
|---|---|---|
| Ingestion | `ingest_papers` | The day's papers (HTML or PDF) and their metadata |
| Preprocessing | `process_papers` | Chunks of at most 512 tokens; each figure's caption and arXiv image address |
| Model | `index` + `embed` | One vector per chunk, in Postgres. `index` also loads the figures that have an address |
| API | `api` | The researcher's profile (their sources, embedded), and the papers closest to it |
| Frontend | `frontend` | The front page, with each paper's first figure, loaded from arXiv |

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
    API->>API: Check the Gemini invite and the daily limit
    alt Not invited, or credit used up
        API-->>FE: 403 and the invite state
        FE-->>U: Request access, or a used-up notice
    else Invited
        API->>G: Paper, profile, question
        loop While Gemini writes
            G-->>API: Text
            API-->>FE: Text
            FE-->>U: Answer grows on screen
        end
        API->>API: Charge the call to the user's credit
    end
```

**Connecting an account** (GitHub or Notion; Slack adds a channel picker):

```mermaid
sequenceDiagram
    actor U as Researcher
    participant FE as Frontend
    participant API as API
    participant P as GitHub or Notion
    U->>FE: Connect GitHub
    FE->>API: POST /connect/github
    API-->>FE: Sign-in page URL, with a sealed state
    FE->>P: Redirect
    U->>P: Sign in, pick what to share
    P->>FE: Callback with a code
    FE->>API: POST /connect/github/finish
    API->>P: Code for a token, read the picked text
    API->>P: Revoke the token
    API-->>FE: New source
    FE-->>U: Source listed
```

## 6. API contract

FastAPI on port 9000. Every route needs a sign-in (a Firebase token), except `/health`. Full interactive contract: http://localhost:9000/docs after `make app`.

| Area | Routes | Request → response |
|---|---|---|
| Health | `GET /health` | → status |
| Account | `GET /me`, `GET`/`PATCH /me/preferences`, `GET`/`POST /profile`, `DELETE /me` | preferences → user, preferences |
| Sources | `GET /sources`, `POST /sources/{scholar,link,notes,file}`, `POST /sources/scholar/search`, `PUT /sources/description`, `DELETE /sources/{id}` | profile, link, text or PDF → source |
| Connected accounts | `GET /connect`, `POST /connect/{github,notion,slack}`, `POST /connect/{provider}/finish`, `POST /connect/slack/{channels,import,cancel}` | provider's code → source |
| Topics | `GET /topics`, `GET /topics/picks`, `GET /topics/search`, `GET`/`PUT /topics/followed`, `PUT`/`DELETE /topics/followed/{id}` | topic ids → followed topics |
| Front page | `GET /digest`, `POST /digest/texts` | → today's picks |
| Papers | `GET /items/{id}`, `GET /items/{id}/related`, `POST /search/papers` | → paper, related papers |
| Votes, saved | `POST /feedback`, `DELETE /feedback/{id}`, `GET /saved`, `PUT`/`DELETE /saved/{id}` | vote → saved |
| Chat | `GET`/`POST /chat/{id}`, `GET /chat/{id}/suggestions`, `PUT /chat/level`, `DELETE /chat/{id}/{mode}` | question → streamed answer |
| Gemini invite | `GET /gemini`, `POST /gemini/request` | → invite state, credit left |
| Admin | `GET /admin/gemini`, `POST /admin/gemini/{user_id}` | approve or decline → request (admins only) |
| Search | `POST /search`, `POST /context-search` | profile text → closest chunks or papers |
| Email | `GET /email/preview` | → the weekly email, as HTML |

## 7. Code organization

| Area | Folders |
|---|---|
| **Frontend** | [`src/frontend`](../../src/frontend/) |
| **Backend** | [`src/api`](../../src/api/), [`src/embed`](../../src/embed/) |
| **Data science** | Daily pipeline: [`src/ingest_papers`](../../src/ingest_papers/), [`src/process_papers`](../../src/process_papers/), [`src/index`](../../src/index/), [`src/ingest_hn`](../../src/ingest_hn/) (Hacker News), [`src/load_posts`](../../src/load_posts/). Training: [`src/prepare_data`](../../src/prepare_data/), [`src/train`](../../src/train/), [`src/pipeline`](../../src/pipeline/) |
| **Shared and operations** | [`src/common`](../../src/common/), [`src/monitoring`](../../src/monitoring/), [`src/deployment`](../../src/deployment/) (Kubernetes), [`src/loadtest`](../../src/loadtest/), [`docker-compose.yml`](../../docker-compose.yml), [`.github/workflows`](../../.github/workflows/) |

- **Each service** has its own folder, Dockerfile, dependencies, README and tests.
- **Services share data, not code:** HTTP, the database or files.
