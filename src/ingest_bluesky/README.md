# ingest_bluesky

Finds the Bluesky posts that comment on our papers, so a paper's page can show them in its discussion, as it shows Hacker News stories. A post is never an item of its own. For one **day**, it asks Bluesky for the posts that name our recent papers, keeps those worth reading, and writes them as `Item`s (kind `post`) and their links as `ItemLink`s (relation `discusses`). `load_posts` then loads them like any source's.

## Run

```bash
cd src/ingest_bluesky && uv run pytest --cov   # tests, no network
# Outside Docker, after ingest_papers has written the days it should match:
RUMI_DATA_DIR=../../data RUMI_DAY=2026-10-12 uv run python main.py
```

Run a day once its likes have settled, a day or two later: likes are read once, then saved. `--refresh` asks Bluesky again even if the day is saved; a post deleted since is then gone.

## How Bluesky is read

[`app.bsky.feed.searchPosts`](https://github.com/bluesky-social/atproto/blob/main/packages/api/lexicons/app/bsky/feed/searchPosts.json) on `api.bsky.app`, with no account (checked 12/03; `public.api.bsky.app` refuses search):

- **One page per question.** Without an account, the next page (`cursor`) is refused with a 403, on purpose. So it asks narrow questions instead: the posts of the day naming our papers' arXiv ids, 30 ids a question (`2610.14405 | 2610.14397 | ...`, "any of"; 40 ids is a question too long). A question with over 100 answers is split in two. With 21 days of papers (about 2,400 ids) a day should take about 80 questions, well under a minute: an estimate, not yet run.
- **The search reads links too:** a post's link targets and its link card are searched, not only its text. On 10/12 this found every post that searching all of `arxiv.org`, `alphaxiv.org` and `huggingface.co` found (109), plus 20 more, in 4 questions instead of 97.
- **Profiles** (`app.bsky.actor.getProfiles`, 25 at a time) tell whether an account is automated.
- **Limits and terms:** Bluesky calls these endpoints' limits "generous" and gives no number; none was hit. Its [developer guidelines](https://github.com/bluesky-social/bsky-docs/blob/main/docs/support/developer-guidelines.md) ask every service to delete content its author deleted: re-running a day with `--refresh` drops deleted posts. Bluesky has closed anonymous search at times: then the run fails with a 403 before writing anything, and the day's posts already loaded stay.

## Which posts are kept

A post is linked by the [shared linker](../common/rumi_common/links.py) (by URL or id; a post has no title, so never by title), and kept only if it is about one of our papers: there is no page to show it on otherwise. Then, in this order, it is left out if:

| Rule | Why |
|---|---|
| **Hidden:** its author asks not to be shown to logged-out readers (`!no-unauthenticated`), the post or account carries a moderation label, or the account is gone | Rumi's readers are logged out of Bluesky; Bluesky itself hides these from them |
| **Automated:** the account labels itself a bot, says it is automated (handle, name or description: "bot", "automated", "RSS", 🤖), or posts more than 15 times a day on average | Feeds that post every new paper, and summaries written by a model, repeat the abstract. Of 187 posts, 114 came from self-labelled bots; of the rest, their description caught 23 and only their rate 30 (feeds of 21 to 80 posts a day). The most active person posted 9 a day |
| **Bare link:** fewer than 3 words of its own, besides links, hashtags, mentions, the paper's title and "paper", "new", "arXiv" | "NCM arxiv.org/abs/..." tells a reader nothing the paper's page doesn't |

Reposts never come back from search; quote posts did not occur.

## Measured: the papers of 2026-10-09

The posts of 10/09 to 10/30 (the 21 days a post can find its paper) about the 112 papers of 10/09, read 12/03:

| | |
|---|---|
| Posts naming our papers | 187, from 48 accounts; none on 10/09 to 10/11 (arXiv lists a paper a few days after its day) |
| Left out | 167 automated, 2 bare links, 1 hidden |
| **Kept** | **17**, on 10 of the 22 days (below: what they are) |
| Our papers with a comment | **9 of 112 (8%)**; two have 5 and 4 |
| Links by method | `url` 15, `id_in_text` 2 (an id in a link card, or in a review site's link) |
| Links checked by hand | 17 of 17 right |
| Time | 88 questions for the 22 days, 14 s in all, no refusal |

- **What the 17 are,** read one by one: 6 a person's own take (an experience, an implementation, a recommendation), 1 an author announcing their paper, 9 a summary in someone's words (a curator, alphaXiv's account, a reader), and 1 a review written by a model (pith.science) that no rule catches.
- **Why 21 days back:** of the comments kept on 10/09's papers up to 12/03, 8 of 18 came within a week of the paper's day, 15 within two, 17 within three. It also matches how long passages are kept.
- **Most posts are machines':** 9 posts in 10 come from bots or feeds. Without the rules, every paper would show "discussed" for an automatic listing.

## Inputs and outputs

| Layer | Path | Content |
|---|---|---|
| reads | `normalized/items/arxiv/<day>.jsonl`, for the day and the 21 before it | our papers |
| raw | `raw/bluesky/<day>/searchPosts_<hash>.json`, `getProfiles_<hash>.json` | Bluesky's answers, unchanged, with the question and when it was asked |
| normalized | `normalized/items/bluesky/<day>.jsonl` | One `Item` per post kept: id `bluesky:<account>-<post>`, no title, `text` the comment as written, `url` the paper link it gives, `PostDetails` (handle, likes as points, replies as comments, the post's page) |
| derived | `derived/links/bluesky/<day>.jsonl` | One `ItemLink` per (post, paper) |
| manifest | `manifests/ingest_bluesky/<run_id>.json` | Parameters, papers read, output checksums, code version |

## Not covered

- A post naming a paper only by its title, a reply that doesn't repeat the link, a quote of a post about a paper.
- Announcements: they have no arXiv id. Bluesky's `url` search could find posts linking to an announcement's page.

## Code

| File | What it does |
|---|---|
| `main.py` | `run_day()`: papers → posts → links → rules → Items, ItemLinks → manifest |
| `bluesky_client.py` | The only code that calls Bluesky: questions of 30 ids, splitting, retries on 429 and 5xx, stopping on 403, saving each answer |
| `tests/` | Made-up posts and a fake Bluesky: the client, the rules, and a whole run, then a re-run from what was saved |
