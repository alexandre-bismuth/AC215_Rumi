"""Which posts are announcements: a release, a research result, a policy or safety statement.

Customer stories, partnerships and deals, interviews and podcasts, event recaps, people news
(hires, awards, funding, offices) and guides are left out. A customer story shown as news is
worse than a missed minor post, so every rule leaves out rather than keeps.

First the lab's own rules (labs.py): the address and the categories the lab gave the post. Then
the same title rules for every lab, for what a lab doesn't file apart. Measured on 745 posts
labelled by hand, then on a held-out set (README, "Which posts are kept").
"""

import re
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
    r"|\bjoin forces\b|\bcollaborate(?:s)? (?:with|to)\b|\bacquires?\b|\bacquisition\b"
    r"|\braises?\b.*(?:€|\$|£|billion|million|series)|\bmou\b|\balliance\b|\boffices?\b",
    "guide": r"^how to\b|\bguide\b|\btutorial\b",
}
_TITLE = {reason: re.compile(rule, re.IGNORECASE) for reason, rule in TITLE_RULES.items()}


def left_out(lab: Lab, url: str, title: str, categories: list[str]) -> str | None:
    """Why this post is not an announcement ("path", "category", or a title rule's name), or
    None when it is one."""
    path = urlparse(url).path
    if path.startswith(lab.drop_paths):
        return "path"
    if set(categories) & lab.drop_categories:
        return "category"
    any_category = lab.any_category_paths and path.startswith(lab.any_category_paths)
    if lab.keep_categories is not None and not any_category:
        if not set(categories) & lab.keep_categories:
            return "category"
    for reason, rule in _TITLE.items():
        if rule.search(title):
            return reason
    return None
