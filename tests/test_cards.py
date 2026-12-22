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
        "caption_ko": "예시 발표를 읽었어요.", "caption_en": "I read the example announcement. Write to a@example.org.",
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
        d["caption_ko"] += " 채널 @examplechannel 영상"   # the mail address in the good deck is not a mention
        d["facts"] = d["facts"][:1]
        text = "\n".join(cards.validate(d))
        for expected in ("pct 13 is not the number shown", "English only", "em dash", "action card is the last",
                         "hashtags must be", "caption_en contains Korean", "not as an @ mention", "at least 3 quotes"):
            self.assertIn(expected, text)

    def test_malformed_rows_are_reported_not_crashed_on(self):
        d = deck()
        d["cards"][1]["rows"] = ["oops", {"label": "A", "value": "3.5.1", "pct": 3.5}, {"label": "B", "value": "9%", "pct": float("nan")}]
        d["cards"][2] = "not a card"
        text = "\n".join(cards.validate(d))
        self.assertIn("card 2 row: missing label", text)
        self.assertIn("every row needs a positive number in pct", text)
        self.assertIn("card 3: must be an object", text)

    def test_hashtags_fill_up_to_thirty_counting_those_in_the_captions(self):
        d = deck()
        d["hashtags"] = ["#tag%d" % i for i in range(27)] + ["#\uac1c\ubc1c\uc790", "#\uc778\uacf5\uc9c0\ub2a5", "#AI"]
        self.assertFalse(any("hashtags" in p for p in cards.validate(d)))
        d["caption_en"] += " Episode #507."
        self.assertTrue(any("Instagram allows 30" in p for p in cards.validate(d)))
        d = deck()
        d["hashtags"] = ["#tag%d" % i for i in range(30)]
        d["caption_en"] += " Written in C# (see page#top and https://example.org/a/#top)."
        self.assertFalse(any("hashtags" in p for p in cards.validate(d)))
        d = deck()
        d["hashtags"] = ["#AI", "#developers", "#ai"]
        self.assertTrue(any("listed twice" in p for p in cards.validate(d)))

    def test_each_caption_must_fit_one_message(self):
        d = deck()
        d["caption_ko"] = "가" * 1990   # fits alone, not with its hashtags
        self.assertTrue(any("one Discord message" in p for p in cards.validate(d)))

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
        self.assertIn("card 2: the number 65 is not in any fact quote", problems)
        self.assertIn("quote not found", problems)

    def test_number_spellings(self):
        self.assertEqual(cards.numbers("63.0% of 1,000 and 2.50"), {"63", "1000", "2.50"})
        self.assertEqual(cards.verify(deck(), ""), ["no source text: run --fetch on the source first"])

    def test_number_from_an_unrelated_page_does_not_pass(self):
        d = deck()
        d["cards"][4]["notes"][0]["text"] = "They may block 40% of work until January 3."
        d["caption_en"] = "It is 97% cheaper."
        problems = "\n".join(cards.verify(d, cards.norm(SOURCE + " Another story lists 40 tips and 97 tricks.")))
        self.assertIn("card 5: the number 40 is not in any fact quote", problems)
        self.assertIn("caption_en: the number 97 is not in any fact quote", problems)

    def test_numbers_in_the_source_address_are_allowed(self):
        d = deck()
        d["source_url"] = "https://example.org/2026/09/release"
        d["cards"][5]["src"] = "Source: example.org/2026/09/release"
        self.assertEqual(cards.verify(d, cards.norm(SOURCE)), [])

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
        d["topic"] = "/*__THEME__*/null and __FONT__ stay as text"
        with tempfile.TemporaryDirectory() as tmp:
            with open(cards.build_html(d, tmp), encoding="utf-8") as f:
                page = f.read()
        self.assertNotIn("</script><script>alert", page)
        self.assertNotIn("__DATA__", page)
        self.assertNotIn('"__FONT__"', page.split("<style>")[1].split("</style>")[0])
        self.assertEqual(page.count("</script>"), 1)
        self.assertIn("/*__THEME__*/null and __FONT__ stay as text", page)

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
        self.assertFalse(cards.HANGUL.search(texts[1]))   # English first, so pasting in order gives the caption
        self.assertTrue(cards.HANGUL.search(texts[2]))
        self.assertTrue(cards.caption(deck()).startswith(deck()["caption_en"].strip()))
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
        with self.assertRaises(SystemExit) as cm:
            cards.send({"content": "x"}, '"https://discord.example/secret"', opener=opener)
        self.assertNotIn("secret", str(cm.exception))

    def test_main_without_webhook_sends_nothing(self):
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch("cards.send") as send, mock.patch("builtins.print") as out:
            os.environ.pop("AI_TREND_DISCORD_WEBHOOK", None)
            self.assertEqual(cards.main(["--failure", "nothing readable"]), 0)
            send.assert_not_called()
            self.assertIn("send skipped", out.call_args[0][0])


class Review(unittest.TestCase):
    def test_stale_time_words_are_rejected_in_captions_only(self):
        d = deck()
        d["caption_en"] += " It came out yesterday."
        d["caption_ko"] += " 어제 나왔어요."
        problems = [x for x in cards.validate(d) if "stale" in x]
        self.assertEqual(len(problems), 2)
        d = deck()
        d["cards"][-1]["kicker"] = "Try today"
        self.assertFalse([x for x in cards.validate(d) if "stale" in x])

    def test_review_sends_the_copy_and_keeps_the_key_out_of_messages(self):
        answer = mock.MagicMock()
        answer.__enter__.return_value.read.return_value = json.dumps(
            {"candidates": [{"content": {"parts": [{"text": "no findings"}]}}]}).encode()
        opener = mock.Mock(return_value=answer)
        self.assertEqual(cards.review(deck(), "k-123", opener=opener), "no findings")
        req = opener.call_args[0][0]
        self.assertNotIn("k-123", req.full_url)
        self.assertEqual(req.unredirected_hdrs.get("X-goog-api-key"), "k-123")
        self.assertNotIn("X-goog-api-key", req.headers)   # so a redirect cannot carry it elsewhere
        sent = json.loads(req.data)["contents"][0]["parts"][0]["text"]
        self.assertIn("=== CAPTION KO ===", sent)
        self.assertIn(deck()["cards"][0]["title"].split("\n")[0], sent)
        err = urllib.error.HTTPError("http://g", 429, "quota", {}, io.BytesIO(b"k-123"))
        with self.assertRaises(cards.ReviewError) as cm:
            cards.review(deck(), "k-123", opener=mock.Mock(side_effect=err))
        self.assertEqual(str(cm.exception), "HTTP 429")
        import http.client
        for failure in (http.client.IncompleteRead(b""), TimeoutError(), ValueError("k-123")):
            with self.assertRaises(cards.ReviewError) as cm:
                cards.review(deck(), "k-123", opener=mock.Mock(side_effect=failure))
            self.assertNotIn("k-123", str(cm.exception))
        for shape in ({"candidates": [{"content": {"parts": ["text"]}}]}, {"candidates": [{"content": {"parts": [{"text": " "}]}}]}, []):
            answer.__enter__.return_value.read.return_value = json.dumps(shape).encode()
            with self.assertRaises(cards.ReviewError):
                cards.review(deck(), "k-123", opener=opener)

    def test_stale_check_leaves_ordinary_korean_and_dates_alone(self):
        for ok in ("이번 주요 변경은 가격이에요.", "이번 주제는 퍼즐이에요.", "오늘날 모델은 달라요.", "영어제목은 그대로예요.", "12월 21일에 나왔어요."):
            self.assertIsNone(cards.STALE.search(ok), ok)
        for bad in ("이번 주에 나왔어요.", "이번주 소식", "오늘 나왔어요.", "어제는 없었어요.", "Out this week.", "Try it Today"):
            self.assertIsNotNone(cards.STALE.search(bad), bad)

    def test_a_failed_review_call_is_skipped_not_fatal(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "cards.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(deck(), f)
            with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k-123"}), mock.patch("builtins.print") as out, \
                    mock.patch("cards.review", side_effect=cards.ReviewError("HTTP 503")):
                self.assertEqual(cards.main([path, "--review"]), 0)
            self.assertIn("review skipped", out.call_args[0][0])
            self.assertNotIn("k-123", out.call_args[0][0])

    def test_review_without_a_key_is_skipped_and_says_so(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "cards.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(deck(), f)
            with mock.patch.dict(os.environ, {}, clear=False), mock.patch("builtins.print") as out:
                os.environ.pop("GEMINI_API_KEY", None)
                self.assertEqual(cards.main([path, "--review"]), 0)
            self.assertIn("review skipped", out.call_args[0][0])


class Leads(unittest.TestCase):
    def test_a_lead_is_saved_apart_and_left_out_of_the_primary_text(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cards, "SRC_DIR", os.path.join(tmp, "src")):
            self.assertEqual(cards.lead_files(), [])
            lead, _ = cards.save_source("https://example.org/video", fetcher=lambda url, retries: "<p>%s</p>" % ("A video says 4,321 clicks. " * 30), lead=True)
            first, _ = cards.save_source("https://example.org/release", fetcher=lambda url, retries: "<p>%s</p>" % (SOURCE * 3))
            self.assertTrue(lead.endswith("lead-1.txt"))
            self.assertTrue(first.endswith(os.sep + "2.txt"))
            self.assertEqual(cards.lead_files(), [lead])
            self.assertEqual(cards.lead_addresses(), {"https://example.org/video"})
            cand = os.path.join(tmp, "candidates.json")
            with open(cand, "w", encoding="utf-8") as f:
                json.dump({"candidates": [{"title": "A talk about it", "snippet": "someone repeats 4,321 clicks"}]}, f)
            self.assertIn("someone repeats 4,321 clicks", cards.corpus(cand))
            primary = cards.corpus(cand, leads=False)   # no lead, and no collector snippet either
            self.assertNotIn("4,321 clicks", primary)
            self.assertIn("model 2.0 scores 56%", primary)
            os.remove(lead)   # a removed file must not make the next save overwrite 2.txt
            third, _ = cards.save_source("https://example.org/more", fetcher=lambda url, retries: "<p>%s</p>" % (SOURCE * 3))
            self.assertTrue(third.endswith(os.sep + "3.txt"))

    def test_numbers_that_only_a_lead_states_are_listed(self):
        d = deck()
        primary = cards.norm(SOURCE)
        self.assertEqual(cards.unchecked(d, primary), [])
        d["cards"][1]["body"] = "The video counted 4,321 clicks on December 9."
        d["facts"] += [{"claim": "clicks", "quote": "A video says 4,321 clicks in the test"},
                       {"claim": "video date", "quote": "This video was published on December 9", "first_hand": True}]
        self.assertEqual(cards.unchecked(d, primary), ["4321"])
        d["facts"][-2]["first_hand"] = "yes"   # only a real true counts
        self.assertEqual(cards.unchecked(d, primary), ["4321"])
        self.assertEqual(cards.unchecked(d, primary + " a video says 4,321 clicks in the test"), [])
        d["source_url"] = "https://example.org/watch?v=ab4321x"   # digits in a lead's own address prove nothing
        self.assertEqual(cards.unchecked(d, primary), [])
        self.assertEqual(cards.unchecked(d, primary, {"https://example.org/watch?v=ab4321x"}), ["4321"])
        d["cards"][1]["body"] = "See the video."
        d["cards"][-1]["src"] = "Source: example.org/watch?v=ab9x7\nShort link: exmpl.be/k9w4"   # a printed address is not a number
        self.assertEqual(cards.unchecked(d, primary, {"https://example.org/watch?v=ab4321x"}), [])

    def test_check_names_unchecked_numbers_only_when_a_lead_was_saved(self):
        d = deck()
        d["cards"][1]["body"] = "The video counted 4,321 clicks."
        d["facts"].append({"claim": "clicks", "quote": "A video says 4,321 clicks in the test"})
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cards, "SRC_DIR", os.path.join(tmp, "src")), \
                mock.patch("cards.render", return_value=(["a.png"], [])):
            os.makedirs(cards.SRC_DIR)
            path = os.path.join(tmp, "cards.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(d, f)

            def said():
                with mock.patch("builtins.print") as out:
                    self.assertEqual(cards.main([path, "--check"]), 0)
                return [c[0][0] for c in out.call_args_list]
            with open(os.path.join(cards.SRC_DIR, "1.txt"), "w", encoding="utf-8") as f:
                f.write("https://example.org/release\n" + SOURCE)
            with open(os.path.join(tmp, "candidates.json"), "w", encoding="utf-8") as f:
                json.dump({"candidates": [{"title": "talk", "snippet": "A video says 4,321 clicks in the test"}]}, f)
            with mock.patch("cards.corpus", side_effect=lambda leads=True, c=cards.corpus: c(os.path.join(tmp, "candidates.json"), leads)):
                self.assertEqual(said(), ["cards ok: 1 images in %s" % cards.IMG_DIR])   # no lead file: nothing new is printed
            with open(os.path.join(cards.SRC_DIR, "1.txt"), "w", encoding="utf-8") as f:
                f.write("https://example.org/release\n" + SOURCE)
            with open(os.path.join(cards.SRC_DIR, "lead-2.txt"), "w", encoding="utf-8") as f:
                f.write("https://example.org/video\nA video says 4,321 clicks in the test.")
            self.assertEqual(said()[1], "not checked against a primary source: 4321")

    def test_the_owner_sees_unchecked_numbers_in_the_first_message(self):
        self.assertNotIn("1차 자료", cards.messages(deck())[0])
        texts = cards.messages(deck(), loose=["12", "4321"])
        self.assertIn("1차 자료와 대조하지 못한 숫자: 12, 4321", texts[0])
        self.assertNotIn("1차 자료", texts[1] + texts[2])


class ColdRead(unittest.TestCase):
    def test_the_cold_reader_gets_only_what_is_printed_on_the_cards(self):
        d = deck()
        sent = cards.cold_prompt(d)
        self.assertIn("--- card 2 ---", sent)
        self.assertIn("Scored 56%", sent)            # bold marks removed
        self.assertNotIn("**", sent.split("--- card 1 ---", 1)[1])
        for hidden in (d["caption_en"], d["caption_ko"], d["facts"][0]["quote"], '"type"', "#AInews"):
            self.assertNotIn(hidden, sent)
        d["cards"][2]["body"] = "Per million tokens."
        d["cards"][4]["body"] = "never drawn on a notes card"
        sent = cards.reader_text(d)
        card3 = sent.split("--- card 3 ---")[1].split("--- card 4 ---")[0].split("\n")
        self.assertEqual(card3[1:-1], ["Price", "Prices", "Input", "$4", "Output", "$20", "Per million tokens.", "Example Labs"])   # as drawn
        self.assertNotIn("never drawn", sent)
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            cards.main(["x.json", "--review", "--coldread"])
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            cards.main(["x.json", "--check", "--lead"])

    def run_main(self, args, env=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "cards.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(deck(), f)
            with mock.patch.dict(os.environ, env or {}, clear=False), mock.patch("builtins.print") as out:
                if not env:
                    os.environ.pop("GEMINI_API_KEY", None)
                code = cards.main([path] + args)
            return code, out.call_args[0][0]

    def test_cold_read_is_skipped_without_a_key_and_when_the_call_fails(self):
        self.assertEqual(self.run_main(["--coldread"]), (0, "cold read skipped: no second reader (GEMINI_API_KEY unset)"))
        with mock.patch("cards.ask", side_effect=cards.ReviewError("HTTP 503")):
            code, said = self.run_main(["--coldread"], {"GEMINI_API_KEY": "k-123"})
        self.assertEqual(code, 0)
        self.assertIn("cold read skipped", said)
        self.assertNotIn("k-123", said)

    def test_cold_read_prints_the_answer_and_dry_run_prints_what_is_sent(self):
        with mock.patch("cards.ask", return_value="card 2: clear") as ask:
            code, said = self.run_main(["--coldread"], {"GEMINI_API_KEY": "k-123"})
        self.assertEqual((code, said), (0, "cold reader:\ncard 2: clear"))
        self.assertEqual(ask.call_args[0], (cards.cold_prompt(deck()), "k-123"))
        with mock.patch("cards.ask") as ask:
            self.assertEqual(self.run_main(["--coldread", "--dry-run"], {"GEMINI_API_KEY": "k-123"}), (0, cards.cold_prompt(deck())))
            self.assertEqual(self.run_main(["--review", "--dry-run"]), (0, cards.review_prompt(deck())))
            ask.assert_not_called()


class Prompts(unittest.TestCase):
    def test_prompts_have_no_em_dash_and_name_the_checks(self):
        for name in ("cards.md", "cards-routine.md"):
            self.assertNotIn("\u2014", read(name), name)
        self.assertIn("--check", read("cards.md"))
        self.assertIn("--review", read("cards.md"))
        self.assertIn("--coldread", read("cards.md"))
        self.assertIn("--lead", read("cards.md"))
        self.assertIn("--coldread", read("cards-routine.md"))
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

_real_carded = cards.carded


def setUpModule():
    cards.carded = lambda cwd=None: []   # no test reaches the real remote


def tearDownModule():
    cards.carded = _real_carded


class CardedLogTest(unittest.TestCase):
    def test_record_then_list_then_refuse_the_same_source_on_another_day(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            origin, work = os.path.join(tmp, "origin.git"), os.path.join(tmp, "work")
            subprocess.run(["git", "init", "-q", "--bare", origin], check=True)
            subprocess.run(["git", "clone", "-q", origin, work], check=True, capture_output=True)
            self.assertEqual(_real_carded(work), [])
            first = deck()
            with mock.patch.object(cards, "carded", _real_carded):
                self.assertEqual(cards.record(first, work), "recorded")
                self.assertEqual(cards.record(first, work), "already recorded")
                second = dict(deck(), date_local="2026-09-10", topic="Other", source_url="https://example.org/other")
                self.assertEqual(cards.record(second, work), "recorded")
            entries = _real_carded(work)
            self.assertEqual([e["topic"] for e in entries], ["Model 2.0", "Other"])
            self.assertEqual(subprocess.run(["git", "status", "--porcelain"], cwd=work, capture_output=True).stdout, b"")
            self.assertIsNone(cards.repeat_of(first, entries))          # the same day: a re-run of today's deck
            later = dict(deck(), date_local="2026-09-11", source_url="http://www.example.org/release/?utm_source=x")
            self.assertEqual(cards.repeat_of(later, entries)["date"], "2026-09-09")
            self.assertIsNone(cards.repeat_of(dict(later, source_url="https://example.org/release-notes"), entries))
            self.assertFalse(cards._same_page("https://video.example.org/watch?v=aaa", "https://video.example.org/watch?v=bbb"))
            self.assertFalse(cards._same_page("https://example.org/changelog#v2", "https://example.org/changelog#v3"))
            with mock.patch.object(cards, "carded", _real_carded):   # a later remake is a new line; nothing already there is rewritten
                self.assertEqual(cards.record(dict(first, date_local="2026-10-01"), work), "recorded")
            self.assertEqual(len(_real_carded(work)), 3)

    def test_check_refuses_a_story_already_carded(self):
        d = dict(deck(), date_local="2026-09-12")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cards, "verify", lambda data, text: []), \
                mock.patch.object(cards, "carded", lambda cwd=None: [{"date": "2026-09-09", "topic": "Model 2.0", "source_url": d["source_url"]}]):
            path = os.path.join(tmp, "cards.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(d, f)
            with mock.patch("builtins.print") as out:
                self.assertEqual(cards.main([path, "--check"]), 1)
            self.assertIn("already made into cards on 2026-09-09", out.call_args_list[0][0][0])
            with mock.patch("builtins.print"), mock.patch("cards.render", return_value=(["a.png"], [])):
                self.assertEqual(cards.main([path, "--check", "--again"]), 0)
            with mock.patch("builtins.print") as out, mock.patch.object(cards, "record", return_value="recorded") as rec:
                self.assertEqual(cards.main([path, "--record"]), 0)   # no check, no drawing: three keys are enough
            rec.assert_called_once()
            self.assertEqual(out.call_args_list[0][0][0], "recorded: Model 2.0")

    def test_caption_says_each_thing_once_and_dates_stand_alone(self):
        d = deck()
        d["caption_ko"] += "\n\n\uc774\uc804 \ubaa8\ub378\uc740 \ud55c \ubc88\ub3c4 \ub05d\ub0b4\uc9c0 \ubabb\ud588\uc2b5\ub2c8\ub2e4. \uc774\uc804 \ubaa8\ub378\uc740 \ud55c \ubc88\ub3c4 \ub05d\ub0b4\uc9c0 \ubabb\ud588\uc2b5\ub2c8\ub2e4."
        self.assertTrue(any("same sentence twice" in p for p in cards.validate(d)))
        for bad in ("\uc9c0\ub09c 12\uc6d4 21\uc77c\uc5d0", "\ucd5c\uadfc 2026\ub144 3\uc6d4", "\uc9c0\ub09c\ub2ec \uacf5\uac1c", "\uc9c0\ub09c\ub2ec\uc5d0 \uacf5\uac1c", "\uc9c0\ub09c\ud574\ubd80\ud130", "came out last December", "earlier this month"):
            self.assertIsNotNone(cards.DATED.search(bad), bad)
        for ok in ("12\uc6d4 21\uc77c\uc5d0", "\uc9c0\ub09c\ud55c \uc791\uc5c5", "this may break", "the last model", "on December 21"):
            self.assertIsNone(cards.DATED.search(ok), ok)

