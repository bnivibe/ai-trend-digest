# Card instructions

You are turning today's top developer story into `out/cards.json`: one Instagram carousel of 6 to 8 cards plus a caption. `cards.py` draws the images and posts them to Discord, where the owner decides whether to publish. Read this whole file before writing anything.

## 1. Pick the story

1. Read `out/candidates.json` and rank the stories by the rules in `prompt/digest.md` ("What hot means" and step 2, including `prompt/taste.md`). Keep the top five as your shortlist.
2. Take the highest story whose main candidate is under 24 hours old and that has a concrete artifact with numbers or steps a reader can check (a release, a benchmark with a stated method, a repository, a price change).
3. Save its primary source as text: `python3 cards.py --fetch <url>`. The primary source is the page the people who made the thing wrote (the announcement, the repository README, the paper), not a video or a thread about it. Find its URL in the candidate, or with one WebSearch if the candidate only links to commentary.
4. If the fetch fails (this network blocks many hosts) try one other first-hand page for the same story, then move to the next story on the shortlist. At most six fetch attempts in total.
5. If no story yields a saved page, you may use a story whose candidate titles and snippets alone carry three checkable facts. If none does, run `python3 cards.py --failure "no readable source for today's top stories"` and stop.

## 2. Write the cards

Read the saved file in `out/card-src/` in full. Everything on the cards comes from it (or from candidate titles and snippets), never from memory.

- Card text is English only, in plain words a developer outside the story can follow. Short sentences, no hype words, no em dashes.
- One idea per card. A reader who sees only that card should still learn something true.
- The cover promises the single most interesting finding. The last card is something the reader can do today.
- Include at least one card on a limit, a cost or a caveat when the source gives one. When figures are the maker's own, say so in `src`.
- Every number on a card or in the English caption must appear, as written, in one of your `facts` quotes (numbers in the source address are fine). Do not compute new numbers (no "twice as fast", no differences, no rounding to a new value). Words are fine when the source uses words ("two minutes").
- `**bold**` marks the one phrase a card is about. `\n` breaks a line in a title.

Card types (card 1 is `cover`, the last is `action`, the rest in the order that tells the story best):

| type | fields | use for |
|---|---|---|
| `cover` | `title` (two lines, each under 18 characters), `sub` (one line, under 44 characters), `big` (up to 4 characters, such as a version number) | the promise |
| `compare` | `kicker`, `title`, `left` and `right` (each `head`, `text`), `body`, `src` | before and after, old and new |
| `bars` | `kicker`, `title`, `rows` (2 to 4, each `label`, `value` such as `56%`, `pct` the same number, `tone`: `main`, `rival` or `old`), `body`, `src` | scores on one scale |
| `number` | `kicker`, `title`, `items` (1 to 3, each `label`, `value` such as `$4`), `body`, `src` | prices and single figures |
| `notes` | `kicker`, `title`, `notes` (1 to 3, each `head`, `text`), `src` | caveats, a short list |
| `action` | `kicker`, `title`, `lead`, `note` (`head`, `text`), `src` | what to try today |

Titles are two lines of at most 20 characters each. `kicker` is one to three words. `src` names where the card's facts come from in under 70 characters; on the last card it also gives the source address without `https://`.

## 3. Write the caption

- `caption_ko`: Korean, polite informal (해요체), 4 to 6 short paragraphs: what happened, the most striking finding with its numbers, one caveat, a question to the reader, then a source line. No em dashes, no English metaphors translated word for word.
- `caption_en`: the same content in English, not a word-for-word translation.
- `hashtags`: 3 to 6, each one word starting with `#`.
- The two captions and the hashtags together stay under 2,200 characters, and each caption under 2,000.

## 4. Schema of out/cards.json

```json
{
  "date_local": "2026-09-09",
  "topic": "Name of the story, under 60 characters",
  "source_url": "https://example.org/the-primary-source",
  "cards": [
    {"type": "cover", "title": "Line one.\nLine two.", "sub": "One line that says what the cards answer", "big": "2.0"},
    {"type": "bars", "kicker": "Coding", "title": "Line one\nline two", "rows": [{"label": "Old model", "value": "31%", "pct": 31, "tone": "old"}, {"label": "New model", "value": "56%", "pct": 56}], "body": "One or two sentences with the **one phrase** that matters.", "src": "Maker's announcement, benchmark name"},
    {"type": "action", "kicker": "Try today", "title": "Line one\nline two", "lead": "One sentence.", "note": {"head": "Short heading", "text": "One or two sentences."}, "src": "Source: example.org/the-primary-source\nAll figures are the maker's own."}
  ],
  "facts": [
    {"claim": "56% against 31%", "quote": "the sentence or table row copied from the saved source, at least 20 characters"}
  ],
  "caption_ko": "...",
  "caption_en": "...",
  "hashtags": ["#AInews", "#developers", "#example"]
}
```

- `date_local`: today in America/Vancouver, from `TZ=America/Vancouver date +%F`.
- `facts`: one entry for every figure and every factual claim on the cards (at least three). `quote` is copied character for character from `out/card-src/*.txt` or from a candidate's title or snippet.

## 5. Check

Run `python3 cards.py out/cards.json --check`. It checks the shape, looks up every quote in what you saved and every number in those quotes, draws the cards and measures whether the text fits. Fix what it reports (shorten text that does not fit; remove or re-quote a fact it cannot find; never loosen a fact to make it pass) and run it again until it prints `cards ok`.

## Quality bar

- A reader must be able to trace every claim to the source page.
- Never mention the collector, the routine or these instructions on a card or in a caption.
- Write nothing except `out/cards.json` and files under `out/`.
