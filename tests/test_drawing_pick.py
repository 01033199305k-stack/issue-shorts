import copy
import datetime as dt
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))
import footage
import illust
import motion
import rules
import urgent

TITLE, URL = next((t, u) for t, u in illust._index() if t == "スマートフォンのイラスト")
NUMBER = illust.pic_id(URL)


class SheetNumber(unittest.TestCase):
    def test_number_is_that_drawing_at_any_size(self):
        self.assertEqual(NUMBER, illust.pic_id(URL.replace("/s72-c/", "/s800/")))
        self.assertEqual([TITLE], [t for _, t, _ in illust.matches(NUMBER)])
        self.assertEqual([], illust.matches("il00000000"))

    def test_picked_drawing_beats_the_words(self):
        """The words alone put the phone-shaped cushion first; the number must win."""
        self.assertNotEqual(NUMBER, illust.pic_id(illust.matches("スマートフォン")[0][2]))
        self.assertEqual(NUMBER, illust.pic_id(illust.matches(NUMBER)[0][2]))

    def test_shop_buildings_are_out(self):
        self.assertIsNone(illust._score("弁当屋の建物イラスト", ["弁当"]))

    def test_sheet_row_takes_turns_and_has_no_twins(self):
        cs = footage.drawings(["スマートフォン", "スマートフォン 女性"])
        self.assertEqual(footage.D_COLS, len(cs))
        self.assertEqual(len(cs), len({c["id"] for c in cs}))
        self.assertEqual({"スマートフォン", "スマートフォン 女性"}, {c["words"] for c in cs})


class DrawingRule(unittest.TestCase):
    def setUp(self):
        self.script = json.loads((REPO / "scripts" / "2026-12-23-0700.json").read_text(encoding="utf-8"))

    def said(self, what):
        return [p for p in rules.lint(self.script) if what in p]

    def drawn(self):
        for s in self.script["segments"]:
            for it in (s.get("visual") or {}).get("items", []):
                if it.get("type") in ("illust", "crowd"):
                    yield it

    def test_blind_drawings_are_flagged_but_not_under_footage(self):
        msg = self.said("drawings nobody looked at")
        self.assertTrue(msg)
        self.assertIn("segments [2, 3, 4, 6, 7]", msg[0])   # 1, 5, 8, 9, 10 show the footage that was picked

    def test_a_word_behind_the_number_is_still_blind(self):
        """The renderer takes the next entry when the first drawing is refused - a word there is an unseen drawing."""
        for it in self.drawn():
            it["q"] = [NUMBER, "弁当"]
        self.assertTrue(self.said("drawings nobody looked at"))

    def test_only_scenes_that_can_show_their_drawing(self):
        art = [{"type": "illust", "q": "弁当"}]
        for v, may in (({"items": art}, True), ({"items": art, "muse": {}}, True), ({"items": art, "photo": {}}, True),
                       ({"items": art, "video": ["x"], "pick": []}, True), ({"items": art, "video": ["x"], "pick": ["pb1"]}, False),
                       ({"items": art, "video": ["x"]}, False),   # flagged as unseen footage already
                       ({"items": [{"type": "warn"}, *art]}, False), ({"items": [{"type": "text", "style": "post"}, *art]}, False)):
            self.assertEqual(may, rules._may_draw(v), v)

    def test_numbers_or_a_reported_outage_pass(self):
        plain = copy.deepcopy(self.script)
        for it in self.drawn():
            it["q"] = [NUMBER]
        self.assertFalse(self.said("drawings nobody looked at") + self.said("no drawing is numbered"))
        self.script = plain
        self.script["brief"] += "\n그림후보: 못 봄 (실행 실패)"
        self.assertFalse(self.said("drawings nobody looked at"))

    def test_made_up_number_is_caught(self):
        next(it for s in self.script["segments"][2:3] for it in s["visual"]["items"] if it["type"] == "illust")["q"] = ["il00000000"]
        self.assertTrue(self.said("no drawing is numbered"))


class JapanOnly(unittest.TestCase):
    def test_a_number_does_not_hide_a_shrine(self):
        shrine = illust.pic_id(next(u for t, u in illust._index() if "神社" in t))
        said = lambda q: [p for p in rules._check_visual(1, {"items": [{"type": "illust", "q": q}]}) if "draws these as Japan" in p]
        self.assertTrue(said([shrine]) and said("神社"))
        self.assertFalse(said([NUMBER]))


class BesidePaper(unittest.TestCase):
    def lay(self, w, h):
        data = [{"type": "price", "x": 430, "y": 400, "w": 720, "h": 420}, {"type": "illust", "x": 790, "y": 600, "w": w, "h": h}]
        parts = ["<card>", f'<div style="width:{w}px;height:{h}px;z-index:1">']
        motion._beside_paper(parts, data, {1: ("x.png", 440)}, 720)
        return parts, data

    def test_person_stands_clear_of_the_card(self):
        for w, h in ((440, 440), (170, 440), (300, 440)):
            parts, (card, d) = self.lay(w, h)
            hidden = max(0, card["x"] + card["w"] / 2 - (d["x"] - d["w"] / 2))
            self.assertLessEqual(hidden, 0.25 * d["w"])
            self.assertLessEqual(d["x"] + d["w"] / 2, motion.W)
            self.assertIn(f"width:{d['w']}px;height:{d['h']}px", parts[1])

    def test_wide_group_leaves_the_paper_alone(self):
        parts, data = self.lay(440, 200)
        self.assertEqual((1, 1, motion.W / 2), (len(parts), len(data), data[0]["x"]))


class Built(unittest.TestCase):
    """Through motion.build: the page draws items[j] on el.children[j]."""

    def build(self, visual, w, h, cap="narr"):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        png = Path(td.name) / "a.png"
        Image.new("RGBA", (w, h), (0, 0, 0, 0)).save(png)
        picker = mock.Mock(fetch=lambda q: png)
        post = {"items": [{"type": "text", "style": "post", "text": "제목"}]}
        html, _ = motion.build([{"cap": "narr"}, {"cap": cap}], [post, visual], [(0, 2), (2, 4)], [], ["가", "나"], "", picker,
                               REPO / "assets" / "fonts" / "BlackHanSans-Regular.ttf")
        scene = json.JSONDecoder().raw_decode(html[html.index("window.DATA=") + 12:])[0]["scenes"][1]
        return scene, html.split('<div class="sc">')[2]

    PRICE = {"type": "price", "label": "값", "new": "50만 원"}

    def test_dropped_group_leaves_card_first_and_centred(self):
        scene, page = self.build({"items": [self.PRICE, {"type": "illust", "q": "x"}]}, 800, 300)
        self.assertEqual(["price"], [d["type"] for d in scene["items"]])
        self.assertTrue(page.startswith('<div class="it price"'))
        self.assertEqual(motion.W / 2, scene["items"][0]["x"])

    def test_person_beside_a_card_stays_in_frame_and_does_not_drift(self):
        scene, page = self.build({"items": [self.PRICE, {"type": "illust", "q": "x"}]}, 500, 500)
        d = scene["items"][1]
        self.assertNotIn("drift", d)
        self.assertLessEqual(540 + 1.07 * (d["x"] + d["w"] / 2 - 540) + 18, motion.W)
        self.assertIn(f"width:{d['w']}px;height:{d['h']}px", page)

    def test_punch_keeps_the_head_in_the_panel(self):
        scene, _ = self.build({"cam": "punch", "bg": "night", "items": [{"type": "illust", "q": "x"}]}, 700, 700)
        d, oy = scene["items"][0], scene["focus"][1]
        self.assertEqual("punch", scene["cam"])
        self.assertGreaterEqual(oy + 1.3 * (d["y"] - d["h"] / 2 - oy), 0)


    def test_stamped_corner_emoji_is_whole_in_a_punch(self):
        scene, _ = self.build({"cam": "punch", "bg": "room", "items": [{"type": "illust", "q": "x"}, {
            "type": "emoji", "text": "🍱", "pos": "top-right", "size": "s", "fx": "stamp"}]}, 700, 700)
        d, (ox, oy) = scene["items"][1], scene["focus"]
        self.assertGreaterEqual(oy + 1.3 * (d["y"] - d["h"] / 2 - oy), 0)
        self.assertLessEqual(ox + 1.3 * (d["x"] + d["w"] / 2 - ox), motion.W)


class Sheets(unittest.TestCase):
    def run_main(self, want, get):
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"FOOTAGE": json.dumps(want), "PIXABAY_API_KEY": ""}), \
                mock.patch.object(sys, "argv", ["footage.py", td]), mock.patch.object(illust, "_get", side_effect=get):
            code = footage.main()
            files = sorted(f.name for f in Path(td).iterdir())
            listed = json.loads((Path(td) / "candidates.json").read_text(encoding="utf-8")) if "candidates.json" in files else None
        return code, files, listed

    def test_drawings_need_no_key(self):
        buf = io.BytesIO()
        Image.new("RGBA", (40, 40), "red").save(buf, "PNG")
        code, files, listed = self.run_main({"3": {"illust": ["スマートフォン"]}, "4": {"illust": ["手紙"]}}, lambda *a, **k: buf.getvalue())
        self.assertEqual((0, ["candidates.json", "drawings_1.jpg"]), (code, files))
        self.assertEqual((footage.D_COLS, 0), (len(listed["3"]), len(listed["4"])))

    def test_unloaded_drawings_cannot_be_picked(self):
        self.assertEqual({"3": []}, self.run_main({"3": {"illust": ["スマートフォン"]}}, OSError)[2])

    def test_footage_without_a_key_fails(self):
        self.assertEqual(1, self.run_main({"1": {"video": ["taxi"]}}, OSError)[0])


class Urgent(unittest.TestCase):
    def test_politics_do_not_wake_the_routine(self):
        for t in ("[속보] 헌재, '각하'", "李 지지율 20%대로 추락", "[속보] 김민석 “청년들과 소통”", "[속보] 우회전 트럭에 치여 숨져"):
            self.assertTrue(urgent.OFF_LIMITS.search(t), t)
        for t in ("[속보] 내년 1월1일부터 혼인신고하면 100만원", "[속보] 로또 1255회 1등 14명", "티모시샬라메 한국 의상 표절 논란",
                  "[속보] 한의원 다이어트약 전량 회수", "한국정부, 내년부터 배달비 상한", "소아과의원 오픈런", "대선배 앞에서 무릎 꿇은 신인", "시신경 살리는 수술", "현장관계자의 증언"):
            self.assertFalse(urgent.OFF_LIMITS.search(t), t)

    def test_detect_drops_them(self):
        inbox = {"news_hot": [{"title": t, "url": "u", "press": "p"} for t in ("[속보] 헌재, '각하'", "[속보] 가나다라 마바사 아자차")]}
        with mock.patch.object(urgent, "SEEN", REPO / "none.json"), mock.patch.object(urgent, "covered_titles", return_value=[]):
            got = urgent.detect(inbox, dt.datetime(2026, 12, 24, 12, tzinfo=urgent.KST), write=False)
        self.assertEqual(["[속보] 가나다라 마바사 아자차"], [c["title"] for c in got])


if __name__ == "__main__":
    unittest.main()
