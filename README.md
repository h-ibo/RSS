# Haber Özetleyici

A desktop RSS reader for macOS and Windows. It lists every headline of the day from the sites you
follow. Click one and the story opens on its own site, in your browser.

**[Download for macOS (Apple Silicon) or Windows](https://github.com/h-ibo/RSS/releases/latest)**

This is an early version. The installers are not signed, so the first start needs an
[extra step](#first-start-of-an-installer).

## What works

- Add a site or feed address; the app finds the RSS feed
- **Today**: every headline published today by your sites, newest first. Click a site in the sidebar
  to see only its headlines
- **Stream** for the days before, **Read later** for the ones you star, search
- Looks for new headlines at start and every 30 minutes while it is open
- Light and dark theme, keyboard shortcuts
- Tells you about a new version, shows what changed and installs it with one button

A feed holds only the latest headlines of a site. What a busy site published and dropped again while
the app was closed cannot be shown.

## Run it from source

You need [uv](https://docs.astral.sh/uv/).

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

## Updates

**What's new** in the sidebar shows the changes and has the **Update now** button. The app downloads
the installer from this repository's releases, compares it with the checksum that GitHub gives for
it, replaces itself and opens again. Version 0.1.0 cannot do this yet and has to be replaced by hand
once. On macOS the app must be in the Applications folder.

## Privacy

- No telemetry, no analytics, no account.
- The app connects to the internet to download feeds and site icons, and to ask GitHub at start and
  every 6 hours whether there is a newer version. Stories open in your browser, not in the app.
- Everything is stored in one SQLite file; **Settings > General** shows where, and can erase it.

## License

[MIT](LICENSE). Bundled: Schibsted Grotesk (OFL 1.1) and htmx (0BSD).
