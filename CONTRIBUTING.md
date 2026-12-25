# Contributing

```sh
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

The tests need neither the internet nor Ollama.

## Installers and models

- To release: change the version in `pyproject.toml` and `app/config.py`, update `CHANGELOG.md` and
  `packaging/release-notes.md`, then run the build workflow on `main` with "publish" ticked.
- To compare summary models: `uv run python -m tools.eval_model llama3.1:8b llama3.2:3b`.

- The app shows the bullet points of `CHANGELOG.md` to its users as plain text, so write them for
  readers of news, without Markdown.
- Do not rename the installer files: installed apps look for them by name.

## Rules the code relies on

- **Texts**: never write visible text in code or templates. Add a key to `locales/en.json` and
  use `t("key")`.
- **Database**: every write goes through `Database.write()`. Endpoints that touch the database are
  plain `def`; async code uses `asyncio.to_thread`. After a release, a table change needs a new
  `SCHEMA_VERSION` and an entry in `MIGRATIONS` (`app/db/writer.py`).
- **Network**: anything from the internet is downloaded with `fetch()` and `safe_client()`
  (`app/security/transport.py`), which refuse private addresses. Only the Ollama client may use
  localhost.
- **HTML**: feed and model text is untrusted. Templates escape it, never use `|safe`, and put it
  inside an `hx-disable` element. The CSP allows no inline scripts or styles.
- **Prompts** live in `prompts`.
