"""Local summaries with Ollama. It has its own HTTP client, because the client for feeds and
articles refuses localhost."""

import json
from collections.abc import AsyncIterator

import httpx
from pydantic import ValidationError

from app.llm.schemas import ShortSummary
from app.llm.summarizer import (
    LLMBadOutput,
    LLMUnavailable,
    as_data,
    number_sentences,
    prompt,
    split_text,
)

# The same value on every request: Ollama reloads the model when it changes.
NUM_CTX = 8192
OPTIONS = {"num_ctx": NUM_CTX, "temperature": 0}


class OllamaSummarizer:
    def __init__(
        self, base_url: str, model: str, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.base_url = base_url
        self.model = model
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        # Reading a long article can take minutes without a graphics card.
        return httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(900, connect=3),
            trust_env=False,
            transport=self._transport,
        )

    async def models(self) -> list[str]:
        """Names of the downloaded models."""
        try:
            async with self._client() as client:
                response = await client.get("/api/tags", timeout=5)
                response.raise_for_status()
                return [m["name"] for m in response.json().get("models", [])]
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError) as exc:
            raise LLMUnavailable(type(exc).__name__) from exc

    async def _lines(self, path: str, body: dict) -> AsyncIterator[dict]:
        """Ollama streams one JSON object per line."""
        try:
            async with (
                self._client() as client,
                client.stream("POST", path, json=body) as response,
            ):
                if response.status_code >= 400:
                    raise LLMUnavailable(f"HTTP {response.status_code}")
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if "error" in data:
                        raise LLMUnavailable(str(data["error"]))
                    yield data
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
            raise LLMUnavailable(type(exc).__name__) from exc

    async def _chat(self, system: str, user: str, schema: dict | None = None) -> AsyncIterator[str]:
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "options": OPTIONS,
            "stream": True,
        }
        if schema:
            body["format"] = schema
        async for data in self._lines("/api/chat", body):
            if part := data.get("message", {}).get("content"):
                yield part

    async def short_summary(self, sentences: list[str], lang: str) -> ShortSummary:
        schema = ShortSummary.model_json_schema()
        system = prompt(lang, "short") + "\n" + json.dumps(schema)
        user = as_data(number_sentences(sentences))
        error: ValidationError | None = None
        for _ in range(2):
            answer = "".join([part async for part in self._chat(system, user, schema)])
            try:
                return ShortSummary.model_validate_json(answer)
            except ValidationError as exc:
                error = exc
        raise LLMBadOutput("short_summary") from error

    async def detailed(self, text: str, lang: str) -> AsyncIterator[str]:
        chunks = split_text(text)
        while len(chunks) > 1:  # too long for one request: summarize parts, then join them
            notes = []
            for chunk in chunks:
                parts = self._chat(prompt(lang, "notes"), as_data(chunk))
                notes.append("".join([p async for p in parts]))
            shorter = split_text("\n\n".join(notes))
            chunks = shorter if len(shorter) < len(chunks) else shorter[:1]
        async for part in self._chat(prompt(lang, "detailed"), as_data(chunks[0])):
            yield part

    async def pull(self, model: str) -> AsyncIterator[tuple[int, int]]:
        """Download a model; yields (done, total) bytes. Ollama itself resumes a partial one."""
        layers: dict[str, tuple[int, int]] = {}
        async for data in self._lines("/api/pull", {"model": model}):
            if data.get("total"):
                layers[data.get("digest", "")] = (data.get("completed", 0), data["total"])
                yield sum(d for d, _ in layers.values()), sum(s for _, s in layers.values())
