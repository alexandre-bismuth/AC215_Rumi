# App wireframes (MS2)

Five screens of the Rumi web app. MS2 covers arXiv papers only; parts marked "coming soon" or placeholder come in later milestones.

## User flow

```mermaid
flowchart LR
    S[0. Sign-in] --> A[1. Onboarding<br/>describe your research]
    A -->|Build my digest| B[2. Daily digest<br/>Must see + Relevant to you]
    B -->|open a paper| C[3. Item detail]
    C -->|back| B
    B -->|Edit your interests| A
    D[4. Weekly email] -->|Read in Rumi| C
```

| Screen | User's goal | API call |
|---|---|---|
| 0. Sign-in | Get in with one click | MS2: a built-in development user. Real sign-in comes in MS3. |
| 1. Onboarding | Describe their research; opt in to the weekly email | `POST /profile` |
| 2. Daily digest | See the field's headlines and the papers that fit their work, and rate them | `GET /digest`, `POST /feedback` |
| 3. Item detail | Understand a paper quickly and decide whether to read it | `GET /items/{id}`, `POST /feedback` |
| 4. Weekly email | Catch up once a week | `GET /email/preview` (sending comes later) |

## Screens

### 0. Sign-in
Google, Microsoft, GitHub, or email and password. Signing in the first time creates the account.

![Sign-in](00-signin.png)

### 1. Onboarding
Users describe their research in a few sentences and choose whether to get the weekly email.

![Onboarding](01-onboarding.png)

### 2. Daily digest
Two sections, with no paper in both:
- **Must see:** the day's headlines in the user's field, the same for everyone in it. It needs engagement data from social sources, so it is filled from MS4.
- **Relevant to you:** papers ranked against the user's description, each with a line on why it was picked (a fixed top 5 in MS2).

Every card has 👍/👎, logged as feedback to train the ranking model.

![Daily digest](02-digest.png)

### 3. Item detail
What the work is, its key result and why it matters, then "How this relates to your work", the abstract and up to three figures. Discussion from Hacker News, Bluesky and OpenReview comes later.

![Item detail](03-item-detail.png)

### 4. Weekly email
The week's best papers, each linking back to the app, sent on Monday at 8:30 in the user's time zone. MS2 shows a preview; sending comes later.

![Weekly email](04-weekly-email.png)

## Notes
- The example papers are real; the "why this is for you" lines, descriptions and figures are placeholders.
- Designed with Google Stitch, then edited by hand.
