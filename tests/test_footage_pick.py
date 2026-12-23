import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))
import footage
import motion
import rules
import stillphoto
import stock


class NothingOnFootage(unittest.TestCase):
    ITEMS = [{"type": "illust", "q": "トースト", "pos": "center"}, {"type": "emoji", "text": "📈", "pos": "top-right"}]

    def test_drawing_and_emoji_stay_off_real_footage(self):
        self.assertEqual([], motion._hero(copy.deepcopy(self.ITEMS), True))

    def test_story_prop_stays(self):
        kept = motion._hero([{"type": "price", "label": "매출", "new": "180만 원"}, {"type": "warn"}] + copy.deepcopy(self.ITEMS), True)
        self.assertEqual(["price"], [it["type"] for it in kept])

    def test_scene_without_footage_keeps_its_picture(self):
        self.assertIn("illust", [it["type"] for it in motion._hero(copy.deepcopy(self.ITEMS), False)])


class PickRule(unittest.TestCase):
    def setUp(self):
        self.script = json.loads((REPO / "scripts" / "2026-12-22-1800.json").read_text(encoding="utf-8"))

    def looked_at(self):
        return [p for p in rules.lint(self.script) if "footage nobody looked at" in p]

    def test_unseen_footage_is_flagged_until_picked(self):
        self.assertTrue(self.looked_at())
        for s in self.script["segments"]:
            if (s.get("visual") or {}).get("video") or (s.get("visual") or {}).get("pic"):
                s["visual"]["pick"] = []
        self.assertFalse(self.looked_at())

    def test_reported_outage_is_accepted(self):
        self.script["brief"] = str(self.script.get("brief", "")) + "\n화면후보: 못 봄 (실행 실패)"
        self.assertFalse(self.looked_at())

    def test_shape(self):
        ok = lambda pick: not [p for p in rules._check_visual(1, {"items": [], "video": ["taxi"], "pick": pick}) if "pick" in p]
        self.assertTrue(ok(["pb1", "pbi2"]) and ok([]))
        self.assertFalse(ok(["34578"]) or ok("pb1") or ok(["pb1"] * 4))


class PickedFrames(unittest.TestCase):
    def test_exact_clip_is_used_without_a_word_test(self):
        hit = {"id": "pb7", "duration": 9, "tags": "nothing alike", "url": "u"}
        with mock.patch.dict(os.environ, {"PIXABAY_API_KEY": "k"}), \
                mock.patch.object(stock, "_search_pixabay", return_value=[hit]) as search, \
                mock.patch.object(stock, "_first_usable", return_value={"n": 1}) as first:
            self.assertEqual({"n": 1}, stock.picked_frames("pb7", 2, Path("x")))
        self.assertEqual("7", search.call_args.args[2])
        self.assertIsNone(first.call_args.args[1])

    def test_missing_photo_falls_through(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"PIXABAY_API_KEY": "k"}), \
                mock.patch.object(stillphoto, "CACHE", Path(td)), mock.patch.object(stillphoto, "_pixabay", return_value=[]):
            self.assertIsNone(stillphoto.picked_frames("pbi7", 2, Path(td)))


class Candidates(unittest.TestCase):
    def test_words_take_turns_and_ids_are_unique(self):
        def search(q, key, n=8):
            return [{"id": f"pb{q[0]}{k}", "duration": 9, "tags": q, "thumb": "t"} for k in range(8)] + \
                   [{"id": "pbx", "duration": 9, "tags": q, "thumb": "t"}]
        with mock.patch.object(stock, "_search_pixabay", side_effect=search):
            got = footage.candidates({"video": ["apartment", "taxi"]}, "k")
        self.assertEqual(footage.PER_SCENE, len({c["id"] for c in got}))
        self.assertEqual({"apartment", "taxi"}, {c["words"] for c in got[:2]})


if __name__ == "__main__":
    unittest.main()
