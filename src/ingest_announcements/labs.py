"""The labs whose announcements Rumi shows: one line each.

A lab is read from its RSS feed or, with no feed, from its sitemap. Its rules say which posts are
never announcements, by what the lab itself says about each one: where the post lives (its
address) and the categories the lab files it under. They were measured on every post of
September to December 2026, labelled by hand (README, "Which posts are kept").
"""

from dataclasses import dataclass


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
    # Its addresses name an owner before the post (/blog/<org>/<post>): both go in the id.
    owner_in_path: bool = False


LABS = [
    Lab("openai", "https://openai.com/news/rss.xml", drop_paths=("/business/", "/ads/", "/form/"),
        keep_categories=frozenset({"Research", "Publication", "Product", "Release", "API",
                                   "Science", "Engineering", "Safety", "Safety and Alignment",
                                   "Safety & Alignment", "Security", "Intelligence Age"})),
    Lab("deepmind", "https://deepmind.google/blog/rss.xml"),
    Lab("googleresearch", "https://research.google/blog/rss/"),
    # Its feed's text is flattened (no paragraphs; headings run into sentences): read the page.
    Lab("amazonscience", "https://www.amazon.science/index.rss", drop_paths=("/news/",)),
    Lab("microsoftresearch", "https://www.microsoft.com/en-us/research/feed/",
        drop_paths=("/en-us/research/podcast/",), body_in_feed=True),
    Lab("nvidia", "https://blogs.nvidia.com/feed/", body_in_feed=True,
        drop_categories=frozenset({"Customer Stories", "Events", "Gaming", "GeForce NOW"})),
    Lab("huggingface", "https://huggingface.co/blog/feed.xml", owner_in_path=True),
    Lab("mistral", "https://mistral.ai/news/rss"),
    Lab("apple", "https://machinelearning.apple.com/rss.xml"),
    Lab("anthropic", "https://www.anthropic.com/sitemap.xml",
        sitemap_paths=("/news/", "/research/"), drop_paths=("/research/team/",),
        any_category_paths=("/research/",),
        keep_categories=frozenset({"Product", "Models", "Policy", "Security", "Safeguards"})),
]  # fmt: skip
