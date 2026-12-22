#!/usr/bin/env python3
"""Turn out/cards.json into Instagram-size card images and post them to Discord for review.

  python3 cards.py --fetch URL                 # save a source page as text under out/card-src/
  python3 cards.py --fetch URL --lead          # save a lead (a video page or an article about someone else's work)
  python3 cards.py out/cards.json --check      # validate, check facts, render, check layout
  python3 cards.py out/cards.json --review     # ask a second reader (Gemini) to edit the copy
  python3 cards.py out/cards.json --coldread   # ask a reader who sees only the card text what they understood
  python3 cards.py out/cards.json --coldread --dry-run   # print what that reader is sent (--review too)
  python3 cards.py out/cards.json --post       # --check, then post images and captions
  python3 cards.py out/cards.json --post --dry-run   # everything except the send
  python3 cards.py --failure "reason"          # post a short notice instead of cards
  python3 cards.py --carded                    # list the stories already made into cards
  python3 cards.py out/cards.json --record     # add this story to that list (--post does it too); the file needs only date_local, topic, source_url
  python3 cards.py out/cards.json --check --again   # the owner asked for a story that is already on the list

Nothing here publishes to Instagram: the owner picks what to post from the Discord channel.
Env: AI_TREND_DISCORD_WEBHOOK (the digest's channel) and optionally CHROME (browser binary) and
GEMINI_API_KEY (the second reader; without it --review and --coldread only say they were skipped).
"""
import argparse
import glob
import html
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import uuid

import post_discord
from sources.common import UA, FetchError, fetch

HERE = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.join("out", "card-src")
IMG_DIR = os.path.join("out", "cards")
SIZE = (1080, 1350)
TYPES = ("cover", "bars", "compare", "number", "notes", "action")
HANGUL = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7a3]")
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
EM_DASH = "\u2014"
MESSAGE_LIMIT = 2000   # one Discord message
HASHTAG_LIMIT = 30     # per Instagram post, counting every #word in the captions
CAPTION_LIMIT = 2200   # Instagram's caption limit; the two languages and the tags share it
MIN_SOURCE_CHARS = 500
# Words that are wrong the day after the post goes up. Captions only: a card may say "Try today".
# The Korean side must not fire inside other words: 오늘날, 이번 주제, 이번 주요, 영어제목.
STALE = re.compile(r"\b(?:yesterday|tomorrow|today|tonight|this (?:morning|week))\b"
                   r"|(?<![가-힣])(?:어제|오늘(?!날)|내일|그저께|이번 ?주(?![가-힣])|이번 ?주(?=에|의|는|부터|까지))", re.I)
DATED = re.compile(r"(?:지난|최근|오는|이번|올해)\s*(?:\d{4}년\s*)?\d{1,2}월|지난\s?(?:주|달|해)(?:(?![가-힣])|(?=에|의|는|도|엔|부터|까지))"
                   r"|\b(?:last|this past|earlier this) (?:week|month|year|january|february|march|april|june|july|august|"
                   r"september|october|november|december|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I)
LOG_REF = "claude/cards-log"   # a branch that holds one file: the stories already made into cards
LOG_FILE = "carded.jsonl"
REVIEW_ENV = "GEMINI_API_KEY"
REVIEW_MODEL = "gemini-3.8-flash"
REVIEW_URL = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent"
REVIEW_BRIEF = """You are a strict copy editor for an Instagram news account. Below is one carousel post: the text of each card image (English only) and a caption in English and Korean. Readers are developers and general tech readers who have not seen the source.

Review it for exactly three things:
1. Text that sounds machine-written: stock phrases, slogan-like fragments, forced contrasts, empty transitions, questions that only fish for comments.
2. Anything vague or ambiguous: a reader who has not seen the source could not tell what is meant, or a term is used without explanation.
3. Anything odd, unnatural or wrong in English or in Korean (the Korean caption is meant to end its sentences in 합니다체, may open with one noun phrase that names the thing, and its source line ends in a noun: do not report those), places where the two captions say different things, and time words in a caption that go stale (a card may say "Try today").

List each finding as: location (card number and field, or caption EN/KO), the exact quoted text, what is wrong in one sentence, and a concrete replacement of similar length. Most severe first, at most 12. Do not praise. Never invent a fact or a number that is not in the text; if a fix needs a fact you do not have, say so. If nothing is wrong, answer exactly: no findings."""
COLD_BRIEF = """You are scrolling Instagram and stop at this carousel post. You know nothing about the story and have not seen its source. Below is only the text printed on each card image, in order. Use nothing you know from elsewhere.

Answer in this order, briefly:
1. Cover only: in one sentence, what do you expect the post to tell you? Would you swipe to the next card, and why or why not?
2. For each card after the cover: one sentence on what you learned from it, then every point where you got stuck: a term or a name nobody explained, a number whose meaning or unit is unclear, a "he", "it" or "they" you cannot place, a step of the story that seems to be missing. If the card was fully clear, say "clear".
3. In two sentences, what is the story these cards tell?
4. Up to three questions the cards raised and never answered.

Do not rewrite the text and do not guess at facts."""
ADDRESS = re.compile(r"(?:https?://)?[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}/\S*", re.I)
LEAD = "lead-"   # a saved file with this name prefix is a lead: what pointed to the story, not who made the thing
CHROMES = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "google-chrome", "chromium",
           "chromium-browser", "/opt/pw-browsers/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell")


def norm(text):
    """Text as compared for fact checks: straight quotes, plain hyphens and spaces, one case."""
    for a, b in (("\u2019", "'"), ("\u2018", "'"), ("\u201c", '"'), ("\u201d", '"'), ("\u2013", "-"),
                 ("\u2011", "-"), ("\u2212", "-"), ("\u00a0", " "), ("\u202f", " ")):
        text = text.replace(a, b)
    return re.sub(r"\s+", " ", text).strip().lower()


def numbers(text):
    """The numbers in a text, written one way: 63.0 and 63 are the same number, 1,000 and 1000 too (3.10 is not 3.1)."""
    out = set()
    for n in NUMBER.findall(text):
        out.add(re.sub(r"^(\d+)\.0+$", r"\1", n.replace(",", "")))
    return out


def page_text(markup):
    """Readable text of an HTML page; plain text passes through."""
    markup = re.sub(r"(?is)<(script|style|noscript|svg)\b.*?</\1\s*>", " ", markup)
    markup = re.sub(r"(?s)<!--.*?-->", " ", markup)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", markup))).strip()


def save_source(url, fetcher=fetch, lead=False):
    os.makedirs(SRC_DIR, exist_ok=True)
    text = page_text(fetcher(url, retries=1))
    if len(text) < MIN_SOURCE_CHARS:
        raise FetchError("only %d characters of text: a blocked, empty or script-only page" % len(text))
    # one past the highest number in use, so removing a file can never make a later save overwrite another
    n = max([int(m.group(1)) for m in (re.search(r"(\d+)\.txt$", f) for f in glob.glob(os.path.join(SRC_DIR, "*.txt"))) if m] or [0]) + 1
    path = os.path.join(SRC_DIR, "%s%d.txt" % (LEAD if lead else "", n))
    with open(path, "w", encoding="utf-8") as f:
        f.write(url + "\n" + text)
    return path, len(text)


def lead_files():
    return sorted(glob.glob(os.path.join(SRC_DIR, LEAD + "*.txt")))


def corpus(candidates="out/candidates.json", leads=True):
    """Everything this run really read: saved source pages plus the collector's titles and snippets.

    leads=False gives the text of the primary sources alone: no saved lead, and no collector titles
    or snippets, which are other people's words about the story."""
    parts = []
    for path in sorted(glob.glob(os.path.join(SRC_DIR, "*.txt"))):
        if not leads and os.path.basename(path).startswith(LEAD):
            continue
        with open(path, encoding="utf-8") as f:
            parts.append(f.read())
    if leads and os.path.exists(candidates):
        with open(candidates, encoding="utf-8") as f:
            for c in json.load(f).get("candidates", []):
                parts.append("%s %s" % (c.get("title") or "", c.get("snippet") or ""))
    return norm(" \n ".join(parts))


def card_texts(card):
    """Every string of a card that ends up in the image."""
    out = [card.get(k) for k in ("kicker", "title", "sub", "big", "body", "src", "lead")]
    for row in (card.get("rows") or []) + (card.get("items") or []):
        if isinstance(row, dict):
            out += [row.get("label"), row.get("value")]
    for b in (card.get("notes") or []) + [card.get(k) for k in ("left", "right", "note")]:
        if isinstance(b, dict):
            out += [b.get("head"), b.get("text")]
    return [str(t) for t in out if t]


def _need(problems, where, obj, keys):
    for k in keys:
        if not (isinstance(obj, dict) and obj.get(k)):
            problems.append("%s: missing %s" % (where, k))


def validate(data):
    """Problems with the shape and wording of cards.json; an empty list means usable."""
    problems = []
    _need(problems, "top level", data, ("date_local", "topic", "source_url", "caption_ko", "caption_en", "hashtags", "cards", "facts"))
    cards = data.get("cards") or []
    if not 6 <= len(cards) <= 8:
        problems.append("cards must be 6 to 8, got %d" % len(cards))
    for i, c in enumerate(cards, start=1):
        if not isinstance(c, dict):
            problems.append("card %d: must be an object" % i)
            continue
        w, kind = "card %d" % i, c.get("type")
        if kind not in TYPES:
            problems.append("%s: type must be one of %s" % (w, ", ".join(TYPES)))
            continue
        if (kind == "cover") != (i == 1):
            problems.append("%s: the cover is card 1 and only card 1" % w)
        if (kind == "action") != (i == len(cards)):
            problems.append("%s: the action card is the last card and only the last" % w)
        _need(problems, w, c, ("title", "sub", "big") if kind == "cover" else ("title", "kicker", "src"))
        if kind == "cover" and len(str(c.get("big") or "")) > 4:
            problems.append("%s: big is at most 4 characters" % w)
        if kind == "bars":
            rows = c.get("rows") or []
            if not 2 <= len(rows) <= 4:
                problems.append("%s: bars needs 2 to 4 rows" % w)
            for r in rows:
                _need(problems, w + " row", r, ("label", "value"))
                if not isinstance(r, dict):
                    continue
                pct, shown = r.get("pct"), re.search(r"\d+(?:,\d{3})*(?:\.\d+)?", str(r.get("value") or ""))
                if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not math.isfinite(pct) or pct <= 0:
                    problems.append("%s: every row needs a positive number in pct" % w)
                elif not shown or abs(float(shown.group().replace(",", "")) - pct) > 1e-9:
                    problems.append("%s: pct %s is not the number shown in value %r" % (w, pct, r.get("value")))
                if r.get("tone", "main") not in ("main", "rival", "old"):
                    problems.append("%s: row tone must be main, rival or old" % w)
        if kind == "compare":
            for side in ("left", "right"):
                _need(problems, "%s %s" % (w, side), c.get(side), ("head", "text"))
        if kind == "number":
            items = c.get("items") or []
            if not 1 <= len(items) <= 3:
                problems.append("%s: number needs 1 to 3 items" % w)
            for it in items:
                _need(problems, w + " item", it, ("label", "value"))
        if kind == "notes":
            notes = c.get("notes") or []
            if not 1 <= len(notes) <= 3:
                problems.append("%s: notes needs 1 to 3 notes" % w)
            for n in notes:
                _need(problems, w + " note", n, ("head", "text"))
        if kind == "action":
            if not (c.get("lead") or c.get("note")):
                problems.append("%s: action needs lead or note" % w)
            if c.get("note"):
                _need(problems, w + " note", c["note"], ("head", "text"))
        if c.get("tone", "") not in ("", "blue", "yellow"):
            problems.append("%s: tone must be blue, yellow or left out" % w)
        text = " ".join(card_texts(c))
        if HANGUL.search(text):
            problems.append("%s: card text is English only" % w)
        if EM_DASH in text:
            problems.append("%s: em dash" % w)
    ko, en = str(data.get("caption_ko") or ""), str(data.get("caption_en") or "")
    tags = data.get("hashtags") or []
    if ko and not HANGUL.search(ko):
        problems.append("caption_ko is not Korean")
    if HANGUL.search(en):
        problems.append("caption_en contains Korean")
    if EM_DASH in ko + en:
        problems.append("caption: em dash")
    if re.search(r"(?<![\w.])@\w", ko + "\n" + en):   # an @name becomes a link to whichever account has that name
        problems.append("caption: write a name in plain text, not as an @ mention")
    for name, text in (("caption_ko", ko), ("caption_en", en)):
        m = STALE.search(text) or DATED.search(text)
        if m:
            problems.append("%s: %r goes stale after a day, give the date alone" % (name, m.group(0)))
        seen = set()
        for s in re.split(r"(?<=[.!?])\s+|\n+", text):
            key = norm(s)
            if len(key) >= 15 and key in seen:
                problems.append("%s says the same sentence twice: %r" % (name, s.strip()[:60]))
            seen.add(key)
    in_text = len(re.findall(r"(?<![\w/])#\w", ko + "\n" + en))   # Instagram counts a "#507" in the body as a hashtag too
    if not (isinstance(tags, list) and 3 <= len(tags) <= HASHTAG_LIMIT and all(re.fullmatch(r"#\w+", str(t)) for t in tags)):
        problems.append("hashtags must be 3 to %d words that each start with #" % HASHTAG_LIMIT)
    elif len({str(t).lower() for t in tags}) != len(tags):
        problems.append("hashtags: the same tag is listed twice")
    elif len(tags) + in_text > HASHTAG_LIMIT:
        problems.append("hashtags: %d listed plus %d written with # in the captions, Instagram allows %d in all" % (len(tags), in_text, HASHTAG_LIMIT))
    elif len(caption(data)) > CAPTION_LIMIT:
        problems.append("captions and hashtags together are %d characters, the limit is %d" % (len(caption(data)), CAPTION_LIMIT))
    elif max(len(en.strip()), len(ko.strip()) + 2 + len(" ".join(tags))) > MESSAGE_LIMIT:
        problems.append("each caption must fit one Discord message: at most %d characters (the Korean one counts its hashtags)" % MESSAGE_LIMIT)
    if not str(data.get("source_url") or "").startswith("http"):
        problems.append("source_url must be a link")
    facts = data.get("facts") or []
    if len(facts) < 3:
        problems.append("facts must list at least 3 quotes")
    for f in facts:
        _need(problems, "fact", f, ("claim", "quote"))
    return problems


def verify(data, text):
    """Fact problems: a quote that is not in what the run read, or a number that no such quote states.

    Numbers on the cards and in the English caption must appear in a quote that was found (or in the
    source address), so a figure cannot pass because some unrelated page happened to contain it."""
    problems = []
    if not text:
        return ["no source text: run --fetch on the source first"]
    known = numbers(norm(str(data.get("source_url") or "")))
    for f in data.get("facts") or []:
        quote = norm(str(f.get("quote") or ""))
        if len(quote) < 20:
            problems.append("fact %r: the quote must be at least 20 characters, copied from the source" % f.get("claim"))
        elif quote not in text:
            problems.append("fact %r: quote not found in the source text" % f.get("claim"))
        else:
            known |= numbers(quote)
    places = [("card %d" % i, " ".join(card_texts(c))) for i, c in enumerate(data.get("cards") or [], start=1)]
    for where, shown in places + [("caption_en", str(data.get("caption_en") or ""))]:
        for n in sorted(numbers(norm(shown)) - known):
            problems.append("%s: the number %s is not in any fact quote (quote the source sentence that states it, or remove it)" % (where, n))
    return problems


def lead_addresses():
    """The address each saved lead came from: the first line of its file."""
    out = set()
    for path in lead_files():
        with open(path, encoding="utf-8") as f:
            out.add(f.readline().strip())
    return out


def unchecked(data, primary, leads=()):
    """Numbers shown to readers that rest on a lead alone, sorted.

    leads: the addresses of the saved leads. Digits in source_url count as known only when that
    address is not one of them.

    A number is checked when a fact quote that states it is found in a primary source, or when the
    fact is marked first_hand: the lead is itself the first-hand source of it (its own date, its
    author's own test or opinion)."""
    address = str(data.get("source_url") or "").strip()
    known = set() if address in leads else numbers(norm(address))
    for f in data.get("facts") or []:
        quote = norm(str(f.get("quote") or ""))
        if len(quote) >= 20 and (f.get("first_hand") is True or quote in primary):
            known |= numbers(quote)
    shown = set()
    for text in [" ".join(card_texts(c)) for c in data.get("cards") or []] + [str(data.get("caption_en") or "")]:
        shown |= numbers(norm(ADDRESS.sub(" ", text)))   # digits inside a printed address are not a claim
    return sorted(shown - known)


def _git(args, cwd=None, data=None):
    r = subprocess.run(["git"] + args, cwd=cwd or HERE, input=data, capture_output=True, timeout=60)   # this checkout, wherever it was called from
    if r.returncode:
        raise LogError(r.stderr.decode("utf-8", "replace").strip()[:200] or "git %s failed" % args[0])
    return r.stdout.decode("utf-8", "replace")


def carded(cwd=None):
    """Stories already made into cards, oldest first: the lines of LOG_FILE on the LOG_REF branch."""
    heads = _git(["ls-remote", "--heads", "origin", LOG_REF], cwd)
    if not heads.strip():
        return []
    _git(["fetch", "-q", "origin", "+refs/heads/%s:refs/remotes/origin/%s" % (LOG_REF, LOG_REF)], cwd)
    out = []
    for line in _git(["show", "origin/%s:%s" % (LOG_REF, LOG_FILE)], cwd).splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("source_url"):
            out.append(e)
    return out


def _same_page(a, b):
    def bare(u):   # the address without scheme, www, tracking keys and a closing slash; the rest of the query and the fragment tell pages apart
        u = re.sub(r"^https?://(www\.)?", "", str(u).strip())
        u, _, frag = u.partition("#")
        path, _, query = u.partition("?")
        keep = "&".join(q for q in query.split("&") if q and not re.match(r"(utm_\w+|si|ref|fbclid|gclid)=", q))
        return (path.rstrip("/") + ("?" + keep if keep else "") + ("#" + frag if frag else "")).lower()
    return bare(a) == bare(b)


def repeat_of(data, entries):
    """The earlier entry that used this deck's source on another day, or None."""
    for e in entries:
        if _same_page(e.get("source_url"), data.get("source_url")) and e.get("date") != data.get("date_local"):
            return e
    return None


def record(data, cwd=None):
    """Append this deck to the log branch and push it. The working tree and the current branch are not touched."""
    entries = carded(cwd)
    if any(_same_page(e.get("source_url"), data["source_url"]) and e.get("date") == data["date_local"] for e in entries):
        return "already recorded"
    exists = bool(_git(["ls-remote", "--heads", "origin", LOG_REF], cwd).strip())
    old = _git(["show", "origin/%s:%s" % (LOG_REF, LOG_FILE)], cwd) if exists else ""   # kept as it is, hand edits included
    entry = {"date": str(data["date_local"]), "topic": str(data["topic"]), "source_url": str(data["source_url"])}
    text = old + ("" if not old or old.endswith("\n") else "\n") + json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n"
    blob = _git(["hash-object", "-w", "--stdin"], cwd, text.encode("utf-8")).strip()
    tree = _git(["mktree"], cwd, ("100644 blob %s\t%s\n" % (blob, LOG_FILE)).encode("utf-8")).strip()
    parent = ["-p", "origin/" + LOG_REF] if exists else []
    who = ["-c", "user.name=AI Card News", "-c", "user.email=noreply@anthropic.com"]
    message = "[claude] chore: record card topic %s\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n" % data["date_local"]
    commit = _git(who + ["commit-tree", tree] + parent + ["-m", message], cwd).strip()
    _git(["push", "-q", "origin", "%s:refs/heads/%s" % (commit, LOG_REF)], cwd)
    return "recorded"


def caption(data):
    """The Instagram caption as it is pasted: English, then Korean, then the hashtags."""
    return "%s\n\n%s\n\n%s" % (data["caption_en"].strip(), data["caption_ko"].strip(), " ".join(data["hashtags"]))


def review_prompt(data):
    lines = [REVIEW_BRIEF, "", "=== CARDS (one per line; \\n is a line break, ** marks bold) ==="]
    lines += ["card %d %s" % (i, json.dumps(c, ensure_ascii=False)) for i, c in enumerate(data.get("cards") or [], start=1)]
    lines += ["", "=== CAPTION EN ===", str(data.get("caption_en") or ""), "", "=== CAPTION KO ===", str(data.get("caption_ko") or "")]
    return "\n".join(lines)


def reader_text(data):
    """Only what a reader of the images sees: the text each card type draws, top to bottom, without field names or bold marks."""
    def box(b):
        return [b.get("head"), b.get("text")] if isinstance(b, dict) else []
    out = []
    for i, c in enumerate(data.get("cards") or [], start=1):
        kind = c.get("type")
        if kind == "cover":
            shown = [c.get("title"), c.get("sub"), c.get("big")]
        else:
            shown = [c.get("kicker"), c.get("title")]
            if kind in ("bars", "number"):
                for row in c.get("rows" if kind == "bars" else "items") or []:
                    shown += [row.get("label"), row.get("value")] if isinstance(row, dict) else []
                shown.append(c.get("body"))
            elif kind == "compare":
                shown += box(c.get("left")) + box(c.get("right")) + [c.get("body")]
            elif kind == "notes":
                for n in c.get("notes") or []:
                    shown += box(n)
            elif kind == "action":
                shown += [c.get("lead")] + box(c.get("note"))
            shown.append(c.get("src"))
        out += ["--- card %d ---" % i] + [str(t).replace("**", "") for t in shown if t]
    return "\n".join(out)


def cold_prompt(data):
    return "%s\n\n%s" % (COLD_BRIEF, reader_text(data))


def review(data, key, opener=None):
    """Ask the second reader to edit the copy. Returns its findings as text."""
    return ask(review_prompt(data), key, opener)


def ask(prompt, key, opener=None):
    """Send one prompt to the second reader. Returns the answer; raises ReviewError when it cannot be reached.

    The key travels in a header only and is never part of a message."""
    import http.client
    import urllib.error
    import urllib.request
    body = json.dumps({"contents": [{"role": "user", "parts": [{"text": prompt}]}]}).encode("utf-8")
    req = urllib.request.Request(REVIEW_URL % REVIEW_MODEL, data=body, method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": UA})
    req.add_unredirected_header("x-goog-api-key", key)   # never forwarded to another host
    try:
        # 60 s: shorter than the two minutes a routine's shell gives one command
        with (opener or urllib.request.urlopen)(req, timeout=60) as resp:
            answer = json.loads(resp.read().decode("utf-8"))
        text = "".join(part.get("text", "") for part in answer["candidates"][0]["content"]["parts"]).strip()
    except urllib.error.HTTPError as e:
        raise ReviewError("HTTP %s" % e.code)
    except (OSError, http.client.HTTPException, ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
        raise ReviewError(type(e).__name__)
    if not text:
        raise ReviewError("empty answer")
    return text


class LogError(Exception):
    pass


class ReviewError(Exception):
    pass


def find_chrome():
    for c in ([os.environ.get("CHROME")] if os.environ.get("CHROME") else []) + list(CHROMES):
        for path in glob.glob(c) or [c]:
            found = path if os.path.isfile(path) else shutil.which(path)
            if found:
                return found
    return None


def build_html(data, out_dir):
    with open(os.path.join(HERE, "cards", "template.html"), encoding="utf-8") as f:
        page = f.read()
    with open(os.path.join(HERE, "cards", "theme.json"), encoding="utf-8") as f:
        theme = json.load(f)
    embed = lambda o: json.dumps(o, ensure_ascii=False).replace("<", "\\u003c")
    font = "file://" + os.path.join(HERE, "cards", "fonts", "inter-latin-wght-normal.woff2")
    marks = {"/*__DATA__*/null": embed(data), "/*__THEME__*/null": embed(theme), "__FONT__": font}
    # one pass, so a marker that appears inside card text is left alone
    page = re.sub("|".join(re.escape(m) for m in marks), lambda m: marks[m.group()], page)
    path = os.path.join(out_dir, "cards.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    return path


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    return struct.unpack(">II", head[16:24]) if head[:8] == b"\x89PNG\r\n\x1a\n" else None


def render(data, out_dir=IMG_DIR, chrome=None, run=subprocess.run):
    """Draw every card. Returns (image paths, layout problems)."""
    chrome = chrome or find_chrome()
    if not chrome:
        raise SystemExit("no Chrome or Chromium found: set CHROME to the browser binary")
    shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(out_dir)
    url = "file://" + os.path.abspath(build_html(data, out_dir))
    with tempfile.TemporaryDirectory() as profile:
        base = [chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--user-data-dir=" + profile,
                "--force-device-scale-factor=1", "--window-size=%d,%d" % SIZE, "--virtual-time-budget=3000"]
        dom = run(base + ["--dump-dom", url + "?check=1"], capture_output=True, text=True, timeout=90).stdout
        m = re.search(r"<title>CHECK(.*?)DONE</title>", dom, re.S)
        if not m:
            raise SystemExit("the browser did not finish laying out the cards")
        problems = ["card %d: %s" % (i, p) for i, found in enumerate(json.loads(html.unescape(m.group(1))), start=1) for p in found]
        paths = []
        for i in range(1, len(data["cards"]) + 1):
            path = os.path.abspath(os.path.join(out_dir, "card-%02d.png" % i))
            run(base + ["--screenshot=" + path, "%s?n=%d" % (url, i)], capture_output=True, timeout=90)
            if png_size(path) != SIZE:
                raise SystemExit("card %d came out as %s, expected %dx%d" % (i, png_size(path) if os.path.exists(path) else "no file", SIZE[0], SIZE[1]))
            paths.append(path)
    return paths, problems


def multipart(payload, files):
    """(body, content type) for a Discord webhook message with attachments."""
    boundary = "cards" + uuid.uuid4().hex
    chunks = [b"--%s\r\nContent-Disposition: form-data; name=\"payload_json\"\r\nContent-Type: application/json\r\n\r\n%s\r\n"
              % (boundary.encode(), json.dumps(payload, ensure_ascii=False).encode("utf-8"))]
    for i, path in enumerate(files):
        with open(path, "rb") as f:
            blob = f.read()
        chunks.append(b"--%s\r\nContent-Disposition: form-data; name=\"files[%d]\"; filename=\"%s\"\r\nContent-Type: image/png\r\n\r\n"
                      % (boundary.encode(), i, os.path.basename(path).encode()) + blob + b"\r\n")
    chunks.append(b"--%s--\r\n" % boundary.encode())
    return b"".join(chunks), "multipart/form-data; boundary=" + boundary


def messages(data, prefix="", loose=()):
    """The Discord messages: the images with a header, then each caption ready to copy.

    loose: numbers no primary source confirmed, named in the header so the owner sees them before posting."""
    head = "%s\U0001F9E9 AI 카드 · %s · %s\n원문: <%s>\n올릴지는 직접 정하세요. 아래 두 메시지를 차례로 붙이면 본문이에요 (영어, 한글, 해시태그)." % (
        prefix + " " if prefix else "", data["date_local"], data["topic"], data["source_url"])
    if loose:
        head += "\n\u26a0\ufe0f 1차 자료와 대조하지 못한 숫자: %s (영상이나 기사에 나온 값 그대로예요)" % ", ".join(loose)
    tags = " ".join(data["hashtags"])
    return [head[:2000], data["caption_en"].strip()[:2000], ("%s\n\n%s" % (data["caption_ko"].strip(), tags))[:2000]]


def send(payload, webhook, files=(), opener=None):
    import urllib.request
    if not webhook.startswith("https://"):   # never echo the value: it is a secret
        raise SystemExit("send failed: the webhook value is not an https address (check %s)" % post_discord.ENV)
    payload = dict(payload, username="AI Cards", allowed_mentions={"parse": []})
    if files:
        body, ctype = multipart(payload, files)
    else:
        body, ctype = json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json"
    url = webhook + ("&" if "?" in webhook else "?") + "wait=true"
    req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": ctype, "User-Agent": UA})
    return post_discord.send_request(req, opener or urllib.request.urlopen)


def note(data):
    try:
        return "%s: %s" % (record(data), data["topic"])
    except (LogError, OSError, subprocess.SubprocessError) as e:
        return "record skipped: %s" % e


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cards", nargs="?")
    p.add_argument("--fetch", metavar="URL")
    p.add_argument("--lead", action="store_true")
    p.add_argument("--check", action="store_true")
    p.add_argument("--review", action="store_true")
    p.add_argument("--coldread", action="store_true")
    p.add_argument("--post", action="store_true")
    p.add_argument("--failure")
    p.add_argument("--carded", action="store_true")
    p.add_argument("--record", action="store_true")
    p.add_argument("--again", action="store_true")
    p.add_argument("--prefix", default="")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    webhook = os.environ.get(post_discord.ENV, "").strip()
    if a.lead and not a.fetch:
        p.error("--lead goes with --fetch")
    if a.review and a.coldread:
        p.error("--review and --coldread are two steps: run one at a time")
    if a.fetch:
        try:
            path, n = save_source(a.fetch, lead=a.lead)
        except FetchError as e:
            print("fetch failed: %s" % e)
            return 1
        print("saved %s: %d characters" % (path, n))
        return 0
    if a.carded:
        try:
            entries = carded()
        except (LogError, OSError, subprocess.SubprocessError) as e:
            print("no list of earlier cards: %s" % e)
            return 0
        print("\n".join("%s · %s · %s" % (e.get("date"), e.get("topic"), e.get("source_url")) for e in entries) or "no earlier cards recorded")
        return 0
    if a.failure:
        date, wd = post_discord.local_date()
        text = "%s⚠️ AI 카드 · %s (%s): 오늘은 카드가 없어요. %s" % (a.prefix + " " if a.prefix else "", date, wd, a.failure[:1500])
        if a.dry_run or not webhook:
            print(text if a.dry_run else "send skipped: no webhook (%s unset)" % post_discord.ENV)
            return 0
        print("posted: HTTP %s" % send({"content": text[:2000]}, webhook))
        return 0
    if not a.cards or not (a.check or a.post or a.review or a.coldread or a.record):
        p.error("give cards.json with --check, --review, --coldread, --post or --record, or use --fetch, --carded or --failure")
    with open(a.cards, encoding="utf-8") as f:
        data = json.load(f)
    if a.review or a.coldread:
        step = "review" if a.review else "cold read"
        if a.dry_run:   # what the reader is sent, for a reader reached some other way
            print(review_prompt(data) if a.review else cold_prompt(data))
            return 0
        key = os.environ.get(REVIEW_ENV, "").strip()
        if not key:
            print("%s skipped: no second reader (%s unset)" % (step, REVIEW_ENV))
            return 0
        try:
            print("%s:\n%s" % ("second reader" if a.review else "cold reader", review(data, key) if a.review else ask(cold_prompt(data), key)))
        except ReviewError as e:
            print("%s skipped: the second reader did not answer (%s)" % (step, e))
        return 0
    if a.record and not (a.check or a.post):   # needs only date_local, topic and source_url, so a three-key file will do
        if not (isinstance(data, dict) and all(str(data.get(k) or "").strip() for k in ("date_local", "topic", "source_url"))):
            print("record needs date_local, topic and source_url")
            return 1
        print("would record: %s" % data["topic"] if a.dry_run else note(data))
        return 0
    problems = validate(data)
    if not problems:
        problems = verify(data, corpus())
    if not problems and not a.again:
        try:
            again = repeat_of(data, carded())
        except (LogError, OSError, subprocess.SubprocessError):
            again = None   # no list to compare with (offline, no remote): the check goes on without it
        if again:
            problems = ["this source was already made into cards on %s (%s): pick another story (--again when the owner asked for this one)" % (again.get("date"), again.get("topic"))]
    if problems:
        print("cards invalid:\n  " + "\n  ".join(problems))
        return 1
    paths, layout = render(data)
    if layout:
        print("cards do not fit:\n  " + "\n  ".join(layout))
        return 1
    print("cards ok: %d images in %s" % (len(paths), IMG_DIR))
    loose = unchecked(data, corpus(leads=False), lead_addresses()) if lead_files() else []
    if loose:
        print("not checked against a primary source: %s" % ", ".join(loose))
    if a.record and not a.post:
        print(note(data))
    if not a.post:
        return 0
    texts = messages(data, a.prefix, loose)
    if a.dry_run:
        print("\n---\n".join(texts))
        return 0
    if not webhook:
        print("send skipped: no webhook (%s unset)" % post_discord.ENV)
        return 0
    print("posted: HTTP %s" % send({"content": texts[0]}, webhook, paths))
    for t in texts[1:]:
        print("posted: HTTP %s" % send({"content": t}, webhook))
    if not a.prefix:   # a test post is not a card the owner was shown as today's
        print(note(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
