"""Tests for the home's logic (home.py): fallback texts, why a pick is shown, the front page's
counts and filters, and Gemini's headlines, with the database (fake_home) and Gemini replaced."""

import json

import home
import invites
import llm
import pytest
import search_client
from models import Item, Profile, User

ADA = User(id="uid-ada", email="ada@example.com")
RETRIEVAL = home.Topic(id="retrieval", name="Retrieval and embeddings")
EVALUATION = home.Topic(id="evaluation", name="Evaluation")
pytestmark = pytest.mark.usefixtures("fake_accounts")


def paper(item_id="arxiv:2610.00001", **fields) -> Item:
    return Item(id=item_id, kind="paper", source="arxiv", url="https://arxiv.org/abs/2610.00001",
                section="relevant", category="cs.CL", title="A title", authors=["A."],
                summary="First sentence. Second one.", description="", abstract="An abstract.",
                **fields)  # fmt: skip


@pytest.fixture
def ada_with_profile(fake_home, monkeypatch):
    """Ada has a profile, so the mock search returns the six example "relevant" items: five
    papers and an announcement."""
    monkeypatch.setattr(home.accounts, "get_profile", lambda user_id: Profile(interests="x"))
    return fake_home


def test_first_sentence_is_the_summary_until_gemini_writes_one():
    assert home.first_sentence("We study X. Then Y.") == "We study X."
    assert (
        home.first_sentence("A model, e.g. one with  \n spaces.")
        == "A model, e.g. one with spaces."
    )
    assert home.first_sentence("Ends with 3.5 points. Next") == "Ends with 3.5 points."


def test_why_prefers_a_followed_topic_then_the_closest_passage():
    assert home.why(paper(), [RETRIEVAL, EVALUATION]) == "You follow Retrieval and embeddings."
    reason = paper(reason_short="Closest passage: 3 Method > 3.2 Loss")
    assert home.why(reason, []) == "Close to your research description, in “3.2 Loss”."
    title_block = paper(reason_short="Closest passage: the title block")
    assert home.why(title_block, []) == "Close to your research description."
    assert (
        home.why(paper(reason_short="Placeholder: x"), []) == "Close to your research description."
    )


def test_cards_use_written_texts_else_the_title_and_first_sentence(fake_home):
    fake_home.texts["arxiv:2"] = ("A headline", "A summary.")
    plain, written = home.cards(ADA, [paper("arxiv:1"), paper("arxiv:2")])
    assert (plain.headline, plain.summary) == ("A title", "First sentence.")
    assert (written.headline, written.summary) == ("A headline", "A summary.")
    assert plain.source == "arxiv" and plain.why is None and not plain.saved


def test_the_front_page_without_a_profile_is_empty(fake_home):
    page = home.front_page(ADA)
    assert not page.has_profile and page.relevant == [] and page.sources == []


def test_the_front_page_counts_sources_and_topics_then_filters(ada_with_profile):
    ada_with_profile.follows[ADA.id] = [EVALUATION, RETRIEVAL]
    ada_with_profile.on |= {"arxiv:2506.05176": ["retrieval"], "arxiv:2112.01488": ["retrieval"],
                            "arxiv:2211.13308": ["evaluation", "retrieval"]}  # fmt: skip
    page = home.front_page(ADA)
    assert len(page.relevant) == 6 and page.has_profile
    assert page.sources == [home.Source(id="arxiv", name="arXiv", count=5),
                            home.Source(id="openai", name="OpenAI", count=1)]  # fmt: skip
    assert [(t.name, t.count) for t in page.topics] == [("Evaluation", 1),
                                                       ("Retrieval and embeddings", 3)]  # fmt: skip
    assert page.relevant[0].why == "You follow Retrieval and embeddings."

    by_topic = home.front_page(ADA, topic="retrieval")
    assert [c.id for c in by_topic.relevant] == ["arxiv:2506.05176", "arxiv:2112.01488",
                                                 "arxiv:2211.13308"]  # fmt: skip
    assert by_topic.topics == page.topics  # the counts don't change with the filter
    assert home.front_page(ADA, source="github").relevant == []
    assert len(home.front_page(ADA, source="arxiv").relevant) == 5
    assert [c.kind for c in home.front_page(ADA, source="openai").relevant] == ["announcement"]


def test_the_front_page_sends_no_hot_score(ada_with_profile):
    """With few readers, an item's hot score could tell one reader what another saved."""
    assert all("hot" not in card for card in home.front_page(ADA).model_dump()["relevant"])


def test_no_texts_are_pending_without_gemini(ada_with_profile):
    assert home.front_page(ADA).texts_pending == []


def test_texts_are_pending_for_picks_without_them(ada_with_profile, monkeypatch):
    monkeypatch.setattr(llm, "available", lambda use, user_id=None: True)
    ada_with_profile.texts["arxiv:2506.05176"] = ("Written", "Already.")
    pending = home.front_page(ADA).texts_pending
    assert len(pending) == 5 and "arxiv:2506.05176" not in pending


def test_saved_picks_say_so(ada_with_profile):
    ada_with_profile.saved[ADA.id] = ["arxiv:2112.01488"]
    saved = [c.id for c in home.front_page(ADA).relevant if c.saved]
    assert saved == ["arxiv:2112.01488"]


class FakeGemini:
    """llm.generate's stand-in: answers with `papers`, and keeps what it was sent."""

    def __init__(self, papers):
        self.papers, self.calls = papers, []

    def __call__(self, use, contents, system=None, schema=None, user_id=None,
                 max_output_tokens=None):  # fmt: skip
        self.calls.append((use, contents))
        assert user_id == invites.PLATFORM  # shared texts: never charged to the reader
        assert max_output_tokens  # a cap, so the credit held is the call's most
        return json.dumps({"papers": self.papers})


def test_texts_are_written_from_the_paper_alone_and_kept(fake_home, monkeypatch):
    gemini = FakeGemini([{"id": "arxiv:1", "headline": " X does Y. ", "summary": "Because Z."},
                         {"id": "arxiv:9", "headline": "Not asked for", "summary": "Dropped."}])  # fmt: skip
    monkeypatch.setattr(llm, "generate", gemini)
    assert home.write_texts([paper("arxiv:1"), paper("arxiv:2")]) == 1
    assert fake_home.texts == {"arxiv:1": ("X does Y", "Because Z.")}
    use, contents = gemini.calls[0]
    assert use == "suggest"
    assert json.loads(contents) == [{"id": f"arxiv:{n}", "title": "A title",
                                     "abstract": "An abstract."} for n in (1, 2)]  # fmt: skip


def test_written_texts_are_not_asked_for_again(fake_home, monkeypatch):
    fake_home.texts["arxiv:1"] = ("Old", "Old.")
    gemini = FakeGemini([])
    monkeypatch.setattr(llm, "generate", gemini)
    assert home.write_texts([paper("arxiv:1")]) == 0
    assert gemini.calls == []


@pytest.mark.parametrize("answer", ["not json", json.dumps({"papers": [{"id": "arxiv:1"}]}),
                                    json.dumps({"papers": [{"id": "arxiv:1", "headline": "",
                                                            "summary": "x"}]})])  # fmt: skip
def test_a_malformed_answer_writes_nothing(fake_home, monkeypatch, answer):
    monkeypatch.setattr(llm, "generate", lambda *args, **kwargs: answer)
    assert home.write_texts([paper("arxiv:1")]) == 0
    assert fake_home.texts == {} and fake_home.claims == {}  # the claim is dropped all the same


def test_without_gemini_nothing_is_written(fake_home, monkeypatch):
    def unavailable(*args, **kwargs):
        raise llm.Unavailable("no key")

    monkeypatch.setattr(llm, "generate", unavailable)
    assert home.write_texts([paper("arxiv:1")]) == 0


def test_papers_being_written_are_not_asked_for_twice(fake_home, monkeypatch):
    gemini = FakeGemini([{"id": "arxiv:2", "headline": "H", "summary": "S."}])
    monkeypatch.setattr(llm, "generate", gemini)
    fake_home.claims["arxiv:1"] = "another call"
    assert home.write_texts([paper("arxiv:1"), paper("arxiv:2")]) == 1
    assert [p["id"] for p in json.loads(gemini.calls[0][1])] == ["arxiv:2"]
    assert fake_home.claims == {"arxiv:1": "another call"}  # only its own claim is dropped


def test_texts_kept_by_a_call_that_just_ended_are_not_asked_for_again(fake_home, monkeypatch):
    gemini = FakeGemini([])
    monkeypatch.setattr(llm, "generate", gemini)
    free = home.claim

    def claim_after_the_other_call_ended(item_ids, owner):
        fake_home.texts["arxiv:1"] = ("Theirs", "Kept first.")  # kept, then its claim dropped
        return free(item_ids, owner)

    monkeypatch.setattr(home, "claim", claim_after_the_other_call_ended)
    assert home.write_texts([paper("arxiv:1")]) == 0
    assert gemini.calls == [] and fake_home.claims == {}


def announcement(item_id="openai:news", text="A long announcement. " * 40) -> Item:
    return Item(id=item_id, kind="announcement", source="openai", url="https://openai.com/x",
                section="relevant", category="", title="News", authors=[], summary="Lead.",
                description="", abstract=text)  # fmt: skip


WRITTEN = {"type": "release", "headline": " Lab releases a model. ", "summary": "It is open.",
           "takeaways": ["One.", " Two. ", "Three.", "Four.", "Five."]}  # fmt: skip


def test_an_announcement_gets_its_type_headline_summary_and_takeaways(fake_home, monkeypatch):
    calls = []

    def gemini(use, contents, *, system, schema, max_output_tokens, user_id):
        calls.append((use, json.loads(contents), system, user_id))
        return json.dumps(WRITTEN)

    monkeypatch.setattr(llm, "generate", gemini)
    item = announcement()
    assert home.write_announcement(item) == 1
    [(use, sent, system, user_id)] = calls
    assert (use, system, user_id) == ("suggest", home.ANNOUNCEMENT_PROMPT, invites.PLATFORM)
    assert sent == {"source": "openai", "title": "News", "text": item.abstract}  # mock: its lead
    # Kept with the first 4 points; the headline loses its full stop.
    four = ["One.", "Two.", "Three.", "Four."]
    kept = ("Lab releases a model", "It is open.", "release", four)
    assert fake_home.texts["openai:news"] == kept
    card = home.cards(ADA, [item])[0]
    assert (card.headline, card.type, card.takeaways) == ("Lab releases a model", "release", four)
    assert home.cards(ADA, [paper()])[0].takeaways == []


def test_an_announcement_written_as_a_paper_gets_its_takeaways(ada_with_profile, monkeypatch):
    """Texts written before announcements had their own prompt: a headline and a summary only."""
    news = announcement()
    ada_with_profile.texts[news.id] = ("Old headline", "Old summary.")
    monkeypatch.setattr(llm, "generate", lambda *a, **k: json.dumps(WRITTEN))
    assert home.write_texts([news]) == 1
    assert ada_with_profile.texts[news.id][2] == "release"
    assert home.write_texts([news]) == 0  # done now


def test_an_announcement_without_takeaways_is_pending(ada_with_profile, monkeypatch):
    monkeypatch.setattr(llm, "available", lambda use, user_id=None: True)
    news = next(i for i in search_client.search("x", 13) if i.kind == "announcement")
    ada_with_profile.texts[news.id] = ("Old headline", "Old summary.")
    assert news.id in home.front_page(ADA).texts_pending
    ada_with_profile.texts[news.id] += ("release", ["One.", "Two.", "Three."])
    assert news.id not in home.front_page(ADA).texts_pending


def test_nothing_is_written_from_a_short_text(fake_home, monkeypatch):
    monkeypatch.setattr(llm, "generate", lambda *a, **k: pytest.fail("Gemini was called"))
    assert home.write_announcement(announcement(text="x" * 499)) == 0


def test_a_long_text_is_cut_before_it_is_sent(fake_home, monkeypatch):
    sent = []
    monkeypatch.setattr(llm, "generate",
                        lambda use, contents, **k: sent.append(json.loads(contents)) or json.dumps(WRITTEN))  # fmt: skip
    home.write_announcement(announcement(text="y" * 30_000))
    assert len(sent[0]["text"]) == home.ANNOUNCEMENT_MAX_CHARS


@pytest.mark.parametrize("change", [{"takeaways": ["One.", "Two."]}, {"headline": ""},
                                    {"takeaways": ["x" * 301, "Two.", "Three."]},
                                    {"summary": "s" * 401}, {"takeaways": None}])  # fmt: skip
def test_an_answer_out_of_bounds_writes_nothing(fake_home, monkeypatch, change):
    monkeypatch.setattr(llm, "generate", lambda *a, **k: json.dumps(WRITTEN | change))
    assert home.write_announcement(announcement()) == 0
    assert fake_home.texts == {} and fake_home.claims == {}


def test_an_unknown_type_is_kept_as_other(fake_home, monkeypatch):
    monkeypatch.setattr(llm, "generate", lambda *a, **k: json.dumps(WRITTEN | {"type": "hype"}))
    assert home.write_announcement(announcement()) == 1
    assert fake_home.texts["openai:news"][2] == "other"


def test_papers_and_announcements_are_written_in_their_own_calls(fake_home, monkeypatch):
    systems = []

    def gemini(use, contents, *, system, **kwargs):
        systems.append(system)
        if system == home.TEXTS_PROMPT:
            return json.dumps({"papers": [{"id": "arxiv:1", "headline": "H", "summary": "S."}]})
        if json.loads(contents)["title"] == "Broken":
            raise ValueError("malformed")  # one failed call keeps the others' texts
        return json.dumps(WRITTEN)

    monkeypatch.setattr(llm, "generate", gemini)
    broken = announcement("openai:broken").model_copy(update={"title": "Broken"})
    assert home.write_texts([paper("arxiv:1"), announcement(), broken]) == 2
    assert sorted(systems) == sorted([home.TEXTS_PROMPT] + [home.ANNOUNCEMENT_PROMPT] * 2)
    assert set(fake_home.texts) == {"arxiv:1", "openai:news"} and fake_home.claims == {}


def test_without_gemini_no_announcement_is_written(fake_home, monkeypatch):
    def unavailable(*args, **kwargs):
        raise llm.Unavailable("no key")

    monkeypatch.setattr(llm, "generate", unavailable)
    assert home.write_texts([announcement()]) == 0


def test_mock_search_matches_titles_and_authors_case_blind():
    assert [i.id for i in home.search_papers("colbert")] == ["arxiv:2112.01488"]
    assert [i.id for i in home.search_papers("DEEPSEEK")] == ["arxiv:2501.12948"]
    assert home.search_papers("no such paper") == []


def test_get_items_keeps_the_order_and_leaves_out_unknown_ids():
    ids = ["arxiv:2112.01488", "arxiv:0000.00000", "arxiv:2501.12948"]
    assert [i.id for i in search_client.get_items(ids)] == [ids[0], ids[2]]
