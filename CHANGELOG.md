# Changelog

Versions follow [semantic versioning](https://semver.org/).

## 0.2.0

- Today now shows every headline of the day from the sites you added. You no longer enter topics or
  keywords.
- Click a headline and the story opens on its own site, in your browser.
- Your sites are in the sidebar with the number of headlines today. Click one to see only that site.
- Summaries and everything else that used AI are gone, so the app no longer needs Ollama or an API
  key. If you had saved a key, it is still in the key store of your system under HaberOzetleyici and
  you can delete it there.
- The app looks for new headlines every 30 minutes while it is open.
- Your sites and starred stories stay. Topics and summaries from earlier versions are deleted.

## 0.1.1 (2026-12-25)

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
