"""Turns untrusted HTML into plain text."""

import html
import re

import nh3

_BREAKS = re.compile(r"<br\s*/?>|</(?:p|div|li|h[1-6]|blockquote|tr|ul|ol)\s*>", re.I)
_SPACES = re.compile(r"[^\S\n]+")


def to_text(value: str | None) -> str:
    """HTML to plain text; paragraphs stay on their own lines."""
    if not value:
        return ""
    marked = _BREAKS.sub("\n", value)
    bare = nh3.clean(marked, tags=set(), clean_content_tags={"script", "style"})
    lines = (_SPACES.sub(" ", line).strip() for line in html.unescape(bare).splitlines())
    return "\n".join(line for line in lines if line)


def to_line(value: str | None) -> str:
    return " ".join(to_text(value).split())
