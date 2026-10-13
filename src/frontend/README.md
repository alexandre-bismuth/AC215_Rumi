# Frontend

The Rumi web app: a [Next.js](https://nextjs.org/) app (React, plain JavaScript) on port **3000**. It shows the screens from [`docs/wireframes/`](../../docs/wireframes/) and gets all its data from the Rumi API.

## Pages

| URL | Screen | Status |
|---|---|---|
| `/signin` | Sign-in | Buttons shown but disabled; MS2 uses a development user, real sign-in in MS3 |
| `/` | Onboarding | Shell (form in #4) |
| `/digest` | Daily digest | Shell with "Must see" and "Relevant to you" sections (papers in #5) |
| `/items/<id>`, e.g. `/items/arxiv:2506.05176` | Item detail | Shell with the sections in wireframe order (data in #6) |
| `/email` | Weekly email preview | Shell (preview in #7) |

The footer shows whether the API answers on `GET /health`.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `API_URL` | `http://localhost:9000` | Base URL of the Rumi API. It is read when each page is rendered, so the same image works anywhere. |

## Run with Docker

```bash
cd src/frontend
docker build -t rumi-frontend .
docker run --rm -p 3000:3000 -e API_URL=http://host.docker.internal:9000 rumi-frontend
```

Then open http://localhost:3000. On Linux, add `--add-host=host.docker.internal:host-gateway` so the container can reach an API running on your machine.

## Run without Docker (development)

Needs Node.js 20.9 or newer.

```bash
cd src/frontend
npm ci
npm run dev     # http://localhost:3000, reloads on every save
npm run lint    # ESLint with Next.js's recommended rules
```

## Files

- `app/layout.js`: the frame around every page (top bar, footer with API status).
- `components/NavLinks.js`: the top-bar links, hidden on sign-in and onboarding.
- `app/**/page.js`: one file per URL; the folder path is the URL.
- `app/globals.css`: all styles.
- `lib/api.js`: the only place that knows the API's address.
- `Dockerfile`: two stages; builds the app, then runs only the compiled server as the non-root `node` user.
