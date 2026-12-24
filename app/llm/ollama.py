"""Local summaries with Ollama. It has its own HTTP client, because the client for feeds and
articles refuses localhost."""

import json
from collections.abc import AsyncIterator

import httpx

from app.llm.summarizer import LLMUnavailable, Summarizer

# The same value on every request: Ollama reloads the model when it changes.
NUM_CTX = 8192
OPTIONS = {"num_ctx": NUM_CTX, "temperature": 0}


class OllamaSummarizer(Summarizer):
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
            raise LLMUnavailable(detail=type(exc).__name__) from exc

    async def _lines(self, path: str, body: dict) -> AsyncIterator[dict]:
        """Ollama streams one JSON object per line."""
        try:
            async with (
                self._client() as client,
                client.stream("POST", path, json=body) as response,
            ):
                if response.status_code >= 400:
                    raise LLMUnavailable(detail=f"HTTP {response.status_code}")
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if "error" in data:
                        raise LLMUnavailable(detail=str(data["error"]))
                    yield data
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
            raise LLMUnavailable(detail=type(exc).__name__) from exc

    async def _chat(self, system: str, user: str, schema: dict | None = None) -> AsyncIterator[str]:
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "options": OPTIONS,
            "stream": True,
            "think": False,  # models that can think would take minutes for each item
        }
        if schema:
            body["format"] = schema
        async for data in self._lines("/api/chat", body):
            if part := data.get("message", {}).get("content"):
                yield part

    async def pull(self, model: str) -> AsyncIterator[tuple[int, int]]:
        """Download a model; yields (done, total) bytes. Ollama itself resumes a partial one."""
        layers: dict[str, tuple[int, int]] = {}
        async for data in self._lines("/api/pull", {"model": model}):
            if data.get("total"):
                layers[data.get("digest", "")] = (data.get("completed", 0), data["total"])
                yield sum(d for d, _ in layers.values()), sum(s for _, s in layers.values())
