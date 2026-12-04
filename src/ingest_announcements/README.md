# ingest_announcements

Brings the AI labs' announcements into Rumi. For one **day**, it reads what eight labs published, keeps only actual announcements (a release, a research result, a policy or safety statement), and writes each one as an `Item` of kind `announcement`, with its text cut into chunks. `index` then loads them like papers, so they are ranked, searched and chatted about.

## Run

```bash
docker build -f src/ingest_announcements/Dockerfile src   # the image, from the repository root
cd src/ingest_announcements && uv run pytest --cov   # tests, no network
# Outside Docker, with the Gemini key in ../secrets (see "Which posts are kept"):
LLM_KEY_FILE=../../../secrets/llm-service-account.json RUMI_DATA_DIR=../../data RUMI_DAY=2026-12-02 uv run python main.py
```

A re-run of a day reads the saved feeds, pages and Gemini answers, and asks only for what is missing: a saved answer is never replaced. Asking a site again a day later could only lose posts that have left its feed, and the next edition's window before already catches posts that appeared late.

## The labs

One line each in [`labs.py`](labs.py): adding a lab is one line, and `on=False` keeps a lab's line without reading it.

**The rule:** a lab is read only if (1) its robots file allows the paths we read, and (2) the terms that govern its news or research site don't forbid automated reading of it. A published feed is read as an invitation to automated readers, for what the feed holds. Some labs' product terms (for their chatbot or API) also cover "associated websites" and ban scraping. We note those, but don't read them as a ban on reading a public newsroom whose robots file allows it. **That reading is our judgment, not a fact.** Alexandre decided the list on 12/03: every lab but Apple. Amazon's terms answered only later that day and forbid robots too, so it is off pending his word.

Read on 12/03; each robots file is at the site's `/robots.txt`.

| Lab | Read from | Robots file | Terms that govern the site | What they say (our words) | Basis |
|---|---|---|---|---|---|
| `openai` | RSS feed, then the post's page | allows all | [Terms of Use](https://openai.com/policies/terms-of-use/) | product terms covering "associated websites"; no automated extraction of data | kept: **product terms mention websites**; a public feed and an open robots file |
| `deepmind` | RSS feed, then the page | allows all | [Google Terms](https://policies.google.com/terms) | automated access banned only against the site's robots instructions | kept |
| `googleresearch` | RSS feed, then the page | allows all | [Google Terms](https://policies.google.com/terms) | as DeepMind | kept |
| `microsoftresearch` | RSS feed (the full post) | allows the blog | [Terms of Use](https://www.microsoft.com/en-us/legal/terms-of-use) | no ban on reading public pages; copies for personal, non-commercial use | kept |
| `nvidia` | RSS feed (the full post) | allows all, with `Content-Signal: ai-train=yes, search=yes, ai-input=yes` (updated 10/20) | [Terms of Service](https://www.nvidia.com/en-us/about-nvidia/terms-of-service/) | bans robots and scrapers on its sites | kept: the blog's own robots signal is newer and more specific |
| `huggingface` | RSS feed, then the page | allows all | [Terms of Service](https://huggingface.co/terms-of-service) | nothing on automated reading | kept |
| `mistral` | RSS feed, then the page | allows all | [Consumer terms](https://legal.mistral.ai/terms) | product terms; no extraction from "Mistral AI Products" | kept: **product terms mention websites** |
| `anthropic` | its sitemap (no feed): `/news/` and `/research/` pages changed since the window began; the page gives its date and category | allows all | [Consumer Terms](https://www.anthropic.com/legal/consumer-terms) | product terms covering "associated websites"; no crawling, scraping or bot access | kept: **product terms mention websites** |
| `amazonscience` | (RSS feed, then the page) | allows all, 10 s crawl delay | [Conditions of Use](https://www.amazon.com/gp/help/customer/display.html?nodeId=508088), linked from its footer | the license excludes robots and data-gathering tools | **off** (12/03): the terms name robots; nothing more specific allows them; put to Alexandre |
| `apple` | (RSS feed) | allows all | [Site terms](https://www.apple.com/legal/internet-services/terms/site.html), linked from its footer | no robot, spider or page-scraping access | **off** (Alexandre, 12/03) |

**A polite reader** (`web.py`):
- one request at a time, at least 1 s between two requests to a site, or more if its robots file asks. A crawl delay over 30 s fails the lab: we couldn't read it politely within a run.
- each site's robots file obeyed, on every address a redirect leads to;
- only https addresses on the lab's own hosts (its feed's host, unless `hosts` says more). A link to another site, or a redirect there, is skipped and counted.
- at most 10 MB and 60 s an answer;
- a generic client name.

**What Rumi keeps and shows from an announcement:**
- **Shown on every card and page:** its title, its lead, its lab's name, its date and a link to the post. The lead is the lab's own summary from its feed, or the post's first sentences, at most 600 characters.
- **In the database:** the post's text in passages, for search and for the chat. The chat quotes a passage with a link to the post.
- **In the bucket, unchanged and for good:** the feeds and pages as read, in `raw/`.

## Inputs and outputs

| | Path (under `data/`) | Content |
|---|---|---|
| Reads | the labs' feeds, sitemap and pages | |
| Reads | `normalized/items/<lab>/<day before>.jsonl`, `<day after>.jsonl` | what the day before showed, not shown again; what the day after holds, left there |
| Reads | `manifests/ingest_announcements/` | whether the day before ran (see "Which day") |
| Writes | `raw/<lab>/<day>/` | the feed (`feed.xml` or `sitemap.xml`) and pages (`pages/`), unchanged; `fetched.jsonl` says when each was read; `gemini.jsonl`, Gemini's answers |
| Writes | `normalized/items/<lab>/<day>.jsonl` | one `Item` per announcement: id `<lab>:<slug>`, its `url`, its lead as `text`, `published_at` from the feed, its type in `details` (`AnnouncementDetails`: release, research or policy) |
| Writes | `derived/chunks/<lab>/<day>.jsonl` | its text in chunks, each with a section path (its headings, or the title before the first heading) |
| Writes | `derived/figures/<lab>/<day>.jsonl` | empty for now |
| Writes | `manifests/ingest_announcements/<run_id>.json` | per lab: posts seen, kept, left out by reason, chunks, seconds; Gemini's calls, failed calls, tokens and seconds |

**Empty is not failed.** A lab that answered and had nothing writes its three files, empty.

A lab that failed writes nothing for the day, so the files of an earlier run stay as they were: a re-run never replaces a loaded day with an empty one. A lab has failed when:
- its feed is missing, disallowed, or not a feed (an error page served as a success is not saved, and the next run asks again);
- a page is unreachable after 3 tries;
- it refuses us (401, 403). A site that starts refusing is noticed, not read as a quiet day.
- Gemini could not be asked (no credentials) or kept failing. A customer story shown as news is worse than an announcement that arrives with a later run, which looks again (see below).
- its new day would lose items its day already holds (a re-run that found an empty feed, say), unless `--allow-shrink` is given.

The other labs are written, and the step exits 1 at the end. A post is skipped and counted, without failing its lab, when: its page is gone (404, 410) or disallowed; its address is on another site or has no path; or it appears twice in the feed.

## Which day

The posts published in the day's window (`rumi_common/days.py`: a UTC day, or the daily run's edition), **and in the window before**, unless the day before already wrote them.
- **Late posts:** feeds date some posts before they appear. Anthropic gives only a date (read as midnight UTC), and OpenAI rounds to the hour. Without the window before, a post dated 00:00 on the day of the run but put online after it would fall between two editions.
- **Catching up:** it also picks up a lab that failed the day before.
- **Run the days in order, once per edition.** The step refuses a day whose day before never ran, unless `--first-day` is given (the first day, or a gap meant): skipping a day would lose its posts for good. An item is in one day's file only. A day skips what the day before already wrote, and a re-run of an older day skips what the day after already holds. Don't use the comment sources' pattern of running the day before again with `--refresh`: there is no `--refresh` here.

## Which posts are kept

Customer stories, partnerships and deals, interviews and podcasts, event recaps, people news (hires, awards, funding, offices) and guides are left out, before any page is fetched. **A customer story shown as news is worse than a missed minor post.**

1. **The lab's own rules** (`labs.py`): addresses (`openai.com/business/`, Microsoft's podcasts) and the categories the lab gives the post (OpenAI's, NVIDIA's, Anthropic's).
2. **The same rules for every lab** (`rules.py`): the title ("NVIDIA's Ian Buck: …" interviews, "recap", "appoints", "partnership", "acquires", "how to", …) and partnership verbs in the feed's own summary ("partners with", "Google and AIM launched").
3. **Gemini Flash-Lite** (`classify.py`) reads each remaining post's title and the feed's summary, and nothing else. **The job's account needs the Vertex AI User role before the job is switched on:** without credentials, every lab Gemini is asked about fails each day and writes nothing, and the step exits 1 every day. It answers one type: release, research, policy, customer story, partnership, interview, event, people, guide or other. Only the first three go on, and the type is kept with the item.
   - **Hugging Face's feed has no summaries:** its posts are typed from the title alone.
   - **A post Gemini answers without a type** (a refusal, an empty or malformed answer) is left out as "other" and logged with its address, if Gemini typed other posts in the run; otherwise Gemini is taken to be down and the lab fails. The answer is saved, so the post never fails its lab again.
   - **Saved answers are tied to the model and the prompt:** after a change, a re-run asks again.
   - **The rules read titles with format characters and combining marks removed** (zero-width, direction marks, tags), so none can hide a word. Look-alike letters from other scripts (a Cyrillic "а") are not folded: the Gemini check behind the rules catches what they let through, for every lab but Anthropic.
   - **Not asked for Anthropic:** its own categories already leave out its partnerships and company news (1.0% leaked, below). They also give the type: Models and Product, release; Policy, Security and Safeguards, policy; `/research/`, research. The only Gemini test on Anthropic used titles rebuilt from the addresses, and it lost announcements for no gain.

**Measured on posts labelled by hand.** "C/I/E" means customer stories, partnerships, interviews and events. "Other" means people news, guides, and essays without a statement.
- **The bar,** written before the held-out labels: C/I/E at most 3% of the posts kept, and at least 75% of announcements kept.
- **The prompt** was written once, never tuned, and run on March–May once. But I wrote it after seeing March–May's leaks: its customer-story line names their kind. So March–May is development data for the prompt. The held-out check is **December–February**, labelled before anything ran on it, then run once with the rules and the prompt frozen.

| Set | Posts | Step | Announcements kept | C/I/E kept | Other kept | C/I/E among the kept |
|---|---|---|---|---|---|---|
| Sep–Dec 2026, nine feeds (rules made here) | 462 | rules | 260/283 (92%) | 3/133 | 13/46 | 1.1% |
| | | + Gemini | 239/283 (84%) | 0/133 | 9/46 | 0.0% |
| Jun–Aug 2026, five feeds (rules fixed here) | 282 | rules | 153/190 (81%) | 3/48 | 22/44 | 1.7% |
| | | + Gemini | 145/190 (76%) | 2/48 | 11/44 | 1.3% |
| Mar–May 2026, five feeds (held out for the rules; seen before the prompt was written) | 272 | rules | 149/163 (91%) | 13/54 | 11/55 | **7.5%** |
| | | + Gemini | 143/163 (88%) | 2/54 | 5/55 | 1.3% |
| **Held out: Dec 2025–Feb 2026, five feeds** | 189 | rules | 105/123 (85%) | 3/36 | 9/30 | **2.6%** |
| | | **+ Gemini** | **97/123 (79%)** | **0/36** | 3/30 | **0.0%** |
| Anthropic: 143 posts of its category pages (titles from the addresses, no summary) | 143 | rules | 94/101 (93%) | 1/24 | 4/18 | 1.0% |
| | | + Gemini on the title alone (not used) | 73/101 (72%) | 1/24 | 1/18 | 1.3% |

- **Rules alone pass in one season and fail in another.** December–February: 2.6%. March–May: 7.5%, from a kind the feeds don't mark: DeepMind's posts on scientists using Co-Scientist (6), a WeatherNext user story, and "Google Research at I/O" and "at The Check Up". Gemini keeps every set under the bar.
- **Recall is the price, close to the bar:** 79% on December–February and 76% on June–August, against at least 75%.
- **What Gemini costs:**
  - **Announcements:** it types some research done with partners as a customer story (Google Research's GenFocal, health screening, the bird-sound model), and some of OpenAI's engineering posts about its own teams ("Scaling PostgreSQL", "How we used Codex to ship Sora"). It also drops some reports ("State of Open Source").
  - **One line of the prompt decides most of this:** "including scientists using a lab's tool in their own work" makes such posts customer stories. Whether they are is Alexandre's call. Without that line, more announcements would be kept and the Co-Scientist kind would come back; that is not measured.
  - **Calls:** about 440 input tokens and 12 output tokens each (no thinking), 0.7 s per call. About 5 calls a day, about $0.001 a day at list price.
- **Not measured on held-out data:** NVIDIA (18 posts, one GTC week), Microsoft Research (10), Anthropic.

## Measured: the editions of 27 November to 3 December 2026

Run on 12/03 with rules only, editions in order, before Amazon was turned off. The run with Gemini reused the saved pages.

| | |
|---|---|
| Posts | 59 distinct posts; 105 sightings, since a post can be read in its own window and again in the next edition's window before |
| Kept, rules only | 40 announcements: 0 to 13 a day |
| Kept, with Gemini | 36. It dropped NVIDIA's partner roundup and a Hugging Face tutorial (right), and Google Research's GenFocal and Hugging Face's open-source report (wrong). 38 calls in 7 days |
| Left out (sightings, rules) | 30 already shown the day before, 19 by category, 10 by address, 4 interviews, 2 under 500 characters (Anthropic's one-paragraph joint statement, read twice; OpenAI's copy of it is kept) |
| Chunks | 411: about 10 per announcement, median 263 tokens, at most 498 |
| Time | 62 to 79 s per edition, 50 s of it Anthropic's changed pages |
| Failures | none |

`index` loaded 12/02 (12 announcements from six labs, 136 chunks) with no change, and their pages open in the app, with related items from the same day.

## Design choices

- **Rules before Gemini:** they cost nothing, never change between runs, and say why a post was left out. Gemini sees only the posts they keep, so about 5 calls a day.
- **The feed's summary as the lead** when it has one (80 characters or more): it is the lab's own sentences. Otherwise the post's first paragraphs that end a sentence (not a byline or a caption), cut to whole sentences, at most 600 characters.
- **One extractor for every lab:** the post is the smallest element of the page holding 85% of its long paragraphs' text, so a new lab needs no extractor of its own. A heading such as "Acknowledgements" or "Keep reading" ends the post once most of it has been read. Before that ("Quick links" under a title), only its own box is left out.
- **Chunks like a paper's:** at most 512 tokens of the embedding model's own tokenizer, prefix included, as `process_papers` does; the token counts are the same.
- **Under 500 characters, no item:** the page didn't load, or holds no post.
- **Ids from the address:**
  - The post's path, without the prefix most of the lab's posts share (`id_root`), with `/` written `.`: `openai.com/index/gpt-6` is `openai:gpt-6`; others give `huggingface:allenai.molmo3` and `anthropic:research.honeytokens`.
  - Two addresses never share an id. On OpenAI's feed, last segments alone collide three times.
  - A path whose segments hold anything but letters, digits, `_` and `-` gets a hash of the path: "/a.b" and "/a/b" would otherwise be one id. So does an id longer than 100 characters, which is cut first.
  - The query string is not part of the id: no lab's posts differ only by it.

## Troubleshooting

- **A post Gemini can never type keeps failing its lab** (only when no other post of the run was typed): add its line to `raw/<lab>/<day>/gemini.jsonl` by hand, with the fields of the other lines and `"type": "other"` (or its real type), then run the day again.
- **To withdraw a post** (a lab took it down, or it should never have shown):
  - **Read from its page:** delete its saved page under `raw/<lab>/<day>/pages/` and run the day again with `--allow-shrink`. The page is asked again, answers 404, and the post is skipped.
  - **Full-post feeds** (Microsoft Research, NVIDIA): the text comes from the saved `feed.xml`. Either delete it, so the feed is asked again: that also drops every other post that has left the live feed since, which is why `--allow-shrink` is needed. Or remove the post's `<item>` from the saved feed by hand, which keeps the others but makes the raw file no longer the site's answer.
  - **Then run `index`** for that day.
- **The day before never ran:** run it first, or pass `--first-day` if the gap is meant.

## Code

| File | What it does |
|---|---|
| `main.py` | `run_day()`: each lab in turn: posts of the window → rules → Gemini → text → Items and chunks → files and manifest |
| `labs.py` | the labs and their own rules |
| `rules.py` | which posts are not announcements, by address, category, title and summary |
| `classify.py` | the type Gemini gives a post, from its title and summary |
| `web.py` | the only code that reads the sites: robots, delays, retries, saved answers |
| `feeds.py` | RSS feeds, the sitemap, a page's own date and category |
| `extract.py` | a post's sections and its lead |
| `chunking.py` | sections → chunks within the token budget |
| `tests/unit/` | a made-up web of labs and a stand-in for Gemini: a whole day; re-runs that must leave a day's files as they were (a lab that fails, Gemini down, an error page for a feed, posts gone from the feed); the days before and after; repeated and foreign addresses; Gemini's answers and failures; the rules, the extractor, the chunker, the reader (redirects, robots, size) |
