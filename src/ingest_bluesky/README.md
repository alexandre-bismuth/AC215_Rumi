# ingest_bluesky

Finds the Bluesky posts that comment on our papers, so a paper's page can show them in its discussion, as it shows Hacker News stories. A post is never an item of its own. For one **day** (`RUMI_DAY_KIND`, `rumi_common/days.py`: a UTC day when unset, an edition from 8:00 am Eastern the day before to 8:00 am on the day when the daily run sets it), it asks Bluesky for the posts that name our recent papers, keeps those worth reading, and writes them as `Item`s (kind `post`) and their links as `ItemLink`s (relation `discusses`). Then it reads again the posts it kept over the 21 days before, to remove those deleted since and update likes. `load_posts` loads them like any source's.

## Run

```bash
cd src/ingest_bluesky && uv run pytest --cov   # tests, no network
# Outside Docker, after ingest_papers has written the days it should match:
RUMI_DATA_DIR=../../data RUMI_DAY=2026-10-12 uv run python main.py
```

- **One command, two steps:** the day's new posts (`run_day`), then the kept posts of the 21 days before read again (`recheck`). The second rewrites those days' files: run `load_posts` on each of the 21 days after it.
- **`--refresh`** asks Bluesky again instead of reading saved answers, and first deletes the day's saved answers.
- **No papers to match** (an empty or wrong data folder): the run fails and writes nothing, since an empty day would make `load_posts` erase the day's posts.

## How Bluesky is read

[`app.bsky.feed.searchPosts`](https://github.com/bluesky-social/atproto/blob/main/packages/api/lexicons/app/bsky/feed/searchPosts.json) on `api.bsky.app`, with no account (checked 12/03; `public.api.bsky.app` refuses search):

- **One page per question.** Without an account, the next page (`cursor`) is refused with a 403, on purpose. So it asks narrow questions instead: the day's posts naming our papers' arXiv ids, 30 ids a question (`2610.14405 | 2610.14397 | ...`, "any of"; 40 ids is too long). A question with over 100 answers is split in two.
- **The search reads links too:** a post's link targets and its link card are searched, not only its text. On 10/12 this found every post that searching all of `arxiv.org`, `alphaxiv.org` and `huggingface.co` found (109), plus 20 more, in 4 questions instead of 97.
- **Profiles** (`app.bsky.actor.getProfiles`, 25 at a time) tell whether an account is automated. **`app.bsky.feed.getPosts`** (25 at a time) reads kept posts again.
- **Failures:** a timeout, a 429 or a 5xx is retried 4 times, waiting what `Retry-After` asks (at most 60 s). A 403 is not retried: the run stops before writing anything, and the posts already loaded stay. Bluesky has closed anonymous search at times.
- **Limits:** Bluesky calls these endpoints' limits "generous" and gives no number; none was hit.

## People's posts

- **Deleted posts:** Bluesky's [developer guidelines](https://github.com/bluesky-social/bsky-docs/blob/main/docs/support/developer-guidelines.md) ask every service to delete what an author deleted. Each run reads again every post kept over the 21 days before: a post missing from a successful answer, or now hidden from logged-out readers, is removed from its day's files, and `load_posts` on that day removes it from the database. A failed or doubtful answer (an error, no `posts`, a post that wasn't asked) changes nothing. So does one that would remove more than 5 posts and more than 20% of those asked: a safety bound, not a measured rate (0 of 28 removed on 10/31), since an answer that silently leaves out live posts would remove them for good. When it trips, look at the saved answers, then run again with `--refresh`; if the deletions are real, run with `--allow-removals`. A second run alone isn't enough: a lasting outage would look the same. Each run records how many posts it asked and removed in its manifest, so the real rate gets measured. Posts older than 21 days are not read again.
- **What is saved:** `raw/bluesky/<day>/` keeps Bluesky's answers unchanged, to reproduce a run. They hold more than Rumi shows: bios, avatars and post counts of every account found, the posts left out, and posts their authors deleted later (the recheck removes those from Rumi's files and database, not from `raw/`).

## Which posts are kept

A post is linked by the [shared linker](../common/rumi_common/links.py) (by URL or id; a post has no title, so never by title), and kept only if it is about one of our papers: there is no page to show it on otherwise. Then, in this order, it is left out if:

| Rule | What it is | Why |
|---|---|---|
| **Hidden** | The post or account carries a label that makes Bluesky hide it from logged-out readers: the author's `!no-unauthenticated`, a moderation label (`!hide`, `!warn`, `spam`, ...), adult content. Or the account is gone | Rumi's readers are logged out of Bluesky. Other labels (bridged accounts, `pet`) hide nothing |
| **Automated** | The account labels itself `bot`; or says it is a bot or a feed (in its description: "I'm a bot.", "a bot that posts", "automated updates", "posts generated automatically", an arXiv RSS address; or "bot" as a word of its name or handle); or posts more than 50 times a day and is at least 30 days old | Feeds that post every new paper repeat its title or abstract |
| **Bare link** | Fewer than 3 words of its own, besides links, hashtags, mentions, the paper's title and "paper", "new", "arXiv"; Chinese and Japanese count one word per 2 characters | "Wow arxiv.org/abs/..." tells a reader nothing the paper's page doesn't |

Reposts never come back from search. A summary written by a model is left out only if its account says so or posts like a feed.

### How the "automated" rule was chosen

Every account that posted an arXiv link on 10/12 (270) or a post about the papers of 10/09 (59, 34 in both): 295 accounts, labelled by hand as automated (192) or a person or an organisation run by people (103); 17 were unclear and are counted as labelled. Then checked, unchanged except one generalisation (any `arxiv.org/rss` address), on 84 other accounts from 11/17 to 11/19 (20 automated, 64 people).

| Rule | 10/12 sample: automated caught | people dropped | Held out: automated caught | people dropped |
|---|---|---|---|---|
| Self-label `bot` | 139 / 192 | 0 / 103 | 2 / 20 | 1 / 64 (labels itself `bot`) |
| Description, name, handle | 164 / 192 | 0 / 103 | 14 / 20 | 0 / 64 |
| **All three, and over 50 a day at 30 days or older** | **173 / 192** | **0 / 103** | **14 / 20** | **1 / 64** |
| The first version: any "bot", "automated", "RSS" or 🤖, or over 15 a day | 180 / 192 | 9 / 103 | 17 / 20 | 9 / 64 |

- **The first version dropped 9 people in each sample:** a professor posting 15 a day, bios with "🤖", "I am not a bot", "automated" in a research topic.
- **The posting rate:** below 40 a day each step catches a feed or two but drops as many people (the most active person: 37.6 a day). 40 is the lowest with no person dropped in either sample; 50 drops no one either and loses only two Hacker News title feeds, which the bare-link rule removes anyway.
- **An account under 30 days old has no rate:** a new account's one long thread is not a feed. No automated account in the samples was under 30 days old.
- **The cost:** two feeds of model-written summaries, at 21 and 27 posts a day, are kept (11 posts below). Catching them by rate would drop 5 of the 103 people.

## Measured: the papers of 2026-10-09

The days of 10/09 to 10/30, as editions (`RUMI_DAY_KIND=edition`), against the 112 papers of 10/09, read 12/03. The same rules on the same posts by UTC day keep the same 28:

| | |
|---|---|
| Posts naming our papers | 186 |
| Left out | 155 automated, 2 bare links, 1 hidden |
| **Kept** | **28**, on 12 days: 17 from people or organisations, 11 from two summary feeds |
| Our papers with a comment | **17 of 112 (15%)** |
| Links by method | `url` 26, `id_in_text` 2 (an id in a link card, or in a review site's link) |
| Links checked by hand | 28 of 28 right |
| Read again (`recheck` on 10/31) | 28 posts in 2 calls, 0 removed |
| Time | 88 questions, 15 s for the 22 days; recheck under a second |

- **What the 17 from people are,** read one by one: 6 a person's own take, 1 an author announcing their paper, 9 a summary in someone's words, 1 a review written by a model.
- **Why 21 days back** (how far back comments are looked for and read again; nothing to do with how long files are kept): of the 30 comments kept on 10/09's papers up to 12/03, 18 came within a week of the paper's day, 26 within two, 28 within three.
- **Most posts are machines':** 8 in 10 come from bots or feeds.

## Inputs and outputs

| Layer | Path | Content |
|---|---|---|
| reads | `normalized/items/arxiv/<day>.jsonl`, for the day and the 21 before it | our papers |
| raw | `raw/bluesky/<day>/searchPosts_<hash>.json`, `getProfiles_<hash>.json`, `getPosts_<hash>.json` | Bluesky's answers, unchanged, with the question and when it was asked |
| normalized | `normalized/items/bluesky/<day>.jsonl` | One `Item` per post kept: id `bluesky:<account>-<post>` (a hash when they don't fit an id), no title, `text` the comment as written, `url` the paper link it gives, `PostDetails` (handle, likes as points, replies as comments, the post's page) |
| derived | `derived/links/bluesky/<day>.jsonl` | One `ItemLink` per (post, paper) |
| manifest | `manifests/ingest_bluesky/<run_id>.json` | Parameters, papers read, output checksums, code version; one for the day, one for the recheck |

## Not covered

- A post naming a paper only by its title, a reply that doesn't repeat the link, a quote of a post about a paper.
- Announcements: they have no arXiv id. Bluesky's `url` search could find posts linking to an announcement's page.

## Code

| File | What it does |
|---|---|
| `main.py` | `run_day()`: papers → posts → links → rules → Items, ItemLinks → manifest. `recheck()`: kept posts read again |
| `rules.py` | Which papers a post is about, and which posts are left out |
| `bluesky_client.py` | The only code that calls Bluesky: questions of 30 ids, splitting, retries, stopping on 403, saving each answer |
| `tests/` | Invented posts and a fake Bluesky: the client, the rules, whole runs, recheck |
