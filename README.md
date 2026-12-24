# Haber Özetleyici

[Türkçe](README.tr.md)

A desktop RSS reader for macOS and Windows. It shows only the stories that match your topics and
summarizes them in Turkish or English with a model that runs on your own computer.

**Status: early development.** There is no installer yet; run it from source.

## What works

- Add a site or feed address; the app finds the RSS feed
- Topics with keywords and excluded words, matched without regard to Turkish letters or case
- **Today**: at most 7 stories, by importance. **Stream**, **Read later**, search
- **Filtered out**: what the filter dropped in the last 7 days and why, with a way back
- Short summaries and a detailed version, written locally by [Ollama](https://ollama.com/download)
- Click a summary sentence to see the sentence it rests on. Numbers, versions and CVE ids that are
  not in the source are flagged
- Turkish and English interface, light and dark theme, keyboard shortcuts

Not there yet: installers, Anthropic/OpenAI/Gemini as an alternative to Ollama, site icons,
matching by meaning, merging duplicate stories, the weekly digest and OPML.

## Run it

You need [uv](https://docs.astral.sh/uv/) and, for summaries, [Ollama](https://ollama.com/download).

```sh
uv sync
uv run python -m app.main
```

Add `--browser` to use your default browser instead of a window. Linux has no window support, so
`--browser` is required there.

## Privacy

- No telemetry, no analytics, no account.
- The app connects to the internet only to download feeds and article pages. Model downloads are
  made by Ollama. Remote pictures in stories are never loaded.
- Article text goes only to the Ollama address in your settings, which is this computer by default.
- Everything is stored in one SQLite file; **Settings > General** shows where, and can erase it.

## License

[MIT](LICENSE). Bundled: Schibsted Grotesk (OFL 1.1) and htmx (0BSD).
