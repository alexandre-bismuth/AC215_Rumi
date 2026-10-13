# App wireframes (MS2)

Five screens of the Rumi web app, refined from the MS1 mock-up. MS2 covers arXiv papers only. Parts marked "coming soon" or placeholder are built in later milestones.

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
Google, Microsoft, GitHub, or email and password. There is no separate sign-up form: signing in for the first time creates the account.

![Sign-in](00-signin.png)

### 1. Onboarding
Users describe their research in a few sentences. The email address comes from their account, and the time zone is read from the browser, so the form asks only for the description and the weekly-email choice.

![Onboarding](01-onboarding.png)

### 2. Daily digest
Two sections, with no paper in both:
- **Must see:** the day's headlines in the user's field, the same for everyone in that field. It needs engagement data from social sources, so it is filled from MS4.
- **Relevant to you:** papers ranked against the user's description, each with a line on why it was picked. MS2 shows a fixed top 5. Later the length varies with how many papers are a good match.

Every card has 👍/👎, which we log as feedback for training the ranking model.

![Daily digest](02-digest.png)

### 3. Item detail
Leads with a short description of the work: what it is, the key result, and why it matters. "How this relates to your work" comes next. The arXiv abstract is one click away, and one to three figures are taken from the paper. Discussion from Hacker News, Bluesky and OpenReview comes in a later milestone.

![Item detail](03-item-detail.png)

### 4. Weekly email
Sent on Monday at 8:30 in the user's time zone, with the best papers of the past week from both sections, each linking back to the app. In MS2 the app shows a preview; sending comes later.

![Weekly email](04-weekly-email.png)

## Notes
- The example papers are real arXiv papers. The "why this is for you" lines, the descriptions and the figures are placeholders until the ranking and summarizing steps produce them.
- Designed with Google Stitch, then edited by hand.
