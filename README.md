# Haber Özetleyici

[Türkçe](README.tr.md)

A desktop RSS reader for macOS and Windows. It shows only the stories that match your topics and
summarizes them in Turkish or English with a model that runs on your own computer.

**Status: early development.** There is no release yet; run it from source. Test installers are
attached to the runs of the [build workflow](https://github.com/h-ibo/RSS/actions/workflows/build.yml)
(a GitHub account is needed to download them).

## What works

- Add a site or feed address; the app finds the RSS feed
- Topics with keywords and excluded words, matched without regard to Turkish letters or case
- **Today**: at most 7 stories, by importance. **Stream**, **Read later**, search
- **Filtered out**: what the filter dropped in the last 7 days and why, with a way back
- Short summaries and a detailed version, written locally by [Ollama](https://ollama.com/download)
- Click a summary sentence to see the sentence it rests on. Numbers, versions and CVE ids that are
  not in the source are flagged
- Turkish and English interface, light and dark theme, keyboard shortcuts

- Instead of Ollama, your own Anthropic, OpenAI or Google Gemini API key, kept in the key store of
  the operating system

Not there yet: a published release, matching by meaning, merging duplicate stories, the weekly
digest and OPML.

## Run it

You need [uv](https://docs.astral.sh/uv/) and, for summaries, [Ollama](https://ollama.com/download).

```sh
uv sync
uv run python -m app.main
```

Add `--browser` to use your default browser instead of a window. Linux has no window support, so
`--browser` is required there.

## First start of an installer

The installers are not signed yet, so the system warns about them.

- **macOS** (Apple Silicon): open the app once and close the warning. Then go to System Settings >
  Privacy & Security and press **Open Anyway** at the bottom.
- **Windows**: in the SmartScreen window press **More info**, then **Run anyway**.
- **Virus warning?** Unsigned apps packaged with PyInstaller are often reported by mistake. You can
  compare the file with `SHA256SUMS.txt` in the release, or run the app from source.

## Privacy

- No telemetry, no analytics, no account.
- The app connects to the internet to download feeds, article pages and site icons, and to ask
  GitHub at start whether there is a newer version. Model downloads are made by Ollama. Remote
  pictures in stories are never loaded.
- With Ollama, article text goes only to the Ollama address in your settings, which is this computer
  by default. If you choose an API provider, the text of summarized stories is sent to it.
- Everything is stored in one SQLite file; **Settings > General** shows where, and can erase it.

## License

[MIT](LICENSE). Bundled: Schibsted Grotesk (OFL 1.1) and htmx (0BSD).
