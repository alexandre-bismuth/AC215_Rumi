# ingest_announcements

Brings the AI labs' announcements into Rumi. For one **day**, it reads what nine AI labs published, keeps only actual announcements (a release, a research result, a policy or safety statement), and writes each one as an `Item` of kind `announcement`, with its text cut into chunks. `index` then loads them like papers, so they are ranked, searched and chatted about.

## Run

```bash
docker build -f src/ingest_announcements/Dockerfile src   # the image, from the repository root
cd src/ingest_announcements && uv run pytest --cov   # tests, no network
RUMI_DATA_DIR=../../data RUMI_DAY=2026-12-02 uv run python main.py   # outside Docker
```

A re-run reads the saved feeds and pages instead of asking again; `--refresh` asks again.

## The labs

One line each in [`labs.py`](labs.py): adding a lab is one line.

| Source | Read from | Text from |
|---|---|---|
| `openai` | its RSS feed | the post's page |
| `deepmind`, `googleresearch`, `amazonscience`, `huggingface`, `mistral` | their RSS feeds | the post's page (Amazon's feed carries the text, but flattened: no paragraphs, headings run into sentences) |
| `microsoftresearch`, `nvidia` | their RSS feeds | the feed itself (`content:encoded`): no page is fetched |
| `anthropic` | its sitemap (it has no feed): the `/news/` and `/research/` pages changed since the window began | the post's page, which also gives its date and category |

**Apple Machine Learning Research is left out:** apple.com's site terms, which its pages link to, forbid any "robot" or "spider". Adding it back is one line (in `labs.py`'s comment), plus its name in the API's `SOURCE_NAMES`.

**A polite reader:** one request at a time, at least 1 s between two requests to a site (10 s for Amazon Science, as its robots file asks), each site's robots file obeyed, and a generic client name (`web.py`). All nine robots files allowed this on 12/03.

## Inputs and outputs

| | Path (under `data/`) | Content |
|---|---|---|
| Reads | the labs' feeds, sitemap and pages | |
| Reads | `normalized/items/<lab>/<day before>.jsonl` | what the day before showed, not shown again |
| Writes | `raw/<lab>/<day>/` | the feed (`feed.xml` or `sitemap.xml`) and pages (`pages/`), unchanged; `fetched.jsonl` says when each was read |
| Writes | `normalized/items/<lab>/<day>.jsonl` | one `Item` per announcement: id `<lab>:<slug>`, its `url`, its lead as `text`, `published_at` from the feed, no `details` |
| Writes | `derived/chunks/<lab>/<day>.jsonl` | its text in chunks, each with a section path (its headings, or the title before the first heading) |
| Writes | `derived/figures/<lab>/<day>.jsonl` | empty for now |
| Writes | `manifests/ingest_announcements/<run_id>.json` | per lab: posts seen, kept, left out by reason, chunks, seconds; the labs that failed |

**Empty is not failed.** A lab that answered and had nothing writes its three files, empty. A lab whose site failed writes nothing for the day and keeps the files of an earlier run; the other labs are written, and the step exits 1 at the end. A site has failed when its feed is missing or disallowed, when a page is unreachable after 3 tries, or when it refuses us (401, 403): a site that starts refusing is noticed, not read as a quiet day. A page that is gone (404, 410) or that robots disallows is skipped and counted.

## Which day

The posts published in the day's window (`rumi_common/days.py`: a UTC day, or the daily run's edition), **and in the window before**, unless the day before already wrote them. Feeds date some posts before they appear: Anthropic gives only a date (read as midnight UTC), and OpenAI rounds to the hour. Without the window before, a post dated 00:00 on the day of the run but put online after it would fall between two editions. It also catches up a lab that failed the day before. Run the days in order.

## Which posts are kept

Customer stories, partnerships and deals, interviews and podcasts, event recaps, people news (hires, awards, funding, offices) and guides are left out, before any page is fetched. **A customer story shown as news is worse than a missed minor post,** so every rule leaves out rather than keeps.

1. **The lab's own rules** (`labs.py`): addresses (`openai.com/business/`, Microsoft's podcasts, Amazon's `/news/`) and the categories the lab gives the post (OpenAI's, NVIDIA's, Anthropic's).
2. **The same rules for every lab** (`rules.py`): the title ("NVIDIA's Ian Buck: …" interviews, "recap", "appoints", "partnership", "acquires", "how to", …) and partnership verbs in the feed's own summary ("partners with", "Google and AIM launched").

Measured on posts labelled by hand. Groups: announcements (a release, a result, a statement); "C/I/E": customer stories, partnerships, interviews, events; "other": people news, guides, essays without a statement.

| Set | Posts | Announcements kept | C/I/E kept | Other kept | C/I/E among the kept |
|---|---|---|---|---|---|
| Development: Sep–Dec 2026, nine feeds, and Jun–Aug 2026, five feeds | 744 | 413/473 (87%) | 6/181 | 35/90 | 1.3% |
| Anthropic, 143 posts of its category pages | 143 | 94/101 (93%) | 1/24 | 4/18 | 1.0% |
| **Held out:** Mar–May 2026, five feeds, labelled before the rules ran | 272 | 149/163 (91%) | 13/54 | 11/55 | **7.5%** |

- **The held-out set misses the bar we set** (at most 3% C/I/E among the kept). Each season brings a new kind the feeds don't mark: in March to May, DeepMind's posts on scientists using Co-Scientist (6), a WeatherNext user story, and "Google Research at I/O" and "at The Check Up".
- **The miss rests on one label choice:** counted as research results, the six Co-Scientist posts bring it to 4.0%; with the four leaks I marked unclear set aside too, to 1.8% (3 of 163 kept).
- **What is missed** is mostly OpenAI's policy essays filed under "Company" and "Global Affairs", which also hold its partnerships and country deals.
- **Not measured on held-out data:** NVIDIA (18 posts, one GTC week), Microsoft Research (10), Amazon Science (16), Anthropic.

## Measured: the editions of 27 November to 3 December 2026

The nine labs, run on 12/03, editions in order:

| | |
|---|---|
| Posts | 59 distinct posts; 105 sightings, since a post can be read in its own window and again in the next edition's window before |
| Kept | 40 announcements: 0 to 13 a day |
| Left out (sightings) | 30 already shown the day before, 19 by category, 10 by address, 4 interviews, 2 under 500 characters (Anthropic's one-paragraph joint statement, read twice; OpenAI's copy of it is kept) |
| Chunks | 411: about 10 per announcement, median 263 tokens, at most 498 |
| Time | 62 to 79 s per edition; Anthropic takes 50 s of it (its sitemap's changed pages); Amazon Science's 10 s delay adds 10 s per post |
| Failures | none |

`index` loaded 12/02 (12 announcements from six labs, 136 chunks) with no change, and their pages open in the app, with related items from the same day.

## Design choices

- **Rules before any model call:** they cost nothing, never change between runs, and say why a post was left out.
- **The feed's summary as the lead** when it has one (80 characters or more): it is the lab's own sentences. Otherwise the post's first paragraphs that end a sentence (not a byline or a caption), cut to whole sentences, at most 600 characters.
- **One extractor for every lab:** the post is the smallest element of the page holding 85% of its long paragraphs' text, so a new lab needs no extractor of its own. A heading such as "Acknowledgements" or "Keep reading" ends the post once most of it has been read; before that ("Quick links" under a title), only its own box is left out.
- **Chunks like a paper's:** at most 512 tokens of the embedding model's own tokenizer, prefix included, as `process_papers` does; the token counts are the same.
- **Under 500 characters, no item:** the page didn't load, or holds no post.
- **Ids from the address:** the post's path without the prefix most of the lab's posts share (`id_root`: `openai.com/index/gpt-6` is `openai:gpt-6`), with `/` written `.` (`huggingface:allenai.molmo3`, `anthropic:research.honeytokens`). Two addresses never share an id; on OpenAI's feed, last segments alone collide three times. Letters, digits, `.`, `_`, `-`; cut to 100 characters with a hash of the address when longer.

## Code

| File | What it does |
|---|---|
| `main.py` | `run_day()`: each lab in turn: posts of the window → rules → text → Items and chunks → files and manifest |
| `labs.py` | the nine labs and their own rules |
| `rules.py` | which posts are not announcements |
| `web.py` | the only code that reads the sites: robots, delays, retries, saved answers |
| `feeds.py` | RSS feeds, the sitemap, a page's own date and category |
| `extract.py` | a post's sections and its lead |
| `chunking.py` | sections → chunks within the token budget |
| `tests/unit/` | a made-up web of labs: a whole day, a failed lab, the day before, the rules, the extractor, the chunker, the reader |
