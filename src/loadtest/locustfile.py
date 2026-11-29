"""One researcher's day on Rumi, for Locust: save a profile, then open the front page, open papers,
vote, and search. /search is the main load: each call embeds the profile, then searches Postgres.

Never calls /context-search or POST /digest/texts: both call Gemini, which is paid.

    uv run locust -f locustfile.py --host http://localhost:9000          # with Locust's web page
    ./run.sh                                                             # headless, with the report

The API must run with SIGN_IN=optional (make app does): every simulated user is then the
development user, so they share one profile and one set of votes.
"""

import random

from locust import HttpUser, between, tag, task

# Profiles in the words a researcher types at onboarding, varied so each search embeds new text.
PROFILES = [
    "I study accent classification, and whether it generalizes across corpora.",
    "Cheaper LLM inference for long contexts: KV-cache memory, prefix caching, sparse attention.",
    "Retrieval-augmented generation and evaluating large language models on scientific questions.",
    "Reinforcement learning for reasoning in language models, and what it does to their reasoning.",
    "Multilingual speech recognition on small devices, with little labelled data.",
]


class Researcher(HttpUser):
    # Seconds between two actions: a person reads before the next click.
    wait_time = between(1, 3)

    def on_start(self):
        self.profile = random.choice(PROFILES)
        self.client.post("/profile", json={"interests": self.profile, "weekly_email": False})
        self.papers = []

    @tag("day")
    @task(2)
    def front_page(self):
        with self.client.get("/digest", catch_response=True) as response:
            if response.ok:
                self.papers = [card["id"] for card in response.json()["relevant"]]

    @tag("day")
    @task(2)
    def open_paper(self):
        if self.papers:
            # One name for every paper, so the report has one row instead of one per id.
            self.client.get(f"/items/{random.choice(self.papers)}", name="/items/{id}")

    @tag("day")
    @task(1)
    def vote(self):
        if self.papers:
            vote = random.choice(["up", "down"])
            self.client.post(
                "/feedback", json={"item_id": random.choice(self.papers), "vote": vote}
            )

    @tag("day", "search")
    @task(3)
    def search(self):
        self.client.post("/search", json={"q": self.profile, "limit": 10})
