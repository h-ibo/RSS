"""Summaries with the Chat Completions API of OpenAI, which Gemini offers as well."""

import json
from collections.abc import AsyncIterator

import httpx

from app.llm.schemas import API_SCHEMA
from app.llm.summarizer import LLMBadOutput, LLMUnavailable, Summarizer

OPENAI_URL = "https://api.openai.com/v1/"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
ERRORS = {401: "bad_key", 403: "bad_key", 404: "model_not_found", 429: "rate_limit"}


class OpenAISummarizer(Summarizer):
    parallel = 4
    schema = API_SCHEMA

    def __init__(
        self,
        key: str,
        model: str,
        base_url: str = OPENAI_URL,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.model = model
        self._key = key
        self._base_url = base_url
        self._transport = transport

    async def _chat(self, system: str, user: str, schema: dict | None = None) -> AsyncIterator[str]:
        body: dict = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "reasoning_effort": "low",
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "short_summary", "strict": True, "schema": schema},
            }
        finish = None
        try:
            async with (
                httpx.AsyncClient(
                    base_url=self._base_url,
                    headers={"Authorization": f"Bearer {self._key}"},
                    timeout=httpx.Timeout(300, connect=10),
                    transport=self._transport,
                ) as client,
                client.stream("POST", "chat/completions", json=body) as response,
            ):
                status = response.status_code
                if status >= 400:
                    # Gemini answers 400, not 401, to a wrong key.
                    text = (await response.aread()).decode("utf-8", "replace")
                    code = "bad_key" if "API key not valid" in text else ERRORS.get(status)
                    raise LLMUnavailable(code or "api_error", str(status))
                async for line in response.aiter_lines():
                    if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                        continue
                    data = json.loads(line[5:])
                    self.tokens += (data.get("usage") or {}).get("total_tokens", 0)
                    for choice in data.get("choices", []):
                        finish = choice.get("finish_reason") or finish
                        if part := (choice.get("delta") or {}).get("content"):
                            yield part
        except (httpx.HTTPError, ValueError) as exc:
            raise LLMUnavailable("api_unreachable", type(exc).__name__) from exc
        if finish != "stop":
            raise LLMBadOutput(str(finish))
