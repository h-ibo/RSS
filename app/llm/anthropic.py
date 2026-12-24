"""Summaries with the Claude API."""

from collections.abc import AsyncIterator

import anthropic

from app.llm.schemas import API_SCHEMA
from app.llm.summarizer import LLMBadOutput, LLMUnavailable, Summarizer


class AnthropicSummarizer(Summarizer):
    parallel = 4
    schema = API_SCHEMA

    def __init__(self, key: str, model: str, transport=None) -> None:
        self.model = model
        self._key = key
        self._transport = transport  # tests only

    def _client(self) -> anthropic.AsyncAnthropic:
        http = self._transport and anthropic.DefaultAsyncHttpxClient(transport=self._transport)
        # The address is fixed, so that an environment variable cannot send the key elsewhere.
        return anthropic.AsyncAnthropic(
            api_key=self._key, base_url="https://api.anthropic.com", http_client=http
        )

    async def _chat(self, system: str, user: str, schema: dict | None = None) -> AsyncIterator[str]:
        output: dict = {"effort": "low"}
        if schema:
            output["format"] = {"type": "json_schema", "schema": schema}
        try:
            async with (
                self._client() as client,
                client.messages.stream(
                    model=self.model,
                    max_tokens=16000,  # thinking counts too
                    system=system,
                    messages=[{"role": "user", "content": user}],
                    output_config=output,
                ) as stream,
            ):
                async for part in stream.text_stream:
                    yield part
                message = await stream.get_final_message()
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
            raise LLMUnavailable("bad_key") from exc
        except anthropic.NotFoundError as exc:
            raise LLMUnavailable("model_not_found") from exc
        except anthropic.RateLimitError as exc:
            raise LLMUnavailable("rate_limit") from exc
        except anthropic.APIStatusError as exc:
            raise LLMUnavailable("api_error", str(exc.status_code)) from exc
        except anthropic.APIConnectionError as exc:
            raise LLMUnavailable("api_unreachable") from exc
        self.tokens += message.usage.input_tokens + message.usage.output_tokens
        if message.stop_reason != "end_turn":  # refused, cut off or outside the schema
            raise LLMBadOutput(str(message.stop_reason))
