# Frontend

The Rumi web app: a [Next.js](https://nextjs.org/) app (React, plain JavaScript) on port **3000**. It gets all its data from the Rumi API. Its screens and user flows: [`docs/design/`](../../docs/design/README.md#1-wireframes-and-user-flows).

## Pages

| URL | Screen | What it does |
|---|---|---|
| `/signin` | Sign-in | Google or GitHub, in a pop-up window ([Sign-in](#sign-in)); pages send you here when you aren't signed in, and back afterwards |
| `/` | Onboarding | Onboarding form: research description and weekly-email choice; the browser's time zone is sent silently (UTC if the API doesn't know it) |
| `/` (signed in) | Front page (`components/home/`) | Today's picks: a lead story, then a grid, each with a headline written for skimming, the paper's own title, why it's there, Save, More like this / Less like this; sources and the user's topics as filters (`/?source=arxiv`, `/?topic=…`). `/digest` redirects here |
| `/saved` | Saved | The papers the user saved, last saved first |
| `/search?q=…` | Search | Papers by title, author or topic, over every day Rumi has read |
| `/items/<id>`, e.g. `/items/arxiv:2506.05176` | The paper | The paper, why it's here, its summary and abstract, More like this / Less like this, its discussion on other sites when it has one, related papers, and "Ask Rumi", its chat |
| `/email` | Email preview | The email of Mondays and Fridays, as it would look now, rendered by the API, at email width |
| `/admin` | Gemini requests | Admins only (the API's `ADMIN_UIDS`): the requests for the invite-only Gemini features, with Approve and Decline, and what each approved user has spent. Users ask on `/welcome`, `/account` or a paper's page (`components/gemini/`) |

The footer says so when the API doesn't answer on `GET /health`, and nothing while it does. 👍/👎 show the vote the API has saved, so a reload keeps it. The top bar shows who is signed in, with "Sign out".

## Sign-in

1. `/signin` opens Google's or GitHub's sign-in in a pop-up, through Firebase Authentication (`components/SignInButtons.js`).
2. Firebase gives the browser an ID token, which lasts an hour. The `startSession` server action has the API check it (`GET /me`), then keeps it in an httpOnly cookie: the browser's JavaScript can't read it.
3. Every call to the API sends the token (`lib/api.js`), and the API checks it ([`src/api/README.md`](../api/README.md#sign-in-userspy)).
4. While a page is open, Firebase renews the token and `components/AccountMenu.js` updates the cookie. After a longer absence the API answers 401, and the sign-in page gets a fresh token without asking.

- **Same email, other provider:** someone who signed up with Google and then tries GitHub (or the reverse) is asked to continue with the first one, which then links the second to the same account.
- **Without `FIREBASE_API_KEY`** (a fresh clone, CI), sign-in is off and every page acts as the development user.

## Loading, errors and empty pages

- **Loading:** the front page, Saved and search show their frame at once and a skeleton until the papers arrive (`<Suspense>`); `/email` shows a loading screen (`loading.js`). The paper page and onboarding have none: they must be able to answer 404 or redirect, and a loading screen would send the page before they know. The links to them show a pulsing dot instead (`PendingHint`). Buttons say "Saving…" while they wait.
- **API down:** each page says so, with a link to try again; the onboarding form keeps what was typed.
- **Unexpected errors:** `app/error.js` replaces the page and keeps the top bar; `app/global-error.js` replaces everything if the frame itself fails.
- **Empty:** the front page asks for a research description when there is none, and says when no paper today is close enough; Saved and search say what fills them.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `API_URL` | `http://localhost:9000` | Base URL of the Rumi API. It is read when each page is rendered, so the same image works anywhere. |
| `API_AUTH` | none | `google` on Cloud Run: each call to the private API carries an identity token for the frontend's service account, from Cloud Run's metadata server, in the `X-Serverless-Authorization` header. Unset locally and in Compose. |
| `FIREBASE_API_KEY` | none | Firebase's web key, which turns sign-in on. Public by design (every browser gets it) but kept out of the repository: `make app` reads it from `../secrets/firebase_api_key`, the deploy from the repository secret `FIREBASE_API_KEY`. |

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

- `app/layout.js`: the frame around every page (top bar, footer with the API status when it is down).
- `app/**/page.js`: one file per URL; the folder path is the URL. `loading.js` next to a page is its loading screen.
- `app/error.js`, `app/global-error.js`, `app/not-found.js`: the error and not-found pages.
- `app/actions.js`: server actions, the functions the browser calls (the onboarding form, 👍/👎). They run on the Next.js server and call the API from there, so the browser never needs the API's address.
- `app/items/[id]/discussion/route.js`: the discussion's GET and POST, asked by `components/home/Discussion.js` once the page is shown, so the page never waits for Gemini.
- `app/items/[id]/chat/route.js`: the one route handler of the chat. Its answers stream, and a server action returns only once, at the end. It passes the API's stream on and adds the sign-in, as actions do. `components/chat/` draws the chat: Markdown and math, with no raw HTML.
- `app/globals.css`: all styles ([Styling](#styling)).
- `components/`: the parts pages share: `ItemCard`, `FeedbackButtons`, `OnboardingForm`, `TimezoneField`, `NavLinks` (the top-bar links, hidden on sign-in and onboarding), `AccountMenu`, `SignInButtons`, `PendingHint`, and `MathText`, which renders the LaTeX math in paper text with [KaTeX](https://katex.org/), on the server.
- `lib/api.js`: the only place that knows the API's address (`apiGet`, `apiGetText`, `apiPost`). It adds the user's sign-in from the session cookie, and the identity token on Cloud Run.
- `lib/firebase.js`: Firebase Authentication in the browser (`@firebase/app` and `@firebase/auth` only).
- `lib/format.js`: text helpers (the first three authors, then "et al.").
- `Dockerfile`: two stages; builds the app, then runs only the compiled server as the non-root `node` user.

## Styling

[Tailwind CSS](https://tailwindcss.com/), through its PostCSS plugin (`postcss.config.mjs`). Its theme, in `app/globals.css`, holds only the design tokens from ADR 0049 (direction B): eight colours, five type sizes and three typefaces: the two `next/font` loads in `app/layout.js`, and the pixel font of the landing headline and of "Your digest is being built", which `components/landing/PixelHeadline.js` loads for the pages that show it. The rules from before Tailwind sit in the same file, in the `legacy` layer, until each screen is rebuilt.

## Deployment

On Cloud Run at https://frontend-924630456969.us-east4.run.app, with the API, by `.github/workflows/deploy-app.yml` ([`src/api/README.md`](../api/README.md#deployment-cloud-run)).
