"""The example front page that the landing page shows signed-out visitors, made from the example
day (ADR 0037) with the real search.

An example researcher follows three topics. Each topic is searched in the day's papers; each
paper goes to the topic it matches best, and the best papers fill the page, taking each topic in
turn. Only arXiv's metadata is kept (CC0): title, authors, category, the abstract's first
sentence. A paper's figure is only its address on arXiv (FIGURES): the visitor's browser loads
it from there, as on the signed-in front page. The page is fixed: the frontend reads the file,
so the landing never calls the API.

Needs the database with the example day, and the embed service (README, Setup). Run again when
the example day or the topics change:
    uv run python example_front_page.py > ../frontend/components/landing/example-day.json
"""

import json
import re
from datetime import date

import search
from search_client import MIN_SCORE

DAY = date(2026, 10, 9)
SIZE = 7  # the lead story and a grid of six
# The example researcher's topics: the name shown, and the text searched.
TOPICS = {
    "Retrieval and embeddings": "Dense retrieval, embedding models, late interaction and"
    " reranking for search over documents.",
    "LLM evaluation": "Benchmarks and evaluation of language models: LLM judges, rubrics and"
    " measuring agreement with people.",
    "Reasoning and RL": "Reinforcement learning to improve the reasoning of language models:"
    " verifiable rewards, on-policy distillation and self-correction.",
}

# Each picked paper's Figure 1 on arXiv, as process_papers reads it (arxiv_html.figures): the
# example day's database has no figures table. A paper not here has no figure with an address
# (none in its HTML, or one drawn inline), and its card is a text story.
ARXIV = "https://arxiv.org/html"
FIGURES = {
    "arxiv:2610.13744": f"{ARXIV}/2610.13744v1/fig_loc_twin4_17b_scaleup_v2.svg",
    "arxiv:2610.13277": f"{ARXIV}/2610.13277v1/motivation_joanna.svg",
    "arxiv:2610.13627": f"{ARXIV}/2610.13627v1/evaluation_overview.svg",
    "arxiv:2610.13672": f"{ARXIV}/2610.13672v1/intro_left.png",
    "arxiv:2610.13057": f"{ARXIV}/2610.13057v1/pch_2_largerfont.png",
}

PAPERS = """
SELECT item_id, title, abstract, url, details FROM items WHERE item_id = ANY(%s)
"""


def first_sentence(abstract: str) -> str:
    """The abstract's first sentence, as the product shows until summaries are generated."""
    text = " ".join(abstract.split())
    return re.split(r"(?<=[.!?])\s+(?=[A-Z])", text, maxsplit=1)[0]


def pick(matches: dict[str, dict[str, float]]) -> list[tuple[str, str]]:
    """(paper, topic) pairs for the page: each paper under its best topic, then the topics in
    turn, each giving its best paper left. matches: by topic, each paper's best score."""
    best = {}
    for topic, scores in matches.items():
        for paper, score in scores.items():
            if score > best.get(paper, ("", 0))[1]:
                best[paper] = (topic, score)
    queues = {topic: sorted((p for p in best if best[p][0] == topic), key=lambda p: -best[p][1])
              for topic in matches}  # fmt: skip
    picked = []
    while len(picked) < SIZE and any(queues.values()):
        for queue in sorted(queues.values(), key=lambda q: -best[q[0]][1] if q else 0):
            if queue and len(picked) < SIZE:
                paper = queue.pop(0)
                picked.append((paper, best[paper][0]))
    return picked


def main() -> None:
    matches = {}
    for topic, text in TOPICS.items():
        scores = {}
        for result in search.search(text, search.CANDIDATES, DAY):  # best chunk first
            if result.score >= MIN_SCORE:
                scores.setdefault(result.item_id, result.score)
        matches[topic] = scores
    picked = pick(matches)
    with search.connect() as conn:
        rows = {r["item_id"]: r for r in conn.execute(PAPERS, ([p for p, _ in picked],))}
        papers = conn.execute("SELECT count(*) FROM items WHERE day = %s", (DAY,)).fetchone()
    items = []
    for paper, topic in picked:
        row, details = rows[paper], rows[paper]["details"]
        items.append({
            "id": paper,
            "title": " ".join(row["title"].split()),
            "first_author": details["authors"][0],
            "other_authors": len(details["authors"]) - 1,
            "category": details["primary_category"],
            "summary": first_sentence(row["abstract"]),
            "topic": topic,
            "url": row["url"],
            "figures": [{"url": FIGURES[paper]}] if paper in FIGURES else [],
        })  # fmt: skip
    topics = [{"name": t, "count": sum(i["topic"] == t for i in items)} for t in TOPICS]
    page = {"day": DAY.isoformat(), "papers": papers["count"], "topics": topics, "items": items}
    print(json.dumps(page, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
