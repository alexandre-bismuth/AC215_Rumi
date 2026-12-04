"""The labs whose announcements Rumi reads: one line each; `on=False` keeps a lab's line but
never reads it (README, "The labs": what each site's robots file and terms say).

A lab is read from its RSS feed or, with no feed, from its sitemap. Its rules say which posts are
never announcements, by what the lab itself says about each one: where the post lives (its
address) and the categories the lab files it under. They were measured on every post of
September to December 2026, labelled by hand (README, "Which posts are kept").
"""

from dataclasses import dataclass
from urllib.parse import urlparse


@dataclass(frozen=True)
class Lab:
    source: str  # the folder and the id's prefix: lowercase letters only
    url: str  # its RSS feed, or its sitemap when `sitemap_paths` is set
    # Posts at these addresses are left out ("/business/": customer stories).
    drop_paths: tuple[str, ...] = ()
    # Only posts with one of these categories are kept; None: any category, or none.
    keep_categories: frozenset[str] | None = None
    # Posts at these addresses are kept whatever their category (a lab's research pages, which
    # carry none).
    any_category_paths: tuple[str, ...] = ()
    # Posts with one of these categories are left out.
    drop_categories: frozenset[str] = frozenset()
    # A lab with no feed: the address paths of its posts, read from its sitemap.
    sitemap_paths: tuple[str, ...] = ()
    # The post's text is in the feed itself (content:encoded): no page to fetch.
    body_in_feed: bool = False
    # After the rules, Gemini reads each post's title and the feed's summary (classify.py). A lab
    # with no feed has no summary to send: its own categories give the type instead.
    ask_model: bool = True
    type_by_category: tuple[tuple[str, str], ...] = ()  # (category, type) for such a lab
    on: bool = True  # False: not read (the reason is in a comment and the README)
    # The hosts its posts may live on (https only); by default its feed's or sitemap's host.
    hosts: tuple[str, ...] = ()

    @property
    def sites(self) -> tuple[str, ...]:
        return self.hosts or (urlparse(self.url).hostname,)

    # The address prefix most of its posts share, left out of their ids: "/index/" makes
    # openai.com/index/gpt-6 "openai:gpt-6". The rest of the path is kept, so two addresses
    # never share an id (/index/nvidia/chatgpt-work: "openai:nvidia.chatgpt-work").
    id_root: str = "/"


LABS = [
    Lab("openai", "https://openai.com/news/rss.xml", drop_paths=("/business/", "/ads/", "/form/"),
        keep_categories=frozenset({"Research", "Publication", "Product", "Release", "API",
                                   "Science", "Engineering", "Safety", "Safety and Alignment",
                                   "Safety & Alignment", "Security", "Intelligence Age"}),
        id_root="/index/"),
    Lab("deepmind", "https://deepmind.google/blog/rss.xml", id_root="/blog/"),
    Lab("googleresearch", "https://research.google/blog/rss/", id_root="/blog/"),
    # Off: the Conditions of Use its pages link to exclude robots (read 12/03). When on, it reads
    # pages: its feed's text is flattened (no paragraphs; headings run into sentences).
    Lab("amazonscience", "https://www.amazon.science/index.rss", drop_paths=("/news/",),
        id_root="/blog/", on=False),
    Lab("microsoftresearch", "https://www.microsoft.com/en-us/research/feed/",
        drop_paths=("/en-us/research/podcast/",), body_in_feed=True,
        id_root="/en-us/research/blog/"),
    Lab("nvidia", "https://blogs.nvidia.com/feed/", body_in_feed=True,
        drop_categories=frozenset({"Customer Stories", "Events", "Gaming", "GeForce NOW"}),
        id_root="/blog/"),
    Lab("huggingface", "https://huggingface.co/blog/feed.xml", id_root="/blog/"),
    Lab("mistral", "https://mistral.ai/news/rss", id_root="/news/"),
    # Off: apple.com's site terms forbid any robot (Alexandre, 12/03: every lab but Apple).
    Lab("apple", "https://machinelearning.apple.com/rss.xml", id_root="/research/", on=False),
    # Its pages under /research/ carry no category: they are research.
    Lab("anthropic", "https://www.anthropic.com/sitemap.xml",
        sitemap_paths=("/news/", "/research/"), drop_paths=("/research/team/",),
        any_category_paths=("/research/",),
        keep_categories=frozenset({"Product", "Models", "Policy", "Security", "Safeguards"}),
        id_root="/news/", ask_model=False,
        type_by_category=(("Product", "release"), ("Models", "release"), ("Policy", "policy"),
                          ("Security", "policy"), ("Safeguards", "policy"))),
]  # fmt: skip
