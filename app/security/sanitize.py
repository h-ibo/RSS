"""Turns untrusted HTML and Markdown into plain text or a small set of safe tags."""

import html
import re

import nh3
from markdown_it import MarkdownIt
from markupsafe import Markup

_BREAKS = re.compile(r"<br\s*/?>|</(?:p|div|li|h[1-6]|blockquote|tr|ul|ol)\s*>", re.I)
_SPACES = re.compile(r"[^\S\n]+")

# Links and images are off: a model could invent an address, or load a tracking picture.
_markdown = MarkdownIt("commonmark", {"html": False}).disable(["link", "image", "autolink"])
_TAGS = {"p", "h2", "h3", "h4", "ul", "ol", "li", "strong", "em", "code", "pre", "br", "blockquote"}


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


def markdown_to_html(text: str) -> Markup:
    """The only place that marks HTML as safe for the templates."""
    return Markup(nh3.clean(_markdown.render(text), tags=_TAGS, attributes={}))  # noqa: S704
