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

    def kinds(self, want, clips, photos):
        with mock.patch.object(stock, "_search_pixabay", return_value=[
                {"id": f"pb{k}", "duration": 9, "tags": "taxi", "thumb": "t"} for k in range(clips)]), \
                mock.patch.object(stillphoto, "_pixabay", return_value=[
                    {"id": f"pbi{k}", "w": 1500, "h": 1000, "tags": "taxi", "desc": "taxi", "link": "u", "thumb": "t"} for k in range(photos)]):
            return [c["kind"] for c in footage.candidates(want, "k")]

    def test_clips_come_before_photos(self):
        both = {"video": ["taxi"], "pic": ["taxi"]}
        self.assertEqual(["video"] * 6 + ["pic"] * 2, self.kinds(both, 9, 9))
        self.assertEqual(["video"] * 7 + ["pic"], self.kinds(both, 9, 1))
        self.assertEqual(["video"] * 2 + ["pic"] * 6, self.kinds(both, 2, 9))
        self.assertEqual(["pic"] * 8, self.kinds(both, 0, 9))
        self.assertEqual(["video"] * 8, self.kinds({"video": ["taxi"]}, 9, 9))


class MovingPictureFirst(unittest.TestCase):
    """2026-12-30 사용자: "정 쓸 데가 없으면 픽사에서 가져와서 진행", "사진 말고 영상 넣으면 더 좋을 거 같아"."""
    ILLUST = [{"type": "illust", "q": ["il00000001"], "pos": "center"}]

    def script(self, *visuals, brief=""):
        first = {"items": [{"type": "text", "style": "post", "text": "제목"}]}
        return {"brief": brief, "title_lines": ["제목", "둘"], "segments": [
            {"text": "문장", "say": "문장", "sfx": "none", "visual": v} for v in (first, *visuals)]}

    def test_what_counts_as_a_drawing_alone(self):
        alone = lambda **v: rules.drawing_only({"visual": {"items": self.ILLUST, **v}})
        self.assertTrue(alone())
        self.assertTrue(alone(video=["taxi"], pick=[]))
        self.assertTrue(rules.drawing_only({"visual": {"items": [{"type": "emoji", "text": "💥"}]}}))
        self.assertFalse(alone(video=["taxi"], pick=["pb1"]))
        self.assertFalse(alone(video=["taxi"]))                      # the outage case: chosen by words
        self.assertFalse(alone(muse={"prompt": "x"}))
        self.assertFalse(alone(photo={"who": "강원소방본부"}))
        self.assertFalse(rules.drawing_only({"visual": {"items": self.ILLUST + [{"type": "doc", "title": "안내문"}]}}))

    def test_two_drawings_a_video_more_need_a_reason(self):
        flagged = lambda n, brief="": [p for p in rules.lint(self.script(*[{"items": self.ILLUST}] * n, brief=brief)) if "a drawing alone" in p]
        self.assertFalse(flagged(2))
        self.assertIn("[1, 2, 3]", flagged(3)[0])
        self.assertTrue(flagged(3, "그림유지: 없음"))
        why = " 3번은 초등학생이 우는 장면이라 실사로 만들지 않고 맞는 영상도 없었음"
        for head in ("- **그림유지:**", "3) 그림유지:", "그림유지(3번):", "그림유지：", "화면점검: 1번 muse / 그림유지:", "그림 유지:"):
            self.assertFalse(flagged(3, head + why), head)
        for said in ("그림유지 줄은 필요 없음: 모든 장면에 문장과 맞는 영상이 있어서 그림만 나가는 장면이 없다고 봄",
                     "그림유지 해당 없음. 아이: 예 (할머니에게 쪽지를 받고 웃은 초등학생 이야기라 그림을 씀)",
                     "그림유지: 없음 / 화면점검: 1번 muse, 나머지는 모두 문장 그대로 보이는 화면이라 두었음"):
            self.assertTrue(flagged(3, said), said)

    def test_a_photo_scene_looks_for_a_clip_too(self):
        still = lambda v: [p for p in rules.lint(self.script(v)) if "pic without `video` words" in p]
        self.assertTrue(still({"items": self.ILLUST, "pic": ["electric fan"], "pick": ["pbi1"]}))
        self.assertFalse(still({"items": self.ILLUST, "pic": ["electric fan"], "video": ["electric fan"], "pick": ["pbi1"]}))

    def test_a_video_without_photos_is_fine(self):
        clip = {"items": self.ILLUST, "video": ["taxi"], "pick": ["pb1"]}
        self.assertFalse([p for p in rules.lint(self.script(*[clip] * 5)) if "photo" in p and "place photo" not in p])
        self.assertTrue([p for p in rules.lint(self.script(*[clip] * 4)) if "stock video words" in p])


if __name__ == "__main__":
    unittest.main()
