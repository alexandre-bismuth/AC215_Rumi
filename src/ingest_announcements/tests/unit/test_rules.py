import pytest
from labs import LABS, Lab
from rules import left_out

LAB = {lab.source: lab for lab in LABS}
PLAIN = Lab("plain", "https://lab.example.test/feed")


def test_every_lab_is_one_line_with_a_lowercase_source():
    sources = [lab.source for lab in LABS]
    assert len(sources) == len(set(sources)) == 10
    assert {lab.source for lab in LABS if not lab.on} == {"amazonscience", "apple"}  # terms
    assert all(source.isalpha() and source.islower() for source in sources)


@pytest.mark.parametrize(
    "title, reason",
    [
        ("NVIDIA’s Ian Buck: America’s Infrastructure Is Being Built at Home", "interview"),
        ("Can AI help build a healthier future? A podcast", "interview"),
        ("DevDay 2026 Recap", "event"),
        ("Research@ 2026: 10 ways we're amplifying human ingenuity", "event"),
        ("OpenAI appoints Jane Doe as Chief Corporate Affairs Officer", "people"),
        ("Paul Smith joins OpenAI Foundation Board", "people"),
        ("Jane Doe wins ECML PKDD Test-of-Time Award", "people"),
        ("OpenAI and Salesforce expand partnership", "business"),
        ("Cloudera and Mistral Partner to Bring Sovereign Intelligence", "business"),
        ("Hugging Face and OpenRouter join forces", "business"),
        ("OpenAI acquires Orchestra Bio", "business"),
        ("Mistral raises €3B to make open-weight AI the frontier", "business"),
        ("Opening our Tokyo office", "business"),
        ("Mistral x HUMAIN", "business"),
        ("Introducing the OpenAI Partner Network", "business"),
        ("How to build and maintain an agentic evaluation", "guide"),
        ("The Definitive Fine-Tuning Guide for 3D Generation Models", "guide"),
    ],
)
def test_title_rules(title, reason):
    assert left_out(PLAIN, "https://lab.example.test/blog/x", title, []) == reason


@pytest.mark.parametrize(
    "title",
    [
        "Introducing Gemini 4 Neon",
        "Claude’s constitution: our approach",  # a possessive, not an interview's "Name:"
        "Voice Code Bench joins the Open ASR Leaderboard",  # a leaderboard, not a board
        "Your Experts Have Partners. There's HOPE for Keeping Them Together",  # the noun
        "Benefit Street Partners answers questions faster",
    ],
)
def test_announcements_pass_the_title_rules(title):
    assert left_out(PLAIN, "https://lab.example.test/blog/x", title, []) is None


def test_openai_keeps_only_its_announcement_categories_and_paths():
    openai = LAB["openai"]
    assert left_out(openai, "https://openai.com/index/x", "A result", ["Research"]) is None
    assert left_out(openai, "https://openai.com/index/x", "A deal", ["Company"]) == "category"
    assert left_out(openai, "https://openai.com/index/x", "A story", []) == "category"
    story = "https://openai.com/business/customer-stories/x"
    assert left_out(openai, story, "A result", ["Research"]) == "path"


def test_categories_left_out_and_research_pages_without_one():
    nvidia, anthropic = LAB["nvidia"], LAB["anthropic"]
    assert left_out(nvidia, "https://blogs.nvidia.com/blog/x/", "X", ["AI", "Events"]) == "category"
    assert left_out(nvidia, "https://blogs.nvidia.com/blog/x/", "X", ["AI"]) is None
    news, research = "https://www.anthropic.com/news/x", "https://www.anthropic.com/research/x"
    assert left_out(anthropic, news, "X", ["Models"]) is None
    assert left_out(anthropic, news, "X", ["Partnerships"]) == "category"
    assert left_out(anthropic, research, "X", []) is None
    assert left_out(anthropic, "https://www.anthropic.com/research/team/x", "X", []) == "path"


def test_a_partnership_named_only_in_the_feed_summary():
    url = "https://lab.example.test/blog/x"
    for summary in ["UK government partners with Google DeepMind on planning.",
                    "Google and AIM launched ATL Saathi for teachers.",
                    "Mistral and Mozilla team up to bring AI to the browser."]:  # fmt: skip
        assert left_out(PLAIN, url, "Unlocking house-building", [], summary) == "business"
    for summary in ["New tools, guidance and partnerships to keep teens safe.",
                    "The new Sales plugin and 30+ new and expanded partner plugins."]:  # fmt: skip
        assert left_out(PLAIN, url, "A safety update", [], summary) is None


@pytest.mark.parametrize("hidden", ["\u200b", "\u00ad", "\u2063", "\u200e", "\u2066",
                                    "\u180e", "\u034f", "\ufe0f", "\U000e0041"])  # fmt: skip
def test_an_invisible_character_does_not_hide_a_word(hidden):
    title = f"OpenAI and X expand partner{hidden}ship"
    assert left_out(PLAIN, "https://lab.example.test/blog/x", title, []) == "business"


def test_wide_letters_are_folded():
    title = "OpenAI and X expand ｐａｒｔｎｅｒｓｈｉｐ"
    assert left_out(PLAIN, "https://lab.example.test/blog/x", title, []) == "business"
