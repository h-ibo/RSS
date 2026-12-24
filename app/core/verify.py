"""Checks summary sentences against the article, in code rather than with the model.

It catches made-up numbers, versions and CVE ids. It cannot catch a sentence whose meaning was
turned around, so the source sentence is always kept to be shown.
"""

import re

VERIFIED = "verified"  # it has numbers and all of them are in the source
LOCATED = "located"  # it has no numbers: only the place in the source is known
MISSING = "missing"  # a number is not in the source, or the sentence index is wrong

_ABBREVIATIONS = r"(?<!\bvs\.)(?<!\bDr\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bSt\.)(?<!\bNo\.)(?<!\b[A-Z]\.)"
_SENTENCE_END = re.compile(rf"(?<=[.!?…]){_ABBREVIATIONS}\s+(?=[\"'“‘(]?[A-ZÇĞİÖŞÜ0-9])")
_FACT = re.compile(r"CVE-\d{4}-\d+|\d+(?:[.,:]\d+)*", re.I)
_THOUSANDS = re.compile(r"\d{1,3}(?:[.,]\d{3})+")
_WORDS = {
    w: str(n)
    for n, words in enumerate(
        (
            "one bir", "two iki", "three üç", "four dört", "five beş", "six altı",
            "seven yedi", "eight sekiz", "nine dokuz", "ten on",
        ),
        start=1,
    )
    for w in words.split()
}  # fmt: skip


def split_sentences(text: str) -> list[str]:
    parts = (s.strip() for line in text.splitlines() for s in _SENTENCE_END.split(line))
    return [s for s in parts if s]


def _facts(text: str) -> set[str]:
    found = set()
    for match in _FACT.findall(text):
        if _THOUSANDS.fullmatch(match):
            found.add(re.sub(r"[.,]", "", match))
        else:
            found.add(match.upper().replace(",", "."))
    return found


def _known(text: str) -> set[str]:
    words = re.findall(r"\w+", text.lower())
    return _facts(text) | {_WORDS[w] for w in words if w in _WORDS}


def check(sentence: str, index: int, source: list[str]) -> str:
    """`index` is the 1-based number of the source sentence that the model named."""
    if not 1 <= index <= len(source):
        return MISSING
    facts = _facts(sentence)
    if not facts:
        return LOCATED
    return VERIFIED if facts <= _known(" ".join(source[max(0, index - 2) : index + 1])) else MISSING


def locate(sentence: str, index: int, source: list[str]) -> tuple[int, str]:
    """Like check(), but if the model named the wrong sentence, find the one with the numbers."""
    status = check(sentence, index, source)
    if status == MISSING and (facts := _facts(sentence)):
        for number, candidate in enumerate(source, start=1):
            if facts <= _known(candidate):
                return number, VERIFIED
    return index, status
