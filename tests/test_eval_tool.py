import asyncio
import json

import httpx

from app.llm.ollama import OllamaSummarizer
from tools.eval_model import ITEMS, kept, run


def test_eval_counts(ollama):
    items = json.loads(ITEMS.read_text(encoding="utf-8"))
    assert len(items) == 20
    good = {
        "title": "4.2m patients",
        "summary": [{"text": "9 people.", "source": 1}],
        "category": "attack_or_breach",
    }
    ollama.answers = ["bad", "bad", json.dumps(good)]
    llm = OllamaSummarizer("http://x", "llama3.1:8b", httpx.MockTransport(ollama))
    row, notes = asyncio.run(run(llm, items[:2]))
    assert row["no answer"] == 1
    assert row["not in English"] == 0
    assert row["sentences not in source"] == "1/1"
    assert row["facts kept"] == "1/3"
    assert len(notes) == 2


def test_kept_fact():
    assert kept("4.2 million", "4.2m patients")
    assert not kept("12.1.6", "version 12.1.5")
