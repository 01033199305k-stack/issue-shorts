import base64
import contextlib
import os
import urllib.error
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import datetime as dt

import musescenes
import rules
import muse_upload
import upload


PROMPT = (
    "Medium shot inside a small Korean restaurant on a cold December evening, "
    "a fictional owner in his fifties with short gray hair and a dark green apron "
    "holding a disposable heat pack beside empty tables, worried expression, "
    "warm window light against blue winter dusk, slow push in, no text, no logo"
)


def visual(muse=None, grok=False):
    v = {"bg": "white", "items": [{"type": "emoji", "text": "💦", "pos": "right", "size": "s"}]}
    if muse is not None:
        v["muse"] = muse
    if grok:
        v["grok"] = {"prompt": PROMPT}
    return v


def script_with(muse_indexes=(), grok_indexes=(), n=9):
    segments = []
    for i in range(n):
        muse = {"prompt": PROMPT, "kind": "image",
                "character": "fictional Korean restaurant owner, short gray hair, dark green apron"} \
            if i in muse_indexes else None
        segments.append({"text": f"문장 {i}", "say": f"문장 {i}", "sfx": "none",
                         "visual": visual(muse, grok=i in grok_indexes)})
    return {"segments": segments, "title_lines": ["제목", "둘째 줄"]}


class RulesTest(unittest.TestCase):
    def test_valid_muse_scene(self):
        v = visual({"prompt": PROMPT, "kind": "video",
                    "character": "fictional Korean restaurant owner, short gray hair, dark green apron"})
        self.assertEqual([], rules._check_visual(3, v))

    def test_muse_rejects_bad_kind_character_and_requests(self):
        cases = [
            {"prompt": PROMPT, "kind": "gif"},
            {"prompt": PROMPT, "kind": "image", "character": "owner"},
            {"prompt": PROMPT.replace("no logo", "a famous celebrity logo"), "kind": "image"},
            {"prompt": PROMPT.replace("no text", "readable text on a sign"), "kind": "image"},
            {"prompt": PROMPT, "kind": "image", "surprise": True},
        ]
        for muse in cases:
            with self.subTest(muse=muse):
                self.assertTrue(any("muse" in p for p in rules._check_visual(3, visual(muse))))

    def test_muse_and_generated_scene_limits(self):
        over = lambda **k: [p for p in rules.lint(script_with(**k)) if "- max 6" in p]
        self.assertFalse(over(muse_indexes=(1, 2, 3, 4, 5, 6)))
        self.assertTrue(any("7 muse scenes" in p for p in over(muse_indexes=(1, 2, 3, 4, 5, 6, 7))))
        self.assertTrue(any("7 generated scenes (grok + muse)" in p for p in over(muse_indexes=(1, 2, 3, 4, 5), grok_indexes=(6, 7))))

        problems = rules.lint(script_with(muse_indexes=(0,)))
        self.assertTrue(any("opening post card takes no muse scene" in p for p in problems))

    def test_clip_window_cuts_long_clips_from_the_middle_and_slows_short_ones(self):
        # 2026-12-18: Muse scenes arrive as 5-8 s clips for 1.5-3 s lines
        self.assertEqual((2.85, 1.0), musescenes.clip_window(8.0, 2.3))
        self.assertEqual((0.0, 1.0), musescenes.clip_window(2.3, 2.3))
        self.assertEqual((0.0, 1.5), musescenes.clip_window(1.2, 2.7))      # capped, then held
        start, slow = musescenes.clip_window(2.0, 2.4)
        self.assertEqual(0.0, start)
        self.assertAlmostEqual(1.2, slow)
        self.assertEqual((0.0, 1.0), musescenes.clip_window(None, 2.3))     # unknown length: as before

    def test_no_count_target_but_zero_muse_needs_scene_check(self):
        # 2026-12-16: the goal is a fitting scene, not a quota - one muse scene is fine, none needs 화면점검:
        def has_check_problem(s):
            return any("화면점검" in p for p in rules.lint(s))
        self.assertFalse(has_check_problem(script_with(muse_indexes=(3,))))
        self.assertTrue(has_check_problem(script_with()))
        s = script_with()
        s["brief"] = "화면점검: 모든 장면 스톡이 문장 그대로 (치과 → dental clinic)"
        self.assertFalse(has_check_problem(s))

    def test_a_request_beside_visual_is_reported_and_still_used(self):
        # 12/26 07시·12시, 12/30 18시: six scenes Muse had delivered never reached the screen
        s = script_with(muse_indexes=(1, 2))
        s["segments"][2]["muse"] = s["segments"][2]["visual"].pop("muse")
        self.assertEqual([1, 2], musescenes.wanted(s))
        self.assertEqual({1: "image", 2: "image"}, musescenes.kinds(s))
        beside = [p for p in rules.lint(s) if "stands beside" in p]
        self.assertEqual(1, len(beside))
        self.assertIn("segment 2", beside[0])
        self.assertFalse([p for p in rules.lint(script_with(muse_indexes=(1, 2))) if "stands beside" in p])

    def test_no_child_is_generated(self):
        def child(prompt, character="fictional Korean man in his fifties, short gray hair"):
            s = script_with(muse_indexes=(1,))
            s["segments"][1]["visual"]["muse"].update(prompt=prompt, character=character)
            return [p for p in rules.lint(s) if "a child is only ever a drawing" in p]
        for who in ("a small boy in a yellow jacket", "a group of elementary school children", "a teenage student", "a 12-year-old",
                    "a seven year old at a desk", "a woman holding a baby", "two high school students", "someone in a school uniform",
                    "an elementary student", "a highschool student", "two schoolchildren", "a first grader", "a third-grade student",
                    "a preteen", "a newborn", "twins aged five", "a 12yo", "a 12 yr old", "his granddaughter", "a junior high student"):
            self.assertTrue(child(who), who)
        self.assertTrue(child(PROMPT, "fictional girl with a ponytail"))
        for who in (PROMPT, "a man in his twenties, a university student", "a 65-year-old man", "a mother in her fifties, no children",
                    "an old schoolhouse street", "a 20-year-old car",
                    "a man in his thirties taking an exam in a middle school classroom", "a car with a minor scratch",
                    "a baby blue folder", "an empty child seat in a taxi", "a baby boomer man", "a 5 year old pickup truck",
                    "a 3-year-old dog", "a street with no young children", "a room with no kids or babies", "a man aged 52",
                    "a high school building at dusk", "a middle-aged man reaching for a higher shelf"):
            self.assertFalse(child(who), who)

    def test_a_muse_scene_brings_words_for_its_stand_in(self):
        bare = lambda s: [p for p in rules.lint(s) if "muse without `video` words" in p]
        s = script_with(muse_indexes=(1, 2))
        self.assertIn("[1, 2]", bare(s)[0])
        for i in (1, 2):
            s["segments"][i]["visual"].update(video=["restaurant kitchen"], pick=[])
        self.assertFalse(bare(s))


PHOTOREAL = (
    "Photorealistic waist-up shot in a narrow Seoul alley on a winter afternoon, "
    "a fictional man in his forties with short black hair wearing a red hoodie "
    "and beige wide pants, glancing at his phone with a mild amused expression, "
    "small parked truck and convenience store window behind him, natural light, "
    "slow push in, no text, no logo"
)


class PhotorealRulesTest(unittest.TestCase):
    def test_photoreal_fictional_reenactment_is_allowed(self):
        v = visual({"prompt": PHOTOREAL, "kind": "image",
                    "character": "fictional Korean man in his forties, short black hair, red hoodie"})
        self.assertEqual([], rules._check_visual(3, v))
        v = visual(grok=True)
        v["grok"] = {"prompt": PHOTOREAL}
        self.assertEqual([], rules._check_visual(3, v))

    def test_likeness_and_footage_of_record_still_rejected(self):
        for bad in ("a famous celebrity in a red hoodie",
                    "the likeness of a real person smiling",
                    "cctv footage of a man in an alley",
                    "news footage of a restaurant owner",
                    "readable text on a shop sign"):
            prompt = PHOTOREAL.replace("a fictional man in his forties", bad)
            with self.subTest(bad=bad):
                v = visual({"prompt": prompt, "kind": "image"})
                self.assertTrue(any("muse" in p for p in rules._check_visual(3, v)))


class SyntheticDisclosureTest(unittest.TestCase):
    def test_metadata_sets_contains_synthetic_media(self):
        now = dt.datetime(2026, 12, 14, tzinfo=dt.timezone.utc)
        meta = upload.video_metadata("제목", "설명", ["태그"], now + dt.timedelta(hours=3),
                                     contains_synthetic_media=True, now=now)
        self.assertIs(True, meta["status"]["containsSyntheticMedia"])
        self.assertEqual("private", meta["status"]["privacyStatus"])  # scheduled
        self.assertIn("publishAt", meta["status"])

        meta = upload.video_metadata("제목", "설명", [], None, now=now)
        self.assertIs(False, meta["status"]["containsSyntheticMedia"])
        self.assertEqual("public", meta["status"]["privacyStatus"])


class MuseScenesTest(unittest.TestCase):
    def test_wanted_kinds_and_asset_choice(self):
        script = script_with(muse_indexes=(2, 5))
        script["segments"][5]["visual"]["muse"]["kind"] = "video"
        self.assertEqual([2, 5], musescenes.wanted(script))
        chosen = musescenes.choose_assets(
            ["start.json", "scene_02.mp4", "scene_02.png", "scene_05.jpg", "scene_05.mp4", "scene_09.jpg"],
            [2, 5], musescenes.kinds(script))
        self.assertEqual({2: "scene_02.png", 5: "scene_05.mp4"}, chosen)

    def test_suppress_items_keeps_only_information_props(self):
        items = [
            {"type": "illust", "q": "驚く 男性"},
            {"type": "crowd", "q": "男性"},
            {"type": "emoji", "text": "💥"},
            {"type": "text", "text": "숫자"},
            {"type": "doc", "title": "청구서", "lines": ["12월"]},
            {"type": "sms", "from": "회사", "lines": ["확인"]},
            {"type": "price", "new": "10만 원"},
            {"type": "warn"},
        ]
        self.assertEqual(["doc", "sms", "price", "warn"],
                         [it["type"] for it in musescenes.suppress_items(items)])

    def test_fetch_downloads_only_wanted_assets(self):
        script = script_with(muse_indexes=(2,))
        release = {"assets": [
            {"name": "start.json", "url": "start"},
            {"name": "scene_02.jpg", "url": "scene"},
            {"name": "scene_03.jpg", "url": "other"},
            {"name": "done.json", "url": "done"},
        ]}
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.object(musescenes, "_release", return_value=release), \
                mock.patch.object(musescenes, "_branch_get",
                                  side_effect=urllib.error.HTTPError("u", 404, "nf", None, None)), \
                mock.patch.object(musescenes, "_get", return_value=b"jpeg-bytes") as get:
            got = musescenes.fetch("2026-12-14-1800", script, Path(td))
            self.assertEqual([2], sorted(got))
            self.assertEqual(b"jpeg-bytes", got[2].read_bytes())
            get.assert_called_once_with("scene", binary=True)

    def test_fetch_without_start_falls_back_without_waiting_when_limit_is_zero(self):
        script = script_with(muse_indexes=(2,))
        env = {"MUSE_START_WAIT_MIN": "0", "MUSE_DONE_WAIT_MIN": "0", "MUSE_POLL_SECONDS": "0.05"}
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, env), \
                mock.patch.object(musescenes, "_branch_get",
                                  side_effect=urllib.error.HTTPError("u", 404, "nf", None, None)), \
                mock.patch.object(musescenes, "_release", return_value=None):
            self.assertEqual({}, musescenes.fetch("2026-12-14-1800", script, Path(td)))

    def test_fetch_no_muse_scenes_never_waits(self):
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.object(musescenes, "_release", side_effect=AssertionError("must not poll")):
            self.assertEqual({}, musescenes.fetch("key", script_with(), Path(td)))

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required for frame extraction")
    def test_image_and_video_become_panel_frames(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            image = td / "scene_02.jpg"
            video = td / "scene_03.mp4"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                            "-i", "color=c=red:s=640x640", "-frames:v", "1", str(image)], check=True)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                            "-i", "color=c=blue:s=640x640:r=30", "-t", "0.5", str(video)], check=True)
            for src in (image, video):
                clip = musescenes.scene_frames(src, 1.0, td / src.stem, fps=10)
                self.assertIsNotNone(clip)
                self.assertEqual("muse", clip["source"])
                self.assertEqual("재연", clip["tag"])
                self.assertGreaterEqual(clip["n"], 10)


class TallPictureCropTest(unittest.TestCase):
    """2026-12-19: Muse's 9:16 clips lost the top of every head to the centre crop."""

    def test_wide_pictures_keep_the_centre_crop(self):
        self.assertIsNone(musescenes.crop_top((1920, 1080), []))
        self.assertIsNone(musescenes.crop_top((1080, 960), []))
        self.assertIsNone(musescenes.crop_top(None, []))

    def test_tall_picture_without_faces_sits_above_the_middle(self):
        top = musescenes.crop_top((720, 1280), [])          # scaled to 1080x1920: 960 rows to spare
        self.assertEqual(336, top)                           # 35% of them above the window, not 480
        self.assertEqual(42, musescenes.crop_top((640, 640), []))

    def test_window_rises_for_a_head_near_the_top(self):
        # a face box whose top is 20% down and 8% high: its hair ends near 12% (230 px of 1920)
        top = musescenes.crop_top((720, 1280), [(0.20, 0.08)])
        self.assertLess(top, 230)
        self.assertGreaterEqual(top, 0)
        # a face where a waist-up shot usually has it leaves the window where it is
        self.assertEqual(336, musescenes.crop_top((720, 1280), [(0.35, 0.095)]))

    def test_window_never_leaves_the_picture_and_keeps_a_low_face(self):
        low = musescenes.crop_top((720, 1280), [(0.70, 0.10)])     # chin near 84% = 1613 px
        self.assertGreaterEqual(low + 960, 1613)
        self.assertLessEqual(low, 960)
        self.assertEqual(0, musescenes.crop_top((720, 1280), [(0.02, 0.10)]))

    def test_a_tall_head_wins_over_a_low_chin(self):
        top = musescenes.crop_top((720, 1280), [(0.15, 0.08), (0.75, 0.10)])
        self.assertLessEqual(top, int((0.15 - 0.08) * 1920))

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required for frame extraction")
    def test_tall_clip_frames_show_the_upper_part(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            for name, extra in (("scene_01.mp4", ["-t", "0.5"]), ("scene_02.png", ["-frames:v", "1"])):
                src = td / name
                # the top quarter is red, the rest blue: the old centre crop (25-75%) showed no red at all
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                                "color=c=blue:s=360x640:r=30,drawbox=x=0:y=0:w=360:h=160:color=red:t=fill",
                                *extra, str(src)], check=True)
                with mock.patch.object(musescenes, "_face_boxes", return_value=[]):
                    clip = musescenes.scene_frames(src, 0.5, td / src.stem, fps=10)
                self.assertIsNotNone(clip)
                frame = Image.open(sorted(Path(clip["dir"]).glob("f_*.jpg"))[0]).convert("RGB")
                self.assertEqual(musescenes.PANEL, frame.size)
                r, g, b = frame.getpixel((540, 60))          # window = 17.5%..67.5% of the picture
                self.assertGreater(r, 150)
                self.assertLess(b, 100)
                r, g, b = frame.getpixel((540, 500))
                self.assertGreater(b, 150)
                self.assertLess(r, 100)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required for frame extraction")
    def test_face_search_survives_a_picture_without_faces(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "scene_01.png"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=gray:s=360x640",
                            "-frames:v", "1", str(src)], check=True)
            self.assertEqual([], musescenes._face_boxes(src, [0.0]))


class BranchPathTest(unittest.TestCase):
    def _branch(self, files):
        def get(key, name):
            if name in files:
                return files[name]
            raise urllib.error.HTTPError("u", 404, "nf", None, None)
        return get

    def test_decode_b64_asset(self):
        raw = b"\x00\x01jpeg-bytes"
        encoded = base64.encodebytes(raw)  # includes newlines
        self.assertEqual(raw, musescenes.decode_b64_asset(encoded))
        with self.assertRaises(ValueError):
            musescenes.decode_b64_asset(b"not!!base64")
        with self.assertRaises(ValueError):
            musescenes.decode_b64_asset(base64.b64encode(b"x" * 100), max_bytes=10)
        with self.assertRaises(ValueError):
            musescenes.decode_b64_asset(b"")

    def test_choose_branch_assets(self):
        chosen = musescenes.choose_branch_assets(
            ["start.json", "scene_02.mp4.b64", "scene_02.png.b64", "scene_05.jpg.b64",
             "scene_05.mp4.b64", "scene_09.jpg.b64", "scene_02.jpg", "evil.jpg.b64"],
            [2, 5], {2: "image", 5: "video"})
        self.assertEqual({2: "scene_02.png.b64", 5: "scene_05.mp4.b64"}, chosen)

    def test_fetch_branch_only_single_push(self):
        # start + scene + done arriving in one push must work.
        script = script_with(muse_indexes=(2,))
        files = {"start.json": b"{}", "done.json": b"{}",
                 "scene_02.jpg.b64": base64.b64encode(b"branch-jpeg")}
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.object(musescenes, "_release", return_value=None), \
                mock.patch.object(musescenes, "_branch_get", side_effect=self._branch(files)):
            got = musescenes.fetch("2026-12-14-1800", script, Path(td))
            self.assertEqual([2], sorted(got))
            self.assertEqual("scene_02.jpg", got[2].name)
            self.assertEqual(b"branch-jpeg", got[2].read_bytes())

    def test_fetch_branch_corrupt_and_oversize_fall_back(self):
        script = script_with(muse_indexes=(2,))
        for payload, limit in ((b"not!!base64", None),
                               (base64.b64encode(b"x" * 100), 10)):
            files = {"start.json": b"{}", "done.json": b"{}", "scene_02.jpg.b64": payload}
            patches = [mock.patch.object(musescenes, "_release", return_value=None),
                       mock.patch.object(musescenes, "_branch_get", side_effect=self._branch(files))]
            if limit is not None:
                patches.append(mock.patch.object(musescenes, "MAX_ASSET_BYTES", limit))
            with tempfile.TemporaryDirectory() as td:
                for patch in patches:
                    patch.start()
                try:
                    self.assertEqual({}, musescenes.fetch("2026-12-14-1800", script, Path(td)))
                finally:
                    for patch in patches:
                        patch.stop()

    def test_fetch_branch_wins_over_release(self):
        script = script_with(muse_indexes=(2,))
        release = {"assets": [{"name": "done.json", "url": "done"},
                              {"name": "scene_02.jpg", "url": "scene"}]}
        files = {"done.json": b"{}", "scene_02.png.b64": base64.b64encode(b"branch-png")}
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.object(musescenes, "_release", return_value=release), \
                mock.patch.object(musescenes, "_get", return_value=b"release-jpeg"), \
                mock.patch.object(musescenes, "_branch_get", side_effect=self._branch(files)):
            got = musescenes.fetch("2026-12-14-1800", script, Path(td))
            self.assertEqual(b"branch-png", got[2].read_bytes())

    def test_branch_url_env_override(self):
        env = {"MUSE_ASSETS_REPO": "someone/other", "MUSE_ASSETS_BRANCH": "assets-x"}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(
                "https://raw.githubusercontent.com/someone/other/assets-x/"
                "2026-12-14-1800/scene_02.jpg.b64",
                musescenes._branch_url("2026-12-14-1800", "scene_02.jpg.b64"))


class UploadHelperTest(unittest.TestCase):
    def test_validate_scenes_rejects_duplicates_and_bad_names(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            a, b, bad = td / "scene_02.jpg", td / "scene_02.png", td / "final.jpg"
            for p in (a, b, bad):
                p.write_bytes(b"x")
            with self.assertRaises(ValueError):
                muse_upload.validate_scenes([a, b])
            with self.assertRaises(ValueError):
                muse_upload.validate_scenes([bad])

    def test_done_json_is_uploaded_last(self):
        with tempfile.TemporaryDirectory() as td:
            scene = Path(td) / "scene_02.jpg"
            scene.write_bytes(b"x")
            calls = []
            ok = SimpleNamespace(returncode=0, stdout="", stderr="")
            with mock.patch.object(muse_upload, "ensure_release", return_value="muse-key"), \
                    mock.patch.object(muse_upload, "upload_json",
                                      side_effect=lambda tag, name, payload: calls.append(name)), \
                    mock.patch.object(muse_upload, "gh",
                                      side_effect=lambda *args: calls.append(Path(args[3]).name) or ok):
                muse_upload.upload("key", [scene])
            self.assertEqual(["start.json", "scene_02.jpg", "done.json"], calls)


class RenderPriorityTest(unittest.TestCase):
    def test_muse_beats_grok_and_corrupt_muse_falls_back(self):
        from pipeline import render as render_mod

        script = script_with(muse_indexes=(1, 2), grok_indexes=(1, 2), n=3)
        for seg in script["segments"]:
            seg["visual"]["items"] = [
                {"type": "illust", "q": "驚く 男性"},
                {"type": "emoji", "text": "💥"},
                {"type": "doc", "title": "청구서", "lines": ["12월"]},
            ]
        script["_key"] = "2026-12-14-1800"
        cfg = {"engine": "test", "voice": "test", "instruct": "", "like_cta": {"enabled": False},
               "sfx_dir": "no-sfx", "transition_sfx": "none"}

        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            good = td / "scene_01.jpg"
            if shutil.which("ffmpeg"):
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                                "-i", "color=c=green:s=640x640", "-frames:v", "1", str(good)], check=True)
            else:
                good.write_bytes(b"not an image")
            corrupt = td / "scene_02.jpg"
            corrupt.write_bytes(b"not an image")

            def fake_synth(text, path, **kwargs):
                path = Path(path)
                path.write_bytes(b"wav")
                return SimpleNamespace(audio_path=path, duration=1.0, words=[], match=1.0)

            captured = {}

            def fake_build(segments, visuals, times, cues, title, credit, picker, font, clips, episode=None):
                captured["visuals"] = visuals
                captured["clips"] = clips
                return "<html></html>", [1.0, 2.0]

            def fake_capture(page, out, total, qa):
                Path(out).write_bytes(b"mp4")
                return Path(out)

            grok_clip = {"dir": str(td), "n": 1, "id": "grok-scene_02", "url": "", "by": "", "tag": "재연"}
            with mock.patch.object(render_mod.tts, "synthesize", side_effect=fake_synth), \
                    mock.patch.object(render_mod.tts, "release_models"), \
                    mock.patch.object(render_mod.tts, "run"), \
                    mock.patch.object(render_mod, "_pad"), \
                    mock.patch.object(render_mod, "Picker", return_value=SimpleNamespace(used=set())), \
                    mock.patch.object(render_mod.musescenes, "fetch", return_value={1: good, 2: corrupt}), \
                    mock.patch.object(render_mod.grokclips, "fetch", return_value={1: td / "g1.mp4", 2: td / "g2.mp4"}), \
                    mock.patch.object(render_mod.grokclips, "clip_frames", return_value=grok_clip), \
                    mock.patch.object(render_mod.motion, "caption_cues", return_value=[]), \
                    mock.patch.object(render_mod.motion, "build", side_effect=fake_build), \
                    mock.patch.object(render_mod.motion, "capture", side_effect=fake_capture), \
                    mock.patch.object(render_mod.motion, "qa_summary", return_value=[]), \
                    mock.patch.object(render_mod.motion, "bad_breaks", return_value=[]), \
                    mock.patch.object(render_mod.motion, "qa_sheet"), \
                    mock.patch.object(render_mod.assemble, "concat_audio", return_value=td / "narration.wav"), \
                    mock.patch.object(render_mod.assemble, "mux_final"), \
                    mock.patch("pipeline.sound_qa.check", return_value={}):
                result = render_mod.render(script, cfg, ROOT, td / "work", td / "out.mp4")

            if shutil.which("ffmpeg"):
                self.assertEqual([1], result["muse_scenes"])
                self.assertEqual("muse", captured["clips"][1]["source"])
                self.assertEqual(["doc"], [it["type"] for it in captured["visuals"][1]["items"]])
            # Segment 2's Muse asset is corrupt, so Grok fallback and all items remain.
            self.assertEqual([2], result["grok_scenes"])
            self.assertIs(True, result["contains_synthetic_media"])
            self.assertEqual("grok-scene_02", captured["clips"][2]["id"])
            self.assertEqual(["illust", "emoji", "doc"],
                             [it["type"] for it in captured["visuals"][2]["items"]])

    def test_words_alone_try_a_clip_before_a_photo(self):
        # 2026-12-30 사용자: "사진 말고 영상 넣으면 더 좋을 거 같아"; without a pick (outage) both are searched by words
        from pipeline import render as render_mod
        script = script_with(n=3)
        for i in (1, 2):
            script["segments"][i]["visual"].update(video=[f"clip {i}"], pic=[f"photo {i}"])
        script["_key"] = "2026-12-30-1200"
        cfg = {"engine": "test", "voice": "test", "instruct": "", "like_cta": {"enabled": False},
               "sfx_dir": "no-sfx", "transition_sfx": "none"}
        captured = {}
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)

            def synth(text, path, **kwargs):
                Path(path).write_bytes(b"wav")
                return SimpleNamespace(audio_path=Path(path), duration=1.0, words=[], match=1.0)

            def build(segments, visuals, times, cues, title, credit, picker, font, clips, episode=None):
                captured["clips"] = list(clips)
                return "<html></html>", [1.0, 2.0]

            def capture(page, out, total, qa):
                Path(out).write_bytes(b"mp4")
                return Path(out)

            quiet = {render_mod.tts: ("release_models", "run"), render_mod: ("_pad",), render_mod.assemble: ("mux_final",)}
            with contextlib.ExitStack() as st:
                for mod, names in quiet.items():
                    for name in names:
                        st.enter_context(mock.patch.object(mod, name))
                for mod, name, how in (
                        (render_mod.tts, "synthesize", {"side_effect": synth}),
                        (render_mod, "Picker", {"return_value": SimpleNamespace(used=set())}),
                        (render_mod.musescenes, "fetch", {"return_value": {}}),
                        (render_mod.grokclips, "fetch", {"return_value": {}}),
                        (render_mod.stock, "clip_frames", {"side_effect": lambda q, *a: {"id": q, "n": 1, "url": ""} if q == "clip 1" else None}),
                        (render_mod.stillphoto, "frames", {"side_effect": lambda q, *a: {"id": q[0], "n": 1, "url": ""}}),
                        (render_mod.motion, "caption_cues", {"return_value": []}),
                        (render_mod.motion, "build", {"side_effect": build}),
                        (render_mod.motion, "capture", {"side_effect": capture}),
                        (render_mod.motion, "qa_summary", {"return_value": []}),
                        (render_mod.motion, "bad_breaks", {"return_value": []}),
                        (render_mod.motion, "qa_sheet", {}),
                        (render_mod.assemble, "concat_audio", {"return_value": td / "narration.wav"})):
                    st.enter_context(mock.patch.object(mod, name, **how))
                st.enter_context(mock.patch("pipeline.sound_qa.check", return_value={}))
                render_mod.render(script, cfg, ROOT, td / "work", td / "out.mp4")
        self.assertEqual(["clip 1", "photo 2"], [c["id"] for c in captured["clips"][1:]])


if __name__ == "__main__":
    unittest.main()
