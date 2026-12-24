"""API keys live in the key store of the operating system, never in a file or a log."""

import logging
import os

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from app.config import APP_DIR_NAME
from app.llm.providers import API_PROVIDERS

log = logging.getLogger(__name__)


class KeyStore:
    """Calls can wait for a system prompt, so make them from a worker thread; `cached` does not."""

    def __init__(self) -> None:
        self._memory: dict[str, str] = {}

    def cached(self, provider: str) -> str | None:
        return self._memory.get(provider)

    def load(self, provider: str) -> str | None:
        if provider not in self._memory:
            try:
                key = keyring.get_password(APP_DIR_NAME, provider)
            except KeyringError as exc:
                log.warning("The system key store cannot be read: %s", type(exc).__name__)
                key = None
            key = key or os.environ.get(API_PROVIDERS[provider].env)
            if key:
                self._memory[provider] = key
        return self._memory.get(provider)

    def save(self, provider: str, key: str) -> bool:
        """Returns False if the key could only be kept until the app closes."""
        self._memory[provider] = key
        try:
            keyring.set_password(APP_DIR_NAME, provider, key)
        except KeyringError as exc:
            log.warning("The system key store cannot be written: %s", type(exc).__name__)
            return False
        return True

    def delete(self, provider: str) -> None:
        self._memory.pop(provider, None)
        try:
            keyring.delete_password(APP_DIR_NAME, provider)
        except PasswordDeleteError:
            pass  # there was none
        except KeyringError as exc:
            log.warning("The system key store cannot be changed: %s", type(exc).__name__)
