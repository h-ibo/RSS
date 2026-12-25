# Haber Özetleyici

A desktop RSS reader for macOS and Windows. It shows only the stories that match your topics and
summarizes them in English with a model that runs on your own computer.

**[Download for macOS (Apple Silicon) or Windows](https://github.com/h-ibo/RSS/releases/latest)**

This is an early version. The installers are not signed, so the first start needs an
[extra step](#first-start-of-an-installer).

## What works

- Add a site or feed address; the app finds the RSS feed. Sources can be in other languages; the
  summaries are in English
- Topics with keywords and excluded words, matched without regard to accents or case
- **Today**: at most 7 stories, by importance. **Stream**, **Read later**, search
- **Filtered out**: what the filter dropped in the last 7 days and why, with a way back
- Short summaries and a detailed version, written locally by [Ollama](https://ollama.com/download)
- Click a summary sentence to see the sentence it rests on. Numbers, versions and CVE ids that are
  not in the source are flagged
- Light and dark theme, keyboard shortcuts
- Tells you about a new version, shows what changed and installs it with one button
- Instead of Ollama, your own Anthropic, OpenAI or Google Gemini API key, kept in the key store of
  the operating system

Not there yet: matching by meaning, merging duplicate stories, the weekly
digest and OPML.

## Run it from source

You need [uv](https://docs.astral.sh/uv/) and, for summaries, [Ollama](https://ollama.com/download).

```sh
uv sync
uv run python -m app.main
```

Add `--browser` to use your default browser instead of a window. Linux has no window support, so
`--browser` is required there.

## Summaries

Summaries need one of these; without them the app still collects and filters headlines.

- [Ollama](https://ollama.com/download), free and on your own computer. At least 8 GB of memory is
  advised. The app offers to download a model (2 to 5 GB).
- An API key of Anthropic, OpenAI or Google Gemini, which you pay for yourself.

Small local models make mistakes, in facts and in what they call important. Check the source before
you act on a story.

## First start of an installer

The installers are not signed yet, so the system warns about them.

- **macOS** (Apple Silicon): open the app once and close the warning. Then go to System Settings >
  Privacy & Security and press **Open Anyway** at the bottom.
- **Windows**: in the SmartScreen window press **More info**, then **Run anyway**.
- **Virus warning?** Unsigned apps packaged with PyInstaller are often reported by mistake. You can
  compare the file with `SHA256SUMS.txt` in the release, or run the app from source.

## Updates

**What's new** in the sidebar shows the changes and has the **Update now** button. The app downloads
the installer from this repository's releases, compares it with the checksum that GitHub gives for
it, replaces itself and opens again. Version 0.1.0 cannot do this yet and has to be replaced by hand
once. On macOS the app must be in the Applications folder, and because it is not signed yet, macOS may
ask again for access to a stored API key.

## Privacy

- No telemetry, no analytics, no account.
- The app connects to the internet to download feeds, article pages and site icons, and to ask
  GitHub at start and every 6 hours whether there is a newer version. Model downloads are made by Ollama. Remote
  pictures in stories are never loaded.
- With Ollama, article text goes only to the Ollama address in your settings, which is this computer
  by default. If you choose an API provider, the text of summarized stories is sent to it.
- Everything is stored in one SQLite file; **Settings > General** shows where, and can erase it.

## License

[MIT](LICENSE). Bundled: Schibsted Grotesk (OFL 1.1) and htmx (0BSD).
