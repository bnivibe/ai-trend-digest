#!/usr/bin/env python3
"""Turn out/cards.json into Instagram-size card images and post them to Discord for review.

  python3 cards.py --fetch URL                 # save a source page as text under out/card-src/
  python3 cards.py out/cards.json --check      # validate, check facts, render, check layout
  python3 cards.py out/cards.json --post       # --check, then post images and captions
  python3 cards.py out/cards.json --post --dry-run   # everything except the send
  python3 cards.py --failure "reason"          # post a short notice instead of cards

Nothing here publishes to Instagram: the owner picks what to post from the Discord channel.
Env: AI_TREND_DISCORD_WEBHOOK (the digest's channel) and optionally CHROME (browser binary).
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
CAPTION_LIMIT = 2200   # Instagram's caption limit; the two languages and the tags share it
MIN_SOURCE_CHARS = 500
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


def save_source(url, fetcher=fetch):
    os.makedirs(SRC_DIR, exist_ok=True)
    text = page_text(fetcher(url, retries=1))
    if len(text) < MIN_SOURCE_CHARS:
        raise FetchError("only %d characters of text: a blocked, empty or script-only page" % len(text))
    n = len(glob.glob(os.path.join(SRC_DIR, "*.txt"))) + 1
    path = os.path.join(SRC_DIR, "%d.txt" % n)
    with open(path, "w", encoding="utf-8") as f:
        f.write(url + "\n" + text)
    return path, len(text)


def corpus(candidates="out/candidates.json"):
    """Everything this run really read: saved source pages plus the collector's titles and snippets."""
    parts = []
    for path in sorted(glob.glob(os.path.join(SRC_DIR, "*.txt"))):
        with open(path, encoding="utf-8") as f:
            parts.append(f.read())
    if os.path.exists(candidates):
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
    if not (isinstance(tags, list) and 3 <= len(tags) <= 6 and all(re.fullmatch(r"#\w+", str(t)) for t in tags)):
        problems.append("hashtags must be 3 to 6 words that each start with #")
    elif len(caption(data)) > CAPTION_LIMIT:
        problems.append("captions and hashtags together are %d characters, the limit is %d" % (len(caption(data)), CAPTION_LIMIT))
    elif max(len(ko.strip()), len(en.strip()) + 2 + len(" ".join(tags))) > MESSAGE_LIMIT:
        problems.append("each caption must fit one Discord message: at most %d characters (the English one counts its hashtags)" % MESSAGE_LIMIT)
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


def caption(data):
    return "%s\n\n%s\n\n%s" % (data["caption_ko"].strip(), data["caption_en"].strip(), " ".join(data["hashtags"]))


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


def messages(data, prefix=""):
    """The Discord messages: the images with a header, then each caption ready to copy."""
    head = "%s\U0001F9E9 AI 카드 · %s · %s\n원문: <%s>\n올릴지는 직접 정하세요. 아래 두 메시지가 한글과 영어 본문이에요." % (
        prefix + " " if prefix else "", data["date_local"], data["topic"], data["source_url"])
    tags = " ".join(data["hashtags"])
    return [head[:2000], data["caption_ko"].strip()[:2000], ("%s\n\n%s" % (data["caption_en"].strip(), tags))[:2000]]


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


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cards", nargs="?")
    p.add_argument("--fetch", metavar="URL")
    p.add_argument("--check", action="store_true")
    p.add_argument("--post", action="store_true")
    p.add_argument("--failure")
    p.add_argument("--prefix", default="")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    webhook = os.environ.get(post_discord.ENV, "").strip()
    if a.fetch:
        try:
            path, n = save_source(a.fetch)
        except FetchError as e:
            print("fetch failed: %s" % e)
            return 1
        print("saved %s: %d characters" % (path, n))
        return 0
    if a.failure:
        date, wd = post_discord.local_date()
        text = "%s⚠️ AI 카드 · %s (%s): 오늘은 카드가 없어요. %s" % (a.prefix + " " if a.prefix else "", date, wd, a.failure[:1500])
        if a.dry_run or not webhook:
            print(text if a.dry_run else "send skipped: no webhook (%s unset)" % post_discord.ENV)
            return 0
        print("posted: HTTP %s" % send({"content": text[:2000]}, webhook))
        return 0
    if not a.cards or not (a.check or a.post):
        p.error("give cards.json with --check or --post, or use --fetch or --failure")
    with open(a.cards, encoding="utf-8") as f:
        data = json.load(f)
    problems = validate(data)
    if not problems:
        problems = verify(data, corpus())
    if problems:
        print("cards invalid:\n  " + "\n  ".join(problems))
        return 1
    paths, layout = render(data)
    if layout:
        print("cards do not fit:\n  " + "\n  ".join(layout))
        return 1
    print("cards ok: %d images in %s" % (len(paths), IMG_DIR))
    if not a.post:
        return 0
    texts = messages(data, a.prefix)
    if a.dry_run:
        print("\n---\n".join(texts))
        return 0
    if not webhook:
        print("send skipped: no webhook (%s unset)" % post_discord.ENV)
        return 0
    print("posted: HTTP %s" % send({"content": texts[0]}, webhook, paths))
    for t in texts[1:]:
        print("posted: HTTP %s" % send({"content": t}, webhook))
    return 0


if __name__ == "__main__":
    sys.exit(main())
