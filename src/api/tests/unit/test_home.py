"""Tests for the home's logic (home.py): fallback texts, why a pick is shown, the front page's
counts and filters, and Gemini's headlines, with the database (fake_home) and Gemini replaced."""

import json

import home
import invites
import llm
import pytest
import search_client
from fastapi.testclient import TestClient
from main import app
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
    # Four papers: the example announcement's lead (70 characters) is too short to write from.
    assert len(pending) == 4 and "arxiv:2506.05176" not in pending
    assert all(i.startswith("arxiv:") for i in pending)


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


WRITTEN = {"headline": " Lab releases a model. ", "summary": "It is open.",
           "takeaways": ["One.", " Two. ", "Three.", "Four.", "Five."]}  # fmt: skip


def test_an_announcement_gets_its_headline_summary_and_takeaways(fake_home, monkeypatch):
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
    kept = ("Lab releases a model", "It is open.", four)  # Gemini's type is not kept
    assert fake_home.texts["openai:news"] == kept
    card = home.cards(ADA, [item], takeaways=True)[0]  # the item page's card
    assert (card.headline, card.takeaways) == ("Lab releases a model", four)
    assert home.cards(ADA, [item])[0].takeaways == []  # the front page's: not sent
    assert home.cards(ADA, [paper()])[0].takeaways == []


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


def test_papers_and_announcements_are_written_in_their_own_calls(fake_home, monkeypatch):
    systems = []

    def gemini(use, contents, *, system, **kwargs):
        systems.append(system)
        if system == home.TEXTS_PROMPT:
            return json.dumps({"papers": [{"id": "arxiv:1", "headline": "H", "summary": "S."}]})
        if json.loads(contents)["title"] == "Broken":
            return '{"headline": "cut sho'  # one rejected answer keeps the others' texts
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


@pytest.mark.parametrize("answer", [json.dumps(WRITTEN | {"takeaways": ["One.", "Two."]}),
                                    "",  # a safety block: no text
                                    '{"headline": "Lab releases', ])  # fmt: skip
def test_a_rejected_answer_is_paid_for_at_most_twice(ada_with_profile, monkeypatch, answer):
    """Ten page loads, each asking again: two calls, then the announcement keeps its fallback and
    is no longer pending."""
    calls = []
    monkeypatch.setattr(llm, "generate", lambda *a, **k: calls.append(1) or answer)
    monkeypatch.setattr(llm, "available", lambda use, user_id=None: True)
    news = next(i for i in search_client.search("x", 13) if i.kind == "announcement")
    news = news.model_copy(update={"abstract": "A long announcement. " * 40})
    for _ in range(10):
        home.write_texts([news])
    assert len(calls) == home.TEXT_TRIES and ada_with_profile.claims == {}
    monkeypatch.setattr(search_client, "front", lambda *a, **k: (search_client._days(), [news]))
    assert news.id not in home.front_page(ADA).texts_pending


def test_rejected_papers_are_paid_for_at_most_twice(fake_home, monkeypatch):
    gemini = FakeGemini([{"id": "arxiv:1", "headline": "", "summary": "Empty headline."},
                         {"id": "arxiv:2", "headline": "Fine", "summary": "Kept."}])  # fmt: skip
    monkeypatch.setattr(llm, "generate", gemini)
    for _ in range(10):
        home.write_texts([paper("arxiv:1"), paper("arxiv:2")])
    assert [[p["id"] for p in json.loads(c)] for _, c in gemini.calls] == [
        ["arxiv:1", "arxiv:2"], ["arxiv:1"]]  # fmt: skip
    assert fake_home.texts == {"arxiv:2": ("Fine", "Kept.")}


def test_a_gemini_outage_is_not_counted_against_the_item(fake_home, monkeypatch):
    def down(*args, **kwargs):
        raise home.httpx.ConnectError("unreachable")

    monkeypatch.setattr(llm, "generate", down)
    for _ in range(3):
        assert home.write_texts([announcement(), paper("arxiv:1")]) == 0
    assert fake_home.failures == {}


def test_a_nul_in_an_answer_is_dropped_and_a_refused_text_is_counted(fake_home, monkeypatch):
    nul = WRITTEN | {"headline": "Lab\u0000 releases a model"}
    monkeypatch.setattr(llm, "generate", lambda *a, **k: json.dumps(nul))
    assert home.write_announcement(announcement()) == 1
    assert fake_home.texts["openai:news"][0] == "Lab releases a model"

    def refused(rows, model):
        raise home.psycopg.errors.CharacterNotInRepertoire("refused")

    monkeypatch.setattr(home, "store_announcement_texts", refused)
    assert home.write_announcement(announcement("openai:other")) == 0  # no 500
    assert fake_home.failures == {"openai:other": 1}


def test_each_announcement_is_claimed_just_before_its_call(fake_home, monkeypatch):
    """A second page asks for the same three announcements during the first one's first call: of
    the six asks, three calls are made, one per announcement."""
    news = [announcement(f"openai:n{n}") for n in range(3)]
    asked = []

    def gemini(use, contents, **kwargs):
        title = json.loads(contents)["title"]
        asked.append(title)
        if len(asked) == 1:
            home.write_texts(news)  # the second page, while this call runs
        return json.dumps(WRITTEN)

    monkeypatch.setattr(home, "TEXT_CALLS", 1)  # one at a time, so the order is fixed
    monkeypatch.setattr(llm, "generate", gemini)
    home.write_texts(news)
    assert len(asked) == 3 and set(fake_home.texts) == {a.id for a in news}


def test_short_announcements_neither_take_the_cap_nor_stay_pending(ada_with_profile, monkeypatch):
    """Four announcements too short to write from, ahead of a long one: the long one is written,
    and the short ones leave texts_pending."""
    calls = []
    monkeypatch.setattr(llm, "generate", lambda *a, **k: calls.append(1) or json.dumps(WRITTEN))
    monkeypatch.setattr(llm, "available", lambda use, user_id=None: True)
    short = [announcement(f"openai:s{n}", text="Short.") for n in range(4)]
    long = announcement("openai:long")
    assert home.write_texts([*short, long]) == 1 and len(calls) == 1
    monkeypatch.setattr(search_client, "front",
                        lambda *a, **k: (search_client._days(), [*short, announcement("openai:x")]))  # fmt: skip
    assert home.front_page(ADA).texts_pending == ["openai:x"]


def test_failures_are_read_once_and_again_after_the_claim(fake_home, monkeypatch):
    """One read for the whole request, then one per call once it holds its claim: a load that
    overlapped another's second rejection doesn't pay a third try."""
    reads = []
    real = home.failed
    monkeypatch.setattr(home, "failed", lambda ids: reads.append(list(ids)) or real(ids))
    calls = []
    monkeypatch.setattr(llm, "generate", lambda *a, **k: calls.append(1) or "")
    home.write_texts([paper(f"arxiv:{n}") for n in range(13)])
    assert len(reads) == 2  # the request's, then the papers' call's after its claim
    free = home.claim

    def claim_after_the_other_load_failed(item_ids, owner):
        fake_home.failures["openai:news"] = home.TEXT_TRIES  # its second rejection, meanwhile
        return free(item_ids, owner)

    monkeypatch.setattr(home, "claim", claim_after_the_other_load_failed)
    calls.clear()
    assert home.write_texts([announcement()]) == 0 and calls == []


def test_the_item_page_sends_an_announcements_takeaways(ada_with_profile):
    news = next(i for i in search_client.search("x", 13) if i.kind == "announcement")
    ada_with_profile.texts[news.id] = ("Headline", "Summary.", ["One.", "Two.", "Three."])
    card = TestClient(app).get(f"/items/{news.id}").json()
    assert card["takeaways"] == ["One.", "Two.", "Three."]


def test_one_post_writes_at_most_four_announcements(fake_home, monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "generate", lambda *a, **k: calls.append(1) or json.dumps(WRITTEN))
    assert home.write_texts([announcement(f"openai:n{n}") for n in range(6)]) == 4
    assert len(calls) == home.ANNOUNCEMENTS_PER_POST == 4


def test_the_announcement_answer_holds_three_or_four_points_and_no_type():
    points = home.ANNOUNCEMENT_SCHEMA["properties"]["takeaways"]
    assert (points["minItems"], points["maxItems"]) == (3, 4)
    assert "type" not in home.ANNOUNCEMENT_SCHEMA["properties"]
    assert "type:" not in home.ANNOUNCEMENT_PROMPT and "\\$1.50" in home.ANNOUNCEMENT_PROMPT


def test_mock_search_matches_titles_and_authors_case_blind():
    assert [i.id for i in home.search_papers("colbert")] == ["arxiv:2112.01488"]
    assert [i.id for i in home.search_papers("DEEPSEEK")] == ["arxiv:2501.12948"]
    assert home.search_papers("no such paper") == []


def test_get_items_keeps_the_order_and_leaves_out_unknown_ids():
    ids = ["arxiv:2112.01488", "arxiv:0000.00000", "arxiv:2501.12948"]
    assert [i.id for i in search_client.get_items(ids)] == [ids[0], ids[2]]
