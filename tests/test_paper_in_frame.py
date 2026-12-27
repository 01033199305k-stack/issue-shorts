"""A paper laid on footage stays inside the picture panel (2026-12-24 12시: 28 px over the top kept the video private)."""
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import motion

LINES = ["오토바이 타고", "지나가는데", "차단기 열려", "그대로 통과"]


class OnFootage(unittest.TestCase):
    def scene(self, n, clip=True, pos="center", before=1, mark=0):
        """The paper scene as the page gets it; `before` scenes in front of it decide which way the camera moves."""
        with tempfile.TemporaryDirectory() as td:
            paper = {"items": [{"type": "doc", "title": "보도 내용", "lines": LINES[:n], "pos": pos}]}
            if mark is not None:
                paper["items"][0]["mark"] = mark
            post = {"items": [{"type": "text", "style": "post", "text": "제목"}]}
            visuals = [post] + [{"items": [{"type": "emoji", "text": "👀"}]}] * (before - 1) + [paper]
            k = len(visuals)
            clips = [None] * (k - 1) + [{"dir": td, "n": 1} if clip else None]
            with mock.patch.object(motion, "_item_floor", return_value=689):   # a two-line caption
                html, _ = motion.build([{"cap": "narr"}] * k, visuals, [(2 * i, 2 * i + 2) for i in range(k)], [], ["가", "나"], "",
                                       mock.Mock(fetch=lambda q: None), REPO / "assets" / "fonts" / "BlackHanSans-Regular.ttf", clips)
        return json.JSONDecoder().raw_decode(html[html.index("window.DATA=") + 12:])[0]["scenes"][-1]

    def test_whole_at_the_far_end_of_the_camera(self):
        lean = math.sin(math.radians(3))
        for n in (1, 2, 3, 4):
            for pos in ("left", "center", "right"):
                for before in (1, 2, 3):
                    s = self.scene(n, pos=pos, before=before)
                    d, z, pan = s["items"][0], 1.07 if s["kb"] else 1.03, 18 if s["kb"] else 0
                    hw, hh = d["w"] / 2 + lean * d["h"] / 2, d["h"] / 2 + lean * d["w"] / 2
                    at = (n, pos, s["kb"])
                    self.assertEqual("", s["cam"], at)
                    self.assertGreaterEqual(430 + z * (d["y"] - hh - 430), -13 if n == 4 else 0, at)   # 14 px is what the check allows
                    self.assertGreaterEqual(540 + z * (d["x"] - hw - 540) - pan, 0, at)
                    self.assertLessEqual(540 + z * (d["x"] + hw - 540) + pan, motion.W, at)
                    self.assertLessEqual(430 + z * (d["y"] + d["h"] / 2 - 100 - 430), 689 + motion.ZOOM_ROOM + 3, at)

    def test_the_camera_still_moves_when_there_is_room(self):
        self.assertTrue(self.scene(3)["kb"])
        self.assertEqual(0, self.scene(4)["kb"])

    def test_a_paper_without_a_circled_line_too(self):
        for clip in (True, False):
            d = self.scene(3, clip=clip, mark=None)["items"][0]
            self.assertEqual(self.scene(3)["items"][0]["y"], d["y"], clip)

    def test_a_stamped_paper_keeps_its_own_lean(self):
        """The room is counted for 3 deg; landing at the emoji's 9 deg cut 31-47 px (2026-11-02 '경찰 수사')."""
        self.assertIn("rot = d.rot || -9", (REPO / "motion.py").read_text(encoding="utf-8"))

    def test_a_circled_paper_without_footage_keeps_its_zoom(self):
        self.assertEqual("detail", self.scene(2, clip=False)["cam"])


if __name__ == "__main__":
    unittest.main()
