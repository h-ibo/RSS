"""Text comparison that treats Turkish and English letters the same way."""

import unicodedata


def simplify(text: str) -> str:
    """Lower case without accents; ı, İ and I all become i."""
    text = text.replace("ı", "i").replace("İ", "i")
    split = unicodedata.normalize("NFKD", text)
    return "".join(c for c in split if not unicodedata.combining(c)).casefold()
