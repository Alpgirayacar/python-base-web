import json
from pathlib import Path

import pytest

from app.service.text import HtmlSanitizer, SlugGenerator, summarize
from tests.support import MEDIA_BASE

CASES = json.loads((Path(__file__).parents[1] / "data" / "slug_cases.json").read_text("utf-8"))
slugs = SlugGenerator()
sanitizer = HtmlSanitizer(MEDIA_BASE)


@pytest.mark.parametrize(("text", "expected"), CASES["slugify"])
def test_slugify_transliterates_and_joins_words(text: str, expected: str) -> None:
    assert slugs.slugify(text) == expected


def test_unique_adds_the_first_free_counter() -> None:
    taken = {"hello", "hello-2"}
    assert slugs.unique("Hello", taken.__contains__) == "hello-3"


def test_unique_falls_back_when_nothing_is_left() -> None:
    assert slugs.unique("???", lambda _: False, "article") == "article"


@pytest.mark.parametrize(
    "dirty",
    [
        "<p>a<script>alert(1)</script></p>",
        '<p onclick="steal()">a</p>',
        '<a href="javascript:alert(1)">a</a>',
        '<p style="background:url(x)">a</p>',
        "<iframe src='https://evil.test'></iframe><p>a</p>",
    ],
)
def test_sanitizer_drops_active_content(dirty: str) -> None:
    clean = sanitizer.clean(dirty)
    for forbidden in ("script", "onclick", "javascript", "style", "iframe"):
        assert forbidden not in clean


def test_sanitizer_keeps_only_images_from_our_store() -> None:
    clean = sanitizer.clean(
        f'<img src="{MEDIA_BASE}/image/a.jpg" alt="ok"><img src="https://evil.test/x.png">'
    )
    assert f'src="{MEDIA_BASE}/image/a.jpg"' in clean
    assert "evil.test" not in clean


def test_sanitizer_turns_h1_into_h2_and_hardens_links() -> None:
    clean = sanitizer.clean('<h1>T</h1><a href="https://x.test">x</a>')
    assert "<h2>T</h2>" in clean
    assert 'rel="noopener noreferrer nofollow"' in clean


def test_summarize_cuts_at_a_word() -> None:
    assert summarize("<p>one two three four</p>", 12) == "one two…"
    assert summarize("<p>short</p>", 50) == "short"
