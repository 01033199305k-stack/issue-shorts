import copy
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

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

    def test_numbers_or_a_reported_outage_pass(self):
        plain = copy.deepcopy(self.script)
        for it in self.drawn():
            it["q"] = [NUMBER, *it["q"]] if isinstance(it["q"], list) else [NUMBER, it["q"]]
        self.assertFalse(self.said("drawings nobody looked at") + self.said("no drawing is numbered"))
        self.script = plain
        self.script["brief"] += "\n그림후보: 못 봄 (실행 실패)"
        self.assertFalse(self.said("drawings nobody looked at"))

    def test_made_up_number_is_caught(self):
        next(it for s in self.script["segments"][2:3] for it in s["visual"]["items"] if it["type"] == "illust")["q"] = ["il00000000"]
        self.assertTrue(self.said("no drawing is numbered"))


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


class Urgent(unittest.TestCase):
    def test_politics_do_not_wake_the_routine(self):
        for t in ("[속보] 헌재, '각하'", "李 지지율 20%대로 추락", "[속보] 김민석 “청년들과 소통”", "[속보] 우회전 트럭에 치여 숨져"):
            self.assertTrue(urgent.OFF_LIMITS.search(t), t)
        for t in ("[속보] 내년 1월1일부터 혼인신고하면 100만원", "[속보] 로또 1255회 1등 14명", "티모시샬라메 한국 의상 표절 논란"):
            self.assertFalse(urgent.OFF_LIMITS.search(t), t)


if __name__ == "__main__":
    unittest.main()
