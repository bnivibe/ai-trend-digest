import copy
import io
import json
import os
import tempfile
import unittest
import urllib.error
from unittest import mock

import cards
from tests.test_prompts import read

SOURCE = ("https://example.org/release Example Labs released Model 2.0 today. At Medium effort, Model 2.0 scores 56% "
          "to Model 1.5’s 31% at a lower cost per run. Model 2.0 costs $4 per million input tokens and $20 per "
          "million output tokens. The safeguards are strict and may block some work until January 3.")


def deck():
    return {
        "date_local": "2026-09-09", "topic": "Model 2.0", "source_url": "https://example.org/release",
        "cards": [
            {"type": "cover", "title": "Same price.\nBetter scores.", "sub": "What changed in Model 2.0?", "big": "2.0"},
            {"type": "bars", "kicker": "Coding", "title": "A big gap", "src": "Example Labs",
             "rows": [{"label": "Model 1.5", "value": "31%", "pct": 31, "tone": "old"}, {"label": "Model 2.0", "value": "56%", "pct": 56}]},
            {"type": "number", "kicker": "Price", "title": "Prices", "src": "Example Labs",
             "items": [{"label": "Input", "value": "$4"}, {"label": "Output", "value": "$20"}]},
            {"type": "compare", "kicker": "Then and now", "title": "Two models", "src": "Example Labs",
             "left": {"head": "Model 1.5", "text": "Scored 31%"}, "right": {"head": "Model 2.0", "text": "Scored **56%**"}},
            {"type": "notes", "kicker": "Caveat", "title": "One thing", "src": "Example Labs",
             "notes": [{"head": "Strict safeguards", "text": "They may block some work until January 3."}]},
            {"type": "action", "kicker": "Try today", "title": "Run it", "lead": "Use the same prompt.", "src": "Source: example.org/release"},
        ],
        "facts": [{"claim": "56 vs 31", "quote": "Model 2.0 scores 56% to Model 1.5’s 31% at a lower cost per run"},
                  {"claim": "price", "quote": "costs $4 per million input tokens and $20 per million output tokens"},
                  {"claim": "caveat", "quote": "may block some work until January 3"}],
        "caption_ko": "예시 발표를 읽었어요.", "caption_en": "I read the example announcement.",
        "hashtags": ["#AInews", "#developers", "#example"],
    }


class Validate(unittest.TestCase):
    def test_good_deck(self):
        self.assertEqual(cards.validate(deck()), [])

    def test_catches_shape_problems(self):
        d = deck()
        d["cards"][1]["rows"][0]["pct"] = 13          # bar length must be the number shown
        d["cards"][2]["title"] = "가격"                # card text is English only
        d["cards"][3]["body"] = "A dash \u2014 here"
        d["cards"].append(d["cards"].pop(1))           # the action card is no longer last
        d["hashtags"] = ["AInews"]
        d["caption_en"] = "영어가 아님"
        d["facts"] = d["facts"][:1]
        text = "\n".join(cards.validate(d))
        for expected in ("pct 13 is not the number shown", "English only", "em dash", "action card is the last",
                         "hashtags must be", "caption_en contains Korean", "at least 3 quotes"):
            self.assertIn(expected, text)

    def test_caption_limit_counts_both_languages(self):
        d = deck()
        d["caption_ko"] = "가" * 1200
        d["caption_en"] = "a" * 1200
        self.assertTrue(any("the limit is 2200" in p for p in cards.validate(d)))


class Verify(unittest.TestCase):
    def test_good_deck_matches_the_source(self):
        self.assertEqual(cards.verify(deck(), cards.norm(SOURCE)), [])

    def test_invented_number_and_quote(self):
        d = deck()
        d["cards"][1]["rows"][1].update(value="65%", pct=65)
        d["facts"][0]["quote"] = "Model 2.0 scores 65% which is not what the page says"
        problems = "\n".join(cards.verify(d, cards.norm(SOURCE)))
        self.assertIn("card 2: the number 65 is not in the source text", problems)
        self.assertIn("quote not found", problems)

    def test_number_spellings(self):
        self.assertEqual(cards.numbers("63.0% of 1,000 and 2.50"), {"63", "1000", "2.5"})
        self.assertEqual(cards.verify(deck(), ""), ["no source text: run --fetch on the source first"])

    def test_short_quote_is_refused(self):
        d = deck()
        d["facts"][0]["quote"] = "56%"
        self.assertTrue(any("at least 20 characters" in p for p in cards.verify(d, cards.norm(SOURCE))))


class Sources(unittest.TestCase):
    def test_page_text_drops_markup_and_scripts(self):
        page = "<html><script>var x = '<b>no</b>';</script><style>p{}</style><p>Scores&nbsp;56% &amp; up</p><!-- gone --></html>"
        self.assertEqual(cards.page_text(page), "Scores 56% & up")

    def test_save_source_and_corpus(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cards, "SRC_DIR", os.path.join(tmp, "src")):
            with self.assertRaises(cards.FetchError):
                cards.save_source("https://example.org/empty", fetcher=lambda url, retries: "<p>blocked</p>")
            path, n = cards.save_source("https://example.org/release", fetcher=lambda url, retries: "<p>%s</p>" % (SOURCE * 3))
            self.assertTrue(path.endswith("1.txt"))
            cand = os.path.join(tmp, "candidates.json")
            with open(cand, "w", encoding="utf-8") as f:
                json.dump({"candidates": [{"title": "Snippet Title", "snippet": "only in the snippet"}]}, f)
            text = cards.corpus(cand)
            self.assertIn("model 1.5's 31%", text)   # curly quote and case normalised
            self.assertIn("only in the snippet", text)


class Build(unittest.TestCase):
    def test_html_embeds_data_safely(self):
        d = deck()
        d["cards"][0]["sub"] = "</script><script>alert(1)</script>"
        with tempfile.TemporaryDirectory() as tmp:
            with open(cards.build_html(d, tmp), encoding="utf-8") as f:
                page = f.read()
        self.assertNotIn("</script><script>alert", page)
        self.assertNotIn("__DATA__", page)
        self.assertNotIn("__FONT__", page)
        self.assertEqual(page.count("</script>"), 1)

    def test_render_reports_layout_problems_and_wrong_size(self):
        png = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (1080).to_bytes(4, "big") + (1350).to_bytes(4, "big")

        def fake(cmd, **kw):
            shot = [c for c in cmd if c.startswith("--screenshot=")]
            if shot:
                with open(shot[0].split("=", 1)[1], "wb") as f:
                    f.write(png)
            title = "CHECK" + json.dumps([["too much text for the card"]] + [[]] * 5).replace('"', "&quot;") + "DONE"
            return mock.Mock(stdout="<html><title>%s</title></html>" % title)

        with tempfile.TemporaryDirectory() as tmp:
            paths, problems = cards.render(deck(), os.path.join(tmp, "img"), chrome="chrome", run=fake)
            self.assertEqual(len(paths), 6)
            self.assertEqual(problems, ["card 1: too much text for the card"])
            with self.assertRaises(SystemExit):
                cards.render(deck(), os.path.join(tmp, "img"), chrome="chrome", run=lambda cmd, **kw: mock.Mock(stdout=""))


class Send(unittest.TestCase):
    def test_messages_and_multipart(self):
        texts = cards.messages(deck(), prefix="[TEST]")
        self.assertEqual(len(texts), 3)
        self.assertTrue(texts[0].startswith("[TEST] "))
        self.assertIn("<https://example.org/release>", texts[0])
        self.assertTrue(texts[2].endswith("#AInews #developers #example"))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "card-01.png")
            with open(path, "wb") as f:
                f.write(b"PNGDATA")
            body, ctype = cards.multipart({"content": "한글"}, [path])
        boundary = ctype.split("boundary=")[1].encode()
        self.assertEqual(body.count(b"--" + boundary), 3)
        self.assertIn('name="files[0]"; filename="card-01.png"'.encode(), body)
        self.assertIn("한글".encode("utf-8"), body)
        self.assertIn(b"PNGDATA", body)

    def test_send_never_pings_and_reports_errors(self):
        ok = mock.MagicMock()
        ok.__enter__.return_value.status = 200
        opener = mock.Mock(return_value=ok)
        self.assertEqual(cards.send({"content": "@everyone hi"}, "https://discord.example/webhook", opener=opener), 200)
        req = opener.call_args[0][0]
        self.assertTrue(req.full_url.endswith("?wait=true"))
        self.assertEqual(json.loads(req.data)["allowed_mentions"], {"parse": []})
        err = urllib.error.HTTPError("http://w", 400, "bad", {}, io.BytesIO(b"too large"))
        with self.assertRaises(SystemExit) as cm:
            cards.send({"content": "x"}, "https://discord.example/webhook", opener=mock.Mock(side_effect=err))
        self.assertIn("HTTP 400: too large", str(cm.exception))

    def test_main_without_webhook_sends_nothing(self):
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch("cards.send") as send, mock.patch("builtins.print") as out:
            os.environ.pop("AI_TREND_DISCORD_WEBHOOK", None)
            self.assertEqual(cards.main(["--failure", "nothing readable"]), 0)
            send.assert_not_called()
            self.assertIn("send skipped", out.call_args[0][0])


class Prompts(unittest.TestCase):
    def test_prompts_have_no_em_dash_and_name_the_checks(self):
        for name in ("cards.md", "cards-routine.md"):
            self.assertNotIn("\u2014", read(name), name)
        self.assertIn("--check", read("cards.md"))
        self.assertIn("prompt/cards.md", read("cards-routine.md"))

    def test_schema_example_in_prompt_is_valid_json(self):
        block = read("cards.md").split("```json", 1)[1].split("```", 1)[0]
        self.assertEqual(json.loads(block)["cards"][0]["type"], "cover")

    def test_theme_names_a_theme_the_template_has(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "cards", "theme.json"), encoding="utf-8") as f:
            theme = json.load(f)
        with open(os.path.join(here, "cards", "template.html"), encoding="utf-8") as f:
            self.assertIn(".t-%s{" % theme["theme"], f.read())
        self.assertEqual(set(theme), {"theme", "series", "handle"})
