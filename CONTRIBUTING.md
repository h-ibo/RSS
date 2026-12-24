# Contributing

```sh
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

The tests need neither the internet nor Ollama.

## Rules the code relies on

- **Texts**: never write visible text in code or templates. Add a key to both `locales/tr.json` and
  `locales/en.json` and use `t("key")`.
- **Database**: every write goes through `Database.write()`. Endpoints that touch the database are
  plain `def`; async code uses `asyncio.to_thread`. After a release, a table change needs a new
  `SCHEMA_VERSION` and an entry in `MIGRATIONS` (`app/db/writer.py`).
- **Network**: anything from the internet is downloaded with `fetch()` and `safe_client()`
  (`app/security/transport.py`), which refuse private addresses. Only the Ollama client may use
  localhost.
- **HTML**: feed and model text is untrusted. Templates escape it, never use `|safe`, and put it
  inside an `hx-disable` element. The CSP allows no inline scripts or styles.
- **Prompts** live in `prompts/tr` and `prompts/en`; change both.
