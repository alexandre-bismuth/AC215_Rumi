# GitHub, Notion and Slack apps

Rumi connects these accounts through OAuth, as one-shot imports (`src/api/connect.py`). Each needs an app made once by a project owner. Its client id and secret go in Secret Manager as `rumi-<provider>-oauth`. The next deploy of the api then offers that account. Until then the account isn't shown, and nothing fails.

Each app sends users back to `/connect/<provider>/callback` on two sites: the live frontend and `http://localhost:3000`.

## All three at once

```bash
bash src/api/oauth-apps/setup.sh
```

It runs the steps below in order: for each app, it opens the page to click through, says what to fill in, then stores the keys. An app already set up is skipped, so it is safe to run again. Each step can also be run alone, as below.

The scripts need `gcloud`, signed in as a project owner of `rumi-ac215`. Each one does three things:
- **Creates the secret**, if it doesn't exist yet, in us-east4.
- **Grants access:**
  - `rumi-api` can read the secret's value.
  - `github-deploy` can only see that it exists.
- **Adds the value as a new version**, and never prints it.

It can also save a copy in `../secrets/<provider>-oauth.json`, for `make app`.

## GitHub: a GitHub App

```bash
python3 github.py
```

This is GitHub's manifest flow, from `github-manifest.json`. The script opens GitHub with the app already filled in:
- **Permissions:** Contents: read and Metadata: read. Nothing else, and no webhook.
- **Callback URLs:** the two above.
- **Setup URL:** `/connect/github` on the live site. After a user installs the app or changes its repositories, GitHub sends them there.
- **Public:** anyone can install it.

On GitHub, check the name (names are unique on GitHub), then create the app. The script keeps the client id, the client secret and the app's slug. It drops the private key, which Rumi never uses.

## Notion: a public integration

1. **Create it:** open <https://www.notion.so/profile/integrations>, choose **New integration**, and set:
   - **Type:** Public.
   - **Name:** Rumi.
   - **Website:** the live frontend.
   - **Privacy policy:** its `/privacy` page.
   - **Terms of use:** its `/terms` page.
   - **Redirect URIs:** the two callbacks above, ending in `/connect/notion/callback`.
2. **Capabilities:** tick **Read content** only. Choose **No user information**.
3. **Store the keys:** on the **Configuration** tab, copy the OAuth client id and secret, then run:

   ```bash
   ./notion.sh
   ```

   It asks for the id, then the secret, without showing the secret as you paste it.

No review by Notion is needed before people can connect it.

## Slack: an app from a manifest

1. **Create it:** at <https://api.slack.com/apps>, choose **Create New App**, then **From a manifest**. Pick a workspace, and paste `slack-manifest.yaml`.
   - The app uses a user token only, with three scopes: `search:read`, `channels:read` and `groups:read`.
   - Its tokens rotate, so one that Rumi didn't get to revoke expires in 12 hours.
2. **Open it to every workspace:** go to **Manage Distribution** and choose **Activate Public Distribution**. The manifest can't turn this on.
   - Slack asks for HTTPS redirect URLs. If it refuses the `http://localhost` one, remove it from the app. Slack then works on the live site only.
3. **Store the keys:** on **Basic Information**, copy the Client ID and Client Secret, then run:

   ```bash
   ./slack.sh
   ```

Slack treats apps outside its Marketplace as meant for development and testing. Its rules also limit storing what its API returns. Check them before a wide launch.

## Then

The next deploy of the api offers each account whose secret exists (`.github/workflows/deploy-app.yml`). To deploy now without a code change, run **Deploy app** by hand in GitHub Actions.

To change an app's secret, run its script again. It adds a version, and the next deploy uses it.
