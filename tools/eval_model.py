"""Compares summary models on the 20 fixed items in tests/fixtures/eval.

    uv run python -m tools.eval_model llama3.1:8b llama3.2:3b

It measures what code can measure and writes the summaries to a Markdown file, where a person
scores the language from 1 to 5. The items are invented, so a model cannot know them already.
"""

import argparse
import asyncio
import json
import statistics
import time
from pathlib import Path

from app.config import ROOT
from app.core.textmatch import is_english
from app.core.verify import MISSING, locate, split_sentences
from app.llm.ollama import OllamaSummarizer
from app.llm.summarizer import LLMBadOutput, LLMUnavailable

ITEMS = ROOT / "tests" / "fixtures" / "eval" / "items.json"


def kept(fact: str, text: str) -> bool:
    """Only the number is looked for: "million" can also be written as "m"."""
    return fact.split()[0].lower() in text.lower()


async def run(llm: OllamaSummarizer, items: list[dict]) -> tuple[dict, list[str]]:
    seconds, notes = [], []
    failed = other_language = missing = sentences = facts = facts_kept = importance = 0
    for item in items:
        source = split_sentences(f"{item['title']}.\n{item['text']}")
        started = time.monotonic()
        facts += len(item["facts"])
        try:
            result = await llm.short_summary(source)
        except LLMBadOutput:
            failed += 1
            notes.append(f"### {item['id']}\n\n(no usable answer)\n")
            continue
        seconds.append(time.monotonic() - started)
        text = " ".join(s.text for s in result.summary)
        states = [locate(s.text, s.source, source)[1] for s in result.summary]
        in_other = not is_english(text)
        other_language += in_other
        sentences += len(states)
        missing += states.count(MISSING)
        facts_kept += sum(kept(f, f"{result.title} {text}") for f in item["facts"])
        importance += result.importance in item["importance"]
        expected = "/".join(map(str, item["importance"]))
        notes.append(
            f"### {item['id']}{' (not in English)' if in_other else ''}\n\n"
            f"**{result.title}**\n\n{text}\n\n"
            f"Importance {result.importance} (expected {expected}), "
            f"not in the source: {states.count(MISSING)}. Language 1-5: __  Invented facts: __\n"
        )
    return {
        "model": llm.model,
        "no answer": failed,
        "not in English": other_language,
        "sentences not in source": f"{missing}/{sentences}",
        "facts kept": f"{facts_kept}/{facts}",
        "importance as expected": f"{importance}/{len(items)}",
        "median seconds": f"{statistics.median(seconds):.1f}" if seconds else "-",
    }, notes


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("models", nargs="+")
    parser.add_argument("--url", default="http://127.0.0.1:11434")
    parser.add_argument("--out", type=Path, default=Path("eval-result.md"))
    args = parser.parse_args()
    items = json.loads(ITEMS.read_text(encoding="utf-8"))
    results = []
    for model in args.models:
        print(f"{model}: {len(items)} items…", flush=True)
        try:
            results.append(await run(OllamaSummarizer(args.url, model), items))
        except LLMUnavailable as exc:
            raise SystemExit(f"{model}: {exc}. Is Ollama running and the model pulled?") from exc
    columns = list(results[0][0])
    lines = [
        "| " + " | ".join(columns) + " |",
        "|" + "---|" * len(columns),
        *("| " + " | ".join(str(row[c]) for c in columns) + " |" for row, _ in results),
    ]
    print("\n".join(lines))
    for row, notes in results:
        lines += ["", f"## {row['model']}", "", *notes]
    args.out.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nSummaries: {args.out}")


if __name__ == "__main__":
    asyncio.run(main())
