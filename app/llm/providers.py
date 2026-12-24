"""The providers a user can choose from."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Provider:
    name: str
    default_model: str
    key_url: str  # where to create a key
    env: str  # read when the system key store has no key


API_PROVIDERS = {
    "anthropic": Provider(
        "Anthropic", "claude-haiku-5-5", "platform.claude.com/settings/keys", "ANTHROPIC_API_KEY"
    ),
    "openai": Provider("OpenAI", "gpt-6-luna", "platform.openai.com/api-keys", "OPENAI_API_KEY"),
    "gemini": Provider(
        "Google Gemini", "gemini-3.8-flash", "aistudio.google.com/apikey", "GEMINI_API_KEY"
    ),
}
