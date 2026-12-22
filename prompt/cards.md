# Card instructions

You are turning today's top developer story into `out/cards.json`: one Instagram carousel of 6 to 8 cards plus a caption. `cards.py` draws the images and posts them to Discord, where the owner decides whether to publish. Read this whole file before writing anything.

## 1. Pick the story

1. Read `out/candidates.json` and rank the stories by the rules in `prompt/digest.md` ("What hot means" and step 2, including `prompt/taste.md`). Keep the top five as your shortlist.
2. Run `python3 cards.py --carded`. It lists the stories already made into cards (date, topic, source). Drop from the shortlist every story on that list, also when today's candidate links to a different page about the same release, paper or event. A real follow-up (a new version, a new measurement, a reversal) is a new story; more commentary on the same news is not. If it prints `no list of earlier cards`, go on without it.
3. Take the highest remaining story whose main candidate is under 24 hours old and that has a concrete artifact with numbers or steps a reader can check (a release, a benchmark with a stated method, a repository, a price change).
4. Save its primary source as text: `python3 cards.py --fetch <url>`. The primary source is the page the people who made the thing wrote (the announcement, the repository README, the paper), not a video or a thread about it. Find its URL in the candidate, or with one WebSearch if the candidate only links to commentary.
5. If the fetch fails (this network blocks many hosts) try one other first-hand page for the same story, then move to the next story on the shortlist. At most six fetch attempts in total.
6. If no story yields a saved page, you may use a story whose candidate titles and snippets alone carry three checkable facts. If none does, run `python3 cards.py --failure "no readable source for today's top stories"` and stop.

## 2. Write the cards

Read the saved file in `out/card-src/` in full. Everything on the cards comes from it (or from candidate titles and snippets), never from memory.

- Card text is English only, in plain words a developer outside the story can follow. Short sentences, no hype words, no em dashes.
- One idea per card. A reader who sees only that card should still learn something true.
- The cover promises the single most interesting finding. The last card is something the reader can do today.
- Include at least one card on a limit, a cost or a caveat when the source gives one. When figures are the maker's own, say so in `src`.
- Every number on a card or in the English caption must appear, as written, in one of your `facts` quotes (numbers in the source address are fine). Do not compute new numbers (no "twice as fast", no differences, no rounding to a new value). Words are fine when the source uses words ("two minutes").
- Write like a person telling a colleague what they read, not like an advertisement. No slogans or clipped fragments ("Same price. Puzzle finished."), no forced contrasts ("not X, but Y"), no stock openers or closers ("Here is what changed", "The bottom line"), no kicker that only sounds clever ("Not everywhere"). A title states the finding itself ("Opus 5.6 finished the jigsaw puzzle").
- Say what a thing is the first time it appears. A benchmark gets a few words on what it measures ("a business workflow test"); a setting or a term from the source ("Medium effort", "rollout") is explained or replaced by a plain word the source supports ("the effort setting at Medium", "per run").
- Say who did what. "Each model moved the pieces with a mouse" is clear; "it was tested" is not. When the source says a model told the testers something, say whom it told.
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

- `caption_en`: English, 4 to 6 short paragraphs: what the thing is and when it came out (copy the date as the source writes it and add a `facts` quote that contains it; if the saved source gives no date, leave the date out), the most striking finding with its numbers, one caveat, one concrete thing the reader can try, then a source line. It is posted first, above the Korean.
- Voice of `caption_en`: the way a person tells a friend who follows the field, not a press summary. Open with what the story means for the reader, then the date ("Orbit lets you talk or type and have the AI work your computer. It came out on March 3."; for a price or a test result, the change itself: "Orbit costs half as much since March 3." when the source says so), not "X announced Y on (date)". Contractions and plain words ("the catch is", "showed up", "nothing exotic inside"). Vary how sentences start and how long they are; do not open three sentences in a row with the same subject. A plain voice never adds a claim: no cause, guess or judgment the source does not state.
- `caption_ko`: the same facts written again in Korean, not translated from the English. Sentences end in 합니다체 ("공개했습니다", "빠르다고 합니다"), with at most one or two lighter endings ("나왔고요") where a person would use them. Do not end sentence after sentence in "~에요/~어요". The first line may be a noun phrase that names the thing ("말로 시키면 AI가 내 컴퓨터를 대신 조작해 주는 Orbit."). Use the words a Korean developer would say aloud ("아쉬운 건 사용량입니다", "직접 뜯어서 확인했습니다", "~밖에 못 씁니다"), not English sentence shapes carried over ("문제는 비용이에요", "익숙한 것들이었어요", "~을 보여 줘요:"). No English metaphors translated word for word. The source line is a short note ending in a noun, not a full sentence. That opening noun phrase and the source line are the only fragments allowed; the rule against clipped fragments in section 2 holds for everything else.
- Do not `@`-mention anyone in a caption. Name a channel or a person in plain text: an `@` becomes a link to whichever Instagram account has that name. `--check` rejects one. If the story is about something written with an `@` (a package scope, a code annotation), describe it in words instead.
- No em dashes. Give dates, never "yesterday", "today", "this week", 어제 or 오늘: the post is read for weeks. A date stands alone: "12월 21일", "on December 21", never "지난 12월 21일", "최근 12월", "last December" or "지난달". `--check` rejects those words in a caption.
- Say each thing once. A sentence that already appeared in the same caption does not come back in a later paragraph, word for word or lightly reworded; the second time, give the new detail only ("13~17분 만에 끝냈습니다", not the result again). `--check` rejects a sentence repeated word for word.
- One fact per Korean sentence when it needs an explanation: explain the term in its own short sentence, then give the number. Not "…정하는 강도 설정을 미디엄으로 뒀을 때 기준 …를 기록했고".
- Do not end on a question that only fishes for comments ("What do you think?"). The rules on plain, unadvertised wording in section 2 apply to the captions too.
- `hashtags`: as many as fit, up to 30, each one word starting with `#`, none repeated. Every tag must be one a reader of this story would search: the product, company and people named, the field, the reader (developers, investors), and the Korean words for the same things (`#개발자`, `#인공지능`). English tags first, Korean after. No tags that fit any post (`#instagood`, `#follow`, `#viral`).
- Instagram allows 30 hashtags in a post and counts every `#` written in the captions ("Podcast #507" is one each time it appears), so the list plus those stays at 30 or under. `--check` rejects more.
- The two captions and the hashtags together stay under 2,200 characters, `caption_en` under 2,000, and `caption_ko` plus the hashtags under 2,000 (they travel in one Discord message). When either limit runs out, drop tags from the end of the list, never caption text.

## 4. Schema of out/cards.json

```json
{
  "date_local": "2026-09-09",
  "topic": "Name of the story, under 60 characters",
  "source_url": "https://example.org/the-primary-source",
  "cards": [
    {"type": "cover", "title": "Line one\nline two", "sub": "One line that says what the cards answer", "big": "2.0"},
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

Run `python3 cards.py out/cards.json --check`. It refuses a source that was already made into cards on another day (pick another story, do not swap in a different page for the same one; only when the owner asked for this story again, add `--again` to `--check` and `--post`). It checks the shape, looks up every quote in what you saved and every number in those quotes, draws the cards and measures whether the text fits. Fix what it reports (shorten text that does not fit; remove or re-quote a fact it cannot find; never loosen a fact to make it pass) and run it again until it prints `cards ok`.

## 6. Copy review

The owner's rule: a post must not read as machine-written, and must have nothing vague or odd in it. After `cards ok`, review the copy twice, every run.

1. Your own pass. Read each card and both captions as a reader who has not seen the source, and fix every place where you can answer yes: Is this a slogan, a fragment or a forced contrast? Could a term, a benchmark name or "it" be unclear to that reader? Is it unclear who did what? Do the English and the Korean say different things? Would a caption sentence be wrong or strange a week from now?
2. The second reader. Run `python3 cards.py out/cards.json --review`. It sends the copy to another model and prints its findings, or prints `review skipped: ...` when that reader is not available. A skipped review, or a `--review` command that fails or is cut off, is not a failed step: your own pass stands and you go on.
3. Judge each finding against the saved source, then apply the ones that are right. Reject a suggested wording that adds a fact, a number or a claim the source does not state, or that drops the maker's own wording where the wording is the fact. Do not ask the second reader again.
4. Run `python3 cards.py out/cards.json --check` again until it prints `cards ok`.

## 7. Cold read

The copy review reads the text knowing the story. This step asks someone who knows nothing. Do it once per run, after section 6.

1. Run `python3 cards.py out/cards.json --coldread`. It sends only the text printed on the cards (no caption, no source, no facts) to a reader who has seen nothing else, and prints what that reader expected from the cover, what they learned from each card, where they got stuck, the story in two sentences and the questions left open. It prints `cold read skipped: ...` when that reader is not available. A skipped cold read, or a `--coldread` command that fails or is cut off, is not a failed step: go on with the cards as they are.
2. When it is skipped and you can start a subagent, give a fresh one exactly the output of `python3 cards.py out/cards.json --coldread --dry-run` and nothing else from this run, and use its answer. When neither reader is available, the step is skipped: that is not a failed step.
3. Compare the reader's two-sentence story with the story the source tells. If they differ, the cards are unclear, not the reader: fix the card where the reading went wrong.
4. For each point where the reader got stuck, fix the card from the saved source: explain the term in a few words, name who did it, give the number its unit. Answer an open question on a card only when the source answers it in a few words. Never add a fact, a number or a guess to satisfy the reader. New wording follows the rules of section 2, and when a card changes what it says, both captions change with it.
5. If the reader would not swipe past the cover, write two other cover titles that state the finding, and keep the one that says most plainly what the reader will learn.
6. Run `python3 cards.py out/cards.json --check` again until it prints `cards ok`.

## 8. A story from a link the owner gives

The owner may hand you a link instead of the collector's shortlist: a video, a news article, a post about someone else's work. That link is a lead. It tells you what the story is; it is not where the facts come from.

1. Start clean: remove `out/card-src/` so no page from an earlier story can stand in for a source. Then save the lead: `python3 cards.py --fetch <url> --lead` (it becomes `out/card-src/lead-N.txt`). A video page has no readable text, so write that file yourself: the address on the first line, then the title, the channel, the date, the description and the captions. Auto captions misspell names and numbers, so read sampled frames for on-screen text when you can, and add what you read to the same file.
2. List every number you want to use and every claim about what a maker announced, measured or charges. For each, find the primary source (the maker's announcement, the report, the statistics page, the repository) and save it with `python3 cards.py --fetch <url>`, without `--lead`. One WebSearch per source, at most six fetch attempts in total.
3. Quote each fact from the primary source. When the lead and the primary source disagree, the primary source is right and the lead's figure is not used. Mark a fact `"first_hand": true` only when the lead itself is the first-hand source of it: its own date, its author's own test, its author's opinion.
4. A number you could not find in any primary source may stay only when the card's `src` says whose figure it is ("as quoted in the video") and the caption's source line says the same. `--check` prints these as `not checked against a primary source: ...`, and the Discord message shows them to the owner. Fewer is better: drop a number the story does not need.
5. Write in your own words, much shorter than the lead. Use none of its images, its thumbnail, its sentences or its order of telling. Credit the channel or the outlet on a card and in both captions. When the lead's page forbids reuse, build the cards from primary sources alone and name the lead only as where you saw the story.
6. `source_url` is the address a reader should open: the primary source when the cards rest on it, the lead when the cards are about the lead itself.

## Quality bar

- A reader must be able to trace every claim to the source page.
- Never mention the collector, the routine or these instructions on a card or in a caption.
- Write nothing except `out/cards.json` and files under `out/`.
