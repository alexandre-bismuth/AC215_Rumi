"""Which posts are announcements: a release, a research result, a policy or safety statement.

Customer stories, partnerships and deals, interviews and podcasts, event recaps, people news
(hires, awards, funding, offices) and guides are left out. A customer story shown as news is
worse than a missed minor post, so every rule leaves out rather than keeps.

First the lab's own rules (labs.py): the address and the categories the lab gave the post. Then
the same title rules for every lab, for what a lab doesn't file apart. Measured on 744 posts
labelled by hand, then on a held-out set (README, "Which posts are kept").
"""

import re
import unicodedata
from urllib.parse import urlparse

from labs import Lab

# A title that names what a post is. Matched case-insensitively, as words.
TITLE_RULES = {
    # "NVIDIA's Ian Buck: America's ..." is how the NVIDIA blog titles its interviews.
    "interview": r"^\S+['’]s (?-i:[A-Z][\w.-]+(?: [A-Z][\w.-]+)*):|\binterview\b|\bpodcast\b"
    r"|\bfireside\b",
    "event": r"\brecap\b|\bwebinar\b|\bresearch@",
    "people": r"\bjoins (?:the )?(?:openai|anthropic|hugging face|mistral|nvidia|google|amazon"
    r"|microsoft|apple|[\w ]*\bboard|long[- ]term benefit trust)\b|\bappoint(?:s|ed)\b"
    r"|\baward\b|\bto join\b",
    # "Partner" as a verb or "partnership", never the noun alone ("Benefit Street Partners",
    # "Your Experts Have Partners").
    "business": r"\bpartner(?:s)? (?:with|to)\b|\bpartnerships?\b|\bpartnering\b"
    r"|\bpartner (?:network|program|programme|hub)\b|^[\w.-]+ x (?-i:[A-Z])"  # "Mistral x HUMAIN"
    r"|\bjoin forces\b|\bcollaborate(?:s)? (?:with|to)\b|\bacquires?\b|\bacquisition\b"
    r"|\braises?\b.*(?:€|\$|£|billion|million|series)|\bmou\b|\balliance\b|\boffices?\b",
    "guide": r"^how to\b|\bguide\b|\btutorial\b",
}
_TITLE = {reason: re.compile(rule, re.IGNORECASE) for reason, rule in TITLE_RULES.items()}
# A partnership the title doesn't name, in the feed's own summary of the post: "UK government
# partners with Google DeepMind", "Google and AIM launched ...", "Mistral and Mozilla team up".
# Verbs only: "partnerships" alone is how safety and product posts list their means.
SUMMARY_BUSINESS = re.compile(
    r"\bpartner(?:s|ing)? with\b|\bpartnering to\b|\bcollaborat(?:e|es|ing) with\b"
    r"|\bteam(?:s|ing)? up\b|\b(?:and|with) (?-i:[A-Z][\w.]*(?: [A-Z][\w.]*)*) (?:are )?"
    r"(?:partner|launch(?:ed)?|collaborate)\b",
    re.IGNORECASE,
)


def plain(text: str) -> str:
    """`text` as the rules read it: compatibility forms folded (NFKC: full-width letters,
    ligatures), then every format character and combining mark removed (Unicode categories Cf
    and Mn: zero-width and direction marks, tag characters, variation selectors, soft hyphens),
    so none can hide a word. Look-alike letters from other scripts are not folded."""
    folded = unicodedata.normalize("NFKC", text)
    return "".join(c for c in folded if unicodedata.category(c) not in ("Cf", "Mn"))


def left_out(
    lab: Lab, url: str, title: str, categories: list[str], summary: str = ""
) -> str | None:
    """Why this post is not an announcement ("path", "category", a title rule's name, or
    "business" from its summary), or None when it is one."""
    path = urlparse(url).path
    if path.startswith(lab.drop_paths):
        return "path"
    if set(categories) & lab.drop_categories:
        return "category"
    any_category = lab.any_category_paths and path.startswith(lab.any_category_paths)
    kept = lab.keep_categories is None or any_category or set(categories) & lab.keep_categories
    if not kept:
        return "category"
    title, summary = plain(title), plain(summary)
    for reason, rule in _TITLE.items():
        if rule.search(title):
            return reason
    return "business" if SUMMARY_BUSINESS.search(summary) else None
