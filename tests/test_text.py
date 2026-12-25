from app.core.identity import clean_url, item_key
from app.core.textmatch import simplify
from app.security.sanitize import to_text


def test_turkish_letters_compare_equal():
    assert simplify("İSTANBUL Şifre çalındı") == simplify("istanbul sifre CALINDI")


def test_item_identity():
    assert clean_url("HTTPS://Ex.com/a/?utm_source=x&id=3#top") == "https://ex.com/a?id=3"
    assert item_key(1, None, "https://ex.com/a/?utm_medium=y") == item_key(
        1, "", "https://ex.com/a"
    )
    assert item_key(1, "g", "https://ex.com/a") == item_key(1, "g", "https://ex.com/b")
    assert item_key(1, "g", "") != item_key(2, "g", "")


def test_feed_html_becomes_plain_text():
    dirty = (
        '<p>One &amp; two</p><script>x()</script><div hx-post="/x" hx-trigger="load">3<br>4</div>'
    )
    assert to_text(dirty) == "One & two\n3\n4"
