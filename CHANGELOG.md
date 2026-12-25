# Changelog

Versions follow [semantic versioning](https://semver.org/).

## 0.1.1

- The app updates itself: press Update now and it opens again in the new version.
- New "What's new" page with the changes of each version. A dot in the sidebar tells you when there
  is something new.
- The icon of a site is shown as soon as the site is added, not only after the first refresh.
- Adding a site no longer hangs when some of its addresses do not answer: they are tried together,
  the whole search ends after 20 seconds, and a moving bar shows that it is working.
- Icons are also found when a feed is served from another host than the site (The Register).
- Sources get the name of the site instead of a title such as "www.example.com - Articles".

## 0.1.0 (2026-12-24)

- First working version: sources, topics, keyword filter, local summaries with Ollama, sentence
  check against the source, Today / Stream / Read later / Filtered out, in English.
- Anthropic, OpenAI and Google Gemini as alternatives to Ollama.
- Site icons, notice of new versions, macOS and Windows installers.
