# Frontend

The Rumi web app: a [Next.js](https://nextjs.org/) app (React, plain JavaScript) on port **3000**. It shows the screens from [`docs/wireframes/`](../../docs/wireframes/) and gets all its data from the Rumi API.

## Pages

| URL | Screen | What it does |
|---|---|---|
| `/signin` | Sign-in | Buttons shown but disabled; MS2 uses a development user, real sign-in in MS3 |
| `/` | Onboarding | Onboarding form: research description and weekly-email choice; the browser's time zone is sent silently |
| `/digest` | Daily digest | "Must see" and "Relevant to you" cards with 👍/👎 |
| `/items/<id>`, e.g. `/items/arxiv:2506.05176` | Item detail | About this work, the passage closest to your description, the abstract (collapsed), figures, 👍/👎 |
| `/email` | Weekly email preview | The weekly email, rendered by the API, at email width |

The footer shows whether the API answers on `GET /health`.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `API_URL` | `http://localhost:9000` | Base URL of the Rumi API. It is read when each page is rendered, so the same image works anywhere. |
| `API_AUTH` | none | `google` on Cloud Run: each call to the private API carries an identity token for the frontend's service account, from Cloud Run's metadata server, in the `X-Serverless-Authorization` header. Unset locally and in Compose. |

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
- `lib/api.js`: the only place that knows the API's address (`apiGet`, `apiGetText`, `apiPost`), and adds the identity token on Cloud Run.

**Deployed** on Cloud Run at https://frontend-924630456969.us-east4.run.app, with the API, by `.github/workflows/deploy-app.yml` ([`src/api/README.md`](../api/README.md#deployment-cloud-run)).
- `app/actions.js`: server actions, the functions the browser calls (the onboarding form, 👍/👎). They run on the Next.js server and call the API from there, so the browser never needs the API's address. If the API refuses or can't be reached, the onboarding form comes back with a message.
- `components/`: the parts several pages share (`ItemCard`, `FeedbackButtons`, `TimezoneField`, `NavLinks`), and `MathText`, which renders the LaTeX math in paper text with [KaTeX](https://katex.org/), on the server.
- `lib/format.js`: text helpers (the first three authors, then "et al.").
- `Dockerfile`: two stages; builds the app, then runs only the compiled server as the non-root `node` user.
