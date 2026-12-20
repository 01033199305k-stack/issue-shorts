"""낯선 독자 검사(reader.py)와 사진 글 읽기(tools/read_post.py)."""
import io
import json
import runpy
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import read_post
import reader
import rules


def script(*lines):
    return {"segments": [{"text": t, "say": t, "sfx": "whoosh", "visual": {"bg": "white"}} for t in lines]}


def answer(score, lost=()):
    return "\n".join([f"점수: {score}", "줄거리: 아이가 경찰에 짜장면을 시켰는데 사실은 신고였다.",
                      *(f"모른 줄: {i} - {why}" for i, why in lost)]) + "\n"


LINES = ("짜장면 한 그릇 달라는 112 전화", "9살 아이가 방에 숨어서 전화함.", "진짜 하려던 말은 신고였음.")


class Words(unittest.TestCase):
    def test_pictures_and_sounds_do_not_need_a_new_reading(self):
        s = script(*LINES)
        before = reader.words_code(s)
        s["segments"][1].update(sfx="punch", tone="다급하게", visual={"bg": "night"})
        self.assertEqual(before, reader.words_code(s))

    def test_any_change_in_the_words_or_their_order_does(self):
        before = reader.words_code(script(*LINES))
        self.assertNotEqual(before, reader.words_code(script(LINES[0], LINES[1].replace("9살", "8살"), LINES[2])))
        self.assertNotEqual(before, reader.words_code(script(LINES[0], LINES[2], LINES[1])))

    def test_the_stranger_sees_the_words_and_nothing_the_writer_knows(self):
        s = script(*LINES)
        s["segments"].append({"text": "“저희는 술 마시려고 온 건데요”", "cap": "quote"})
        s.update(brief="이해검사: 비밀 취재 메모", facts_used=["비밀 출처"])
        q = reader.question(s)
        self.assertIn("[1] 9살 아이가 방에 숨어서 전화함.", q)
        self.assertIn("[3] (다른 목소리) “저희는 술 마시려고 온 건데요”", q)
        self.assertNotIn("비밀", q)


class Answer(unittest.TestCase):
    def test_the_ways_an_answer_is_usually_written(self):
        for text, score, lost in (
                (answer(6.5, [(2, "누구 말인지 모름"), (4, "계산해야 함")]), 6.5, [(2, "누구 말인지 모름"), (4, "계산해야 함")]),
                ("답입니다\n**점수:** 7점\n**줄거리:** 아이가 전화했다.\n경찰이 왔다.\n- 모른 줄: [3] 앞줄과 안 이어짐", 7, [(3, "앞줄과 안 이어짐")]),
                ("점수: 8/10\n줄거리: 아이가 경찰에 전화했다.\n모른 줄: 없음", 8, []),
                ("점수: 8\n줄거리: 아이가 경찰에 전화했다.\n모른 줄:", 8, []),
                ("점수： 6\n줄거리: 아이가 경찰에 전화했다.\n모른 줄: 9 - 안 이어짐\n6 - 업계 말\n- [5] 누구 말인지 모름", 6,
                 [(9, "안 이어짐"), (6, "업계 말"), (5, "누구 말인지 모름")]),
                ("점수: 6\n줄거리: 아이가 경찰에 전화했다.\n모른 줄:\n  3 - 계산해야 함\n\n  4 - 안 이어짐", 6,
                 [(3, "계산해야 함"), (4, "안 이어짐")])):
            got = reader.parse_answer(text)
            self.assertEqual((score, lost), (got["score"], [(x["line"], x["why"]) for x in got["lost"]]), text)
        self.assertEqual("아이가 전화했다. 경찰이 왔다.", reader.parse_answer(
            "점수: 7\n줄거리: 아이가 전화했다.\n경찰이 왔다.\n모른 줄: 없음")["story"])

    def test_unusable_answers_are_refused(self):
        story = "줄거리: 누가 무엇을 했는지 안다"
        for bad in ("좋아요", f"점수: 높음\n{story}", f"점수: 11\n{story}", f"점수: 6~7\n{story}", story, "점수: 7",
                    "점수: 7\n줄거리: 모름", f"점수: 7\n{story}\n모른 줄: 3", f"점수: 7\n{story}\n모른 줄: 세 번째 줄"):
            with self.assertRaises(ValueError, msg=bad):
                reader.parse_answer(bad)


class Gate(unittest.TestCase):
    def one(self, s, part):
        got = reader.problems(s)
        self.assertEqual(1, len(got), got)
        self.assertIn(part, got[0])

    def test_unread_changed_and_hard_scripts_are_stopped(self):
        s = script(*LINES)
        self.one(s, "no reader answer")
        self.assertIn(reader.problems(s)[0], rules.lint({**s, "title_lines": ["짜장면"], "youtube": {}, "brief": ""}))
        reader.save(s, answer(6.5, [(2, "누구 말인지 모름")]), [])
        self.one(s, "6.5/10, need 7 - lost at [2] 누구 말인지 모름")
        reader.save(s := script(*LINES), answer(7), [])
        self.assertEqual([], reader.problems(s))
        s["segments"][1]["text"] += " 진짜로."
        self.one(s, "changed after the stranger read them")

    def test_a_hand_written_answer_never_stops_a_render(self):
        good = {"score": 8, "words": reader.words_code(script(*LINES)), "scores": [8], "lost": []}
        self.assertEqual([], reader.problems({**script(*LINES), "reader": good}))
        for bad in ("좋음", {"score": 8}, {**good, "score": "높음"}, {**good, "scores": 8}, {**good, "lost": ["3번 줄"]}):
            self.one({**script(*LINES), "reader": bad}, "no reader answer")

    def test_asking_again_about_the_same_words_cannot_raise_the_score(self):
        s, read = script(*LINES), []
        for asked, kept in ((5, 5), (9, 5), (4, 4)):
            reader.save(s, answer(asked), read)
            self.assertEqual((kept, [kept]), (s["reader"]["score"], s["reader"]["scores"]))

    def test_after_six_drafts_only_the_best_one_may_go_out(self):
        for scores in ((6, 5, 6.5, 5, 4, 6), (3, 2, 4, 3, 3, 2)):        # even a slot nobody could follow has a way out
            drafts, read = [], []
            for n, score in enumerate(scores):
                drafts.append(script(*LINES[:2], f"{n}번째로 고쳐 쓴 문장임."))
                self.assertNotEqual([], reader.problems(drafts[-1]))
                reader.save(drafts[-1], answer(score), read)
                if n < 5:
                    self.one(drafts[-1], f"{score:g}/10, need 7")
            for d, score in zip(drafts, scores):
                reader.settle(d, read)
                self.assertEqual(score == max(scores), reader.problems(d) == [], (scores, score))

    def test_six_drafts_never_raise_the_bar(self):
        read = []
        for n, score in enumerate((7, 8, 5, 5, 5, 5)):
            reader.save(d := script(*LINES[:2], f"{n}번째로 고쳐 쓴 문장임."), answer(score), read)
            if n == 0:
                seven = d
        reader.settle(seven, read)
        self.assertEqual([], reader.problems(seven))

    def test_words_that_had_to_change_after_six_drafts_need_one_more_reading_and_no_more(self):
        read = []
        for n in range(6):
            reader.save(script(*LINES[:2], f"{n}번째로 고쳐 쓴 문장임."), answer(6), read)
        shorter = script("짜장면 112 전화", *LINES[1:])                     # the best draft's title did not fit the card
        reader.settle(shorter, read)
        self.one(shorter, "changed after the stranger read them")
        reader.save(shorter, answer(4), read)
        self.assertEqual([], reader.problems(shorter))
        shorter["segments"][1]["text"] += " 진짜로."                         # ... but words nobody has read never pass
        self.one(shorter, "changed after the stranger read them")

    def test_a_title_too_long_for_the_card_is_caught_before_the_stranger(self):
        for title, caught in (("짜" * 24, False), ("짜" * 25, True)):
            words_only = {"segments": [{"text": t, "say": t} for t in (title, *LINES[1:])]}
            self.assertEqual(caught, any("max 24" in x for x in rules.lint(words_only)), title)


class ScriptFile(unittest.TestCase):
    """루틴은 대본 JSON 을 스크립트로 여러 번 다시 만든다 - 그때마다 답과 원고 수가 사라지면 안 된다."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "scripts" / "2026-12-21-0700.json"
        patch = mock.patch.object(reader, "KEPT", Path(tmp.name) / "cache")
        patch.start()
        self.addCleanup(patch.stop)

    def put(self, *lines, **more):
        reader.write(self.path, {**script(*lines), **more})

    def get(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def cli(self, *args, stdin=""):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["reader.py", str(self.path), *args]), \
                mock.patch.object(sys, "stdin", io.StringIO(stdin)), redirect_stdout(out):
            code = reader.main()
        return code, out.getvalue()

    def listen(self, *said):
        """The stranger's two commands: open the questionnaire, save the answer."""
        self.assertIn("[1] " + self.get()["segments"][1]["text"], self.cli()[1])
        return self.cli("--save", stdin=answer(*said))

    def check(self):
        """Run the real rules.py command on the file that gets pushed; what it says about the stranger."""
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with mock.patch.object(sys, "argv", ["rules.py", str(self.path)]), redirect_stdout(out), self.assertRaises(SystemExit):
            runpy.run_path(str(ROOT / "rules.py"), run_name="__main__")
        out.seek(0)
        said = out.read()
        self.assertIn("PROBLEM: ", said)                                               # these tiny scripts lack other things
        return [x for x in said.splitlines() if reader.HOW in x]

    def test_words_first_then_pictures_keeps_the_answer(self):
        reader.write(self.path, {"segments": [{"text": t} for t in LINES]})          # the words-only draft
        self.assertEqual((0, "저장: 7.5/10 (읽힌 원고 1개: 7.5)\n통과\n"), self.listen(7.5))
        self.put(*LINES, brief="그림까지 채운 대본")                                    # rebuilt around the same words
        self.assertEqual([], self.check())
        self.assertEqual((7.5, "그림까지 채운 대본"), (self.get()["reader"]["score"], self.get()["brief"]))

    def test_new_words_need_a_new_reading_and_going_back_does_not(self):
        self.put(*LINES)
        self.listen(6.5, [(1, "앞줄과 안 이어짐")])
        self.put(LINES[0], "9살 아이가 방에 숨어서 경찰에 전화함.", LINES[2])
        self.assertIn("changed after", self.check()[0])
        self.assertIn("저장: 5/10 (읽힌 원고 2개: 6.5, 5)", self.listen(5)[1])
        self.put(*LINES)                                                               # the first draft was better
        self.assertIn("6.5/10, need 7 - lost at [1]", self.check()[0])
        for n in range(4):
            self.put(LINES[0], LINES[1], f"{n}번째로 다시 쓴 문장임.")
            self.listen(4)
        self.put(*LINES)                                                               # six drafts read: the best one may go out
        self.assertEqual([], self.check())
        self.assertEqual([6.5, 5, 4, 4, 4, 4], self.get()["reader"]["scores"])

    def test_an_answer_counts_only_for_the_words_that_were_shown(self):
        self.put(*LINES)
        self.assertEqual(1, self.cli("--save", stdin=answer(9))[0])                    # nobody opened the questionnaire
        self.cli()
        self.put(LINES[0], LINES[1], "읽는 사이에 바뀐 문장임.")
        code, out = self.cli("--save", stdin=answer(9))
        self.assertEqual((1, True), (code, "질문지를 다시 열어" in out))
        self.assertNotIn("reader", self.get())
        self.assertIn("통과", self.listen(8)[1])

    def test_a_bad_answer_changes_nothing(self):
        self.put(*LINES)
        self.cli()
        code, out = self.cli("--save", stdin="모르겠어요")
        self.assertEqual((1, True), (code, "답을 읽지 못했습니다" in out))
        self.assertNotIn("reader", self.get())
        self.assertEqual([], reader.kept(self.path)["read"])

    def test_skipped_slots_are_left_alone(self):
        self.put(*LINES)
        self.listen(6)
        skip = {"skip": True, "segments": []}
        reader.write(self.path, skip)
        self.assertIn("건너뛴", self.cli("--save", stdin=answer(8))[1])
        reader.attach(self.path, s := self.get())
        self.assertEqual((skip, skip), (s, self.get()))


class PicturePost(unittest.TestCase):
    PAGE = """<html><div class="top"><img src="/site/logo.png">메뉴</div>
      <div class="xe_content big"><p>본문 첫 줄</p><div><img data-original="//img.example.com/a.webp" src="/blank.gif"></div>
      <script>var x = "코드";</script><p>끝 줄</p><img src="b.jpg"><img src="b.jpg"></div>
      <div class="comment">남의 댓글<img src="/c.jpg"></div></html>"""

    def test_only_the_post_body_is_read(self):
        words, urls = read_post.read(self.PAGE, "https://www.example.com/board/1")
        self.assertEqual("본문 첫 줄\n끝 줄", words)
        self.assertEqual(["https://img.example.com/a.webp", "https://www.example.com/board/b.jpg"], urls)

    def test_an_unknown_layout_falls_back_to_the_whole_page(self):
        words, urls = read_post.read("<main><p>글</p><img src='/a.png'></main>", "https://www.example.com/1")
        self.assertEqual(("글", ["https://www.example.com/a.png"]), (words, urls))

    def test_a_tall_capture_is_cut_into_overlapping_pieces(self):
        from PIL import Image
        cut = read_post.pieces(Image.new("RGB", (900, 4766)))
        self.assertTrue(all(p.width == 900 and p.height <= 1350 for p in cut))
        self.assertGreater(sum(p.height for p in cut), 4766)
        self.assertEqual(1, len(read_post.pieces(Image.new("RGB", (900, 1200)))))

    def run_on(self, body, opens=lambda n: True, size=(900, 1200)):
        """main() on a post whose body is `body`; picture n opens only if opens(n)."""
        from PIL import Image
        png = io.BytesIO()
        Image.new("RGB", size).save(png, "PNG")

        def fetch(req, timeout):
            if not opens(int(req.full_url.rsplit("/", 1)[1].split(".")[0])):
                raise OSError("403")
            return io.BytesIO(png.getvalue())

        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(out), \
                mock.patch.object(read_post.scrape, "get", return_value=f'<div class="xe_content">{body}</div>'), \
                mock.patch.object(read_post.tempfile, "gettempdir", return_value=tmp), \
                mock.patch.object(read_post.urllib.request, "urlopen", fetch), \
                mock.patch.object(sys, "argv", ["read_post.py", "https://www.example.com/1"]):
            code = read_post.main()
        return code, out.getvalue()

    def test_it_says_when_the_post_did_not_come_through_whole(self):
        pics = lambda n: "".join(f'<img src="/{i}.png">' for i in range(n))
        code, out = self.run_on("글" + pics(2))
        self.assertEqual((0, True, False), (code, "본문 사진 2조각" in out, "주의" in out))
        code, out = self.run_on("글" + pics(2), opens=lambda n: False)          # 디시 실베: every picture refused
        self.assertEqual((1, True, True), (code, "읽을 수 있는 본문 사진 없음" in out, "못 연 사진 2장" in out))
        code, out = self.run_on("글" + pics(3), opens=lambda n: n != 1)
        self.assertEqual((0, True, True), (code, "본문 사진 2조각" in out, "못 연 사진 1장" in out))
        code, out = self.run_on("글" + pics(10))
        self.assertEqual((0, True, True), (code, "본문 사진 8조각" in out, "덜 실은 사진 2장" in out))
        code, out = self.run_on("글" + pics(2), size=(900, 12000))
        self.assertEqual((0, True, True), (code, "본문 사진 14조각" in out, "덜 실은 사진 1장" in out))
        code, out = self.run_on("가" * 7000)
        self.assertEqual((0, True), (code, "뒤에 1000자가 더 있습니다" in out))

    def test_a_refused_or_broken_page_moves_on(self):
        for error in (OSError("403"), read_post.http.client.IncompleteRead(b"")):
            with mock.patch.object(read_post.scrape, "get", side_effect=error), redirect_stdout(io.StringIO()) as out, \
                    mock.patch.object(sys, "argv", ["read_post.py", "https://www.example.com/1"]):
                self.assertEqual(1, read_post.main())
            self.assertIn("다음 후보로", out.getvalue())


if __name__ == "__main__":
    unittest.main()
