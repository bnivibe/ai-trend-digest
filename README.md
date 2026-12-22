# ai-trend-digest

<!-- bnitech:card -->
- **Problem:** AI news for developers is spread over YouTube, X, Hacker News, GitHub and Reddit, and most of it repeats.
- **Who it helps:** Developers who want five AI topics a day instead of five feeds (summaries are in Korean by default).
- **Try it (about 5 minutes):** Clone this repo and run `python3 collect.py --dry-run` to print today's top candidates per source, without logging in anywhere or writing files; for the daily digest in your own Discord, follow `docs/operations.md`.
<!-- /bnitech:card -->

A daily AI-for-developers news digest. It collects the last 24 hours from five public
sources, has Claude group and rank them into five topics, and posts the result to Discord
every morning at 07:00 Vancouver time. It has run unattended as a scheduled Claude Code
cloud routine since September 2026.

## How it works

1. `collect.py` gathers candidates without logging in from YouTube (search, channel
   uploads and Shorts), X, Hacker News, GitHub trending and Reddit, scores them, and writes
   `out/candidates.json`.
2. A Claude routine follows `prompt/digest.md`: stories that several sources agree on rank
   first, then a short taste file (`prompt/taste.md`) breaks ties. It writes five topics
   with two-sentence Korean summaries.
3. `post_discord.py` checks the result against Discord's size limits and posts one webhook
   message with five embeds. If collection fails it posts a failure notice instead, so the
   channel is never silent.

## Card news

A second routine turns the day's top story into an Instagram-size carousel (6 to 8 cards,
1080x1350, English) with a caption in Korean and English, and posts it to the same Discord
channel for review. Nothing is published to Instagram by the code: the owner picks what to
post.

1. Claude follows `prompt/cards.md`: it saves the story's primary source as text and writes
   `out/cards.json` (card text, captions, and one source quote per claim).
2. `cards.py` refuses the deck unless every quote and every number on a card is found in the
   saved source text, then draws the cards from `cards/template.html` with headless Chrome
   and measures in the browser whether the text fits.
3. It posts the images and the two captions through the same webhook.

The look lives in `cards/template.html` (a theme is one block of CSS variables) and
`cards/theme.json` (theme, series name, account handle).

## Design choices

- Python standard library only (3.9+), so the cloud sandbox installs nothing. Drawing the
  cards also needs Chrome or Chromium, which the sandbox already has.
- Sources run in parallel threads under one time budget (240 s). A host that fails twice
  at the network level, or keeps answering HTTP 429, is skipped for the rest of the run, so
  one blocked site costs seconds instead of stalling the run.
- Each source is isolated. A malformed page marks that source as failed and the run
  continues with the others.
- Every keyword list in `config.json` has a cap, enforced by a test.
- The Discord webhook is read only from an environment variable and never stored in the
  repository.
- 102 unit tests run offline against [trimmed captures](tests/fixtures/minimize.py) of real
  responses.

## What broke, and what changed

- YouTube's channel RSS feed began returning 404 for every channel on 2026-09-19. The
  collector now reads each channel's /videos and /shorts pages instead.
- In the cloud sandbox, X rate-limits the shared outbound address and github.com is
  restricted to repository-scoped API calls. The routine skips those two sources and covers
  X through a web search step in the digest prompt.

## Run it

```bash
python3 -m unittest discover -s tests
python3 collect.py --dry-run
```

Operations notes (cloud routine, network settings, troubleshooting, fixture capture) are in
[docs/operations.md](docs/operations.md).

## License

MIT, see [LICENSE](LICENSE).
