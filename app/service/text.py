"""Text rules shared by every content type: slugs, the HTML allow-list, plain-text summaries.

The Turkish transliteration table is data (service/data/transliteration.json), not code
(docs/conventions.md, Language).
"""

import html as html_lib
import json
import re
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import ClassVar

import nh3

from app.models.base import SLUG_MAX_LENGTH

_TABLE_FILE = Path(__file__).parent / "data" / "transliteration.json"
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_SUFFIX_ROOM = 6  # "-" plus a counter when a slug must be made unique


class SlugGenerator:
    """ASCII, lower case, words joined by single hyphens; unique within their kind."""

    def __init__(self, table_file: Path = _TABLE_FILE) -> None:
        self._table: dict[str, str] = json.loads(table_file.read_text(encoding="utf-8"))["map"]

    def slugify(self, text: str) -> str:
        mapped = "".join(self._table.get(char, char) for char in text)
        # Remaining accents lose their marks; anything else non-ASCII becomes a separator.
        ascii_text = unicodedata.normalize("NFKD", mapped).encode("ascii", "ignore").decode()
        return _trim(_NON_ALNUM.sub("-", ascii_text.lower()).strip("-"), SLUG_MAX_LENGTH)

    def unique(self, text: str, is_taken: Callable[[str], bool], fallback: str = "item") -> str:
        """slug, or slug-2, slug-3, ...: the first one `is_taken` says is free."""
        base = _trim(self.slugify(text) or fallback, SLUG_MAX_LENGTH - _SUFFIX_ROOM)
        if not is_taken(base):
            return base
        number = 2
        while is_taken(f"{base}-{number}"):
            number += 1
        return f"{base}-{number}"

    @staticmethod
    def is_valid(slug: str) -> bool:
        return len(slug) <= SLUG_MAX_LENGTH and _SLUG.fullmatch(slug) is not None


def _trim(slug: str, limit: int) -> str:
    return slug[:limit].rstrip("-")


class HtmlSanitizer:
    """Allow-list cleaner for rich text (article bodies). Whatever the editor or an imported
    document produced, only these tags and attributes survive: no script, style, iframe, event
    attribute or javascript: link. Images are kept only when they come from our own file store."""

    TAGS = frozenset(
        {
            "p", "br", "hr", "h2", "h3", "h4", "strong", "b", "em", "i", "u", "s", "sub", "sup",
            "blockquote", "ul", "ol", "li", "a", "code", "pre", "figure", "figcaption", "img",
            "table", "thead", "tbody", "tr", "th", "td",
        }
    )  # fmt: skip
    ATTRIBUTES: ClassVar[dict[str, set[str]]] = {
        "a": {"href", "title"},
        "img": {"src", "alt", "width", "height"},
        "th": {"colspan", "rowspan"},
        "td": {"colspan", "rowspan"},
    }
    _HEADING = re.compile(r"<(/?)h1(\s|>)")

    def __init__(self, media_base_url: str) -> None:
        self._media_base = media_base_url.rstrip("/") + "/"

    def clean(self, html: str) -> str:
        # An h1 in a body would compete with the page title.
        html = self._HEADING.sub(r"<\1h2\2", html or "")
        return nh3.clean(
            html,
            tags=set(self.TAGS),
            attributes={tag: set(names) for tag, names in self.ATTRIBUTES.items()},
            attribute_filter=self._filter,
            url_schemes={"http", "https", "mailto"},
            link_rel="noopener noreferrer nofollow",
        ).strip()

    def _filter(self, tag: str, attribute: str, value: str) -> str | None:
        if tag == "img" and attribute == "src" and not value.startswith(self._media_base):
            return None
        return value


_TAG = re.compile(r"<[^>]+>")
_BLOCK_END = re.compile(r"</(p|h[1-6]|li|blockquote|tr)>", re.I)


def plain_text(html: str) -> str:
    text = _TAG.sub(" ", _BLOCK_END.sub("\n", html or ""))
    return " ".join(html_lib.unescape(text).split())


def summarize(html: str, limit: int) -> str:
    """The body's text cut at a word before `limit` characters, with an ellipsis."""
    text = plain_text(html)
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"
