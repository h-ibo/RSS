import pytest

from app.core.identity import clean_url, item_key
from app.core.matcher import match
from app.core.textmatch import find, parse_keywords, simplify, wrong_language
from app.core.verify import LOCATED, MISSING, VERIFIED, check, locate, split_sentences
from app.db.models import Topic
from app.security.sanitize import markdown_to_html, to_text


@pytest.mark.parametrize(
    ("keyword", "text", "expected"),
    [
        ("Go", "Google yeni bir ürün çıkardı", False),
        ("Go", "Go 1.30 released", True),
        ("AI", "he said so", False),
        ("AI", "AI'ın geleceği", True),
        ("Chrome", "Chrome'da açık bulundu", True),
        ("chrome", "CHROME update", True),
        ("Chrome", "Monochrome display", False),
        ("İstanbul", "ISTANBUL", True),
        ("istanbul", "İSTANBUL", True),
        ("şifre", "sifre calindi", True),
        ('"Java"', "JavaScript framework", False),
        ('"Java"', "Java 25", True),
        ("Java", "JavaScript framework", True),
        ("C++", "C++ standard", True),
    ],
)
def test_keyword_matching(keyword, text, expected):
    assert (find([keyword], simplify(text)) is not None) is expected


def test_keyword_list_is_cleaned():
    assert parse_keywords(' Chrome , "Java",, \n Chrome\nsıfır  gün ,""') == [
        "Chrome",
        '"Java"',
        "sıfır gün",
    ]


def test_excluded_word_wins_only_in_its_own_topic():
    browsers = Topic(id=1, name="B", keywords=["Chrome"], excluded=["reklam"])
    deals = Topic(id=2, name="D", keywords=["indirim"], excluded=[])
    assert match("Chrome", "reklam", [browsers, deals]).reason == "excluded:reklam"
    assert match("Chrome indirim", "reklam", [browsers, deals]).topics == {2: "indirim"}
    assert match("Hava", "", [browsers, deals]).reason == "no_topic"


def test_item_identity():
    assert clean_url("HTTPS://Ex.com/a/?utm_source=x&id=3#top") == "https://ex.com/a?id=3"
    assert item_key(1, None, "https://ex.com/a/?utm_medium=y") == item_key(
        1, "", "https://ex.com/a"
    )
    assert item_key(1, "g", "https://ex.com/a") == item_key(1, "g", "https://ex.com/b")
    assert item_key(1, "g", "") != item_key(2, "g", "")


SOURCE = [
    "The company released an update.",
    "It fixes CVE-2026-1234 in version 143.0.7499.40.",
    "About 1.5 million users and 12,000 servers were affected.",
    "It took three days.",
    "Nothing else happened.",
    "In 2019 it was different.",
]


@pytest.mark.parametrize(
    ("sentence", "index", "expected"),
    [
        ("CVE-2026-1234 giderildi.", 2, VERIFIED),
        ("143.0.7499.40 sürümü çıktı.", 1, VERIFIED),  # in the next sentence
        ("CVE-2026-1235 giderildi.", 2, MISSING),
        ("143.0.7499.41 sürümü çıktı.", 2, MISSING),
        ("1,5 milyon kullanıcı ve 12.000 sunucu etkilendi.", 3, VERIFIED),
        ("15 milyon kullanıcı etkilendi.", 3, MISSING),
        ("3 gün sürdü.", 4, VERIFIED),  # written as a word in the source
        ("2019'da farklıydı.", 2, MISSING),  # exists, but far from the named sentence
        ("Bir güncelleme yayımlandı.", 1, LOCATED),
        ("Bir güncelleme yayımlandı.", 0, MISSING),
        ("Bir güncelleme yayımlandı.", 7, MISSING),
    ],
)
def test_summary_sentence_check(sentence, index, expected):
    assert check(sentence, index, SOURCE) == expected


def test_sentence_split_keeps_versions_together():
    text = "Chrome 143.0.1 is out. İkinci cümle burada! Dr. Smith agreed.\nNew line"
    assert split_sentences(text) == [
        "Chrome 143.0.1 is out.",
        "İkinci cümle burada!",
        "Dr. Smith agreed.",
        "New line",
    ]


def test_feed_html_becomes_plain_text():
    dirty = (
        '<p>One &amp; two</p><script>x()</script><div hx-post="/x" hx-trigger="load">3<br>4</div>'
    )
    assert to_text(dirty) == "One & two\n3\n4"


def test_model_markdown_cannot_carry_html_or_links():
    html = markdown_to_html(
        "## Ne oldu\n<img src=x onerror=a()> **kalın** [link](https://evil.test) "
        "![p](https://evil.test/p.png)\n\n<div hx-get='/x' hx-trigger='load'>x</div>"
    )
    assert "<h2>Ne oldu</h2>" in html
    assert "<strong>kalın</strong>" in html
    for tag in ("<img", "<a", "<div"):
        assert tag not in html


def test_wrong_sentence_number_is_corrected():
    source = ["Something happened.", "Filler.", "More filler.", "It affects 17.45 million people."]
    assert locate("17,45 milyon kişi etkilendi.", 1, source) == (4, "verified")
    assert locate("18 milyon kişi etkilendi.", 1, source) == (1, "missing")


@pytest.mark.parametrize(
    ("text", "lang", "expected"),
    [
        ("The company has fixed the bug and is ready to ship it.", "tr", True),
        ("The company has fixed the bug and is ready to ship it.", "en", False),
        ("Şirket bu açığı kapattı ve kullanıcılar için bir güncelleme yayımladı.", "tr", False),
        ("Şirket bu açığı kapattı ve kullanıcılar için bir güncelleme yayımladı.", "en", True),
        ("Chrome 151 çıktı.", "tr", False),
    ],
)
def test_wrong_language(text, lang, expected):
    assert wrong_language(text, lang) is expected
