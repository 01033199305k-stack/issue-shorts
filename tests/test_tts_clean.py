"""The take cleaner (pipeline/tts.py, 2026-12-19): what a take may carry besides the sentence.

Every case below is a take that came out of Qwen3-TTS on the 12/11-12/17 scripts (times rounded);
tools/TTS_NOISE.md has the counts. whisper itself is not run here: _plan works on its output.
"""
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pipeline import tts

SR = 24000
VOICE, AIR = 0.9, 0.05          # share of energy under 1 kHz


def isl(*spans):
    """(start, end[, low share[, level]]) -> _islands rows."""
    return [(s[0], s[1], s[3] if len(s) > 3 else 0.0, s[2] if len(s) > 2 else VOICE) for s in spans]


def words(*script, tail=None, gap="."):
    """Script words then the punctuation and tail whisper aligns: (word, start, end, probability)."""
    out = list(script)
    end = script[-1][2]
    if tail:
        out += [(gap, end, tail[1], 0.05), ("...", tail[1], tail[1], 0.0), tail, (".", tail[2], tail[2], 0.5)]
    return out


def tone(seconds, hz=220.0, amp=0.3):
    t = np.arange(int(seconds * SR)) / SR
    return (amp * np.sin(2 * np.pi * hz * t)).astype(np.float32)


def hiss(seconds, amp=0.05, seed=0):
    x = np.random.default_rng(seed).standard_normal(int(seconds * SR)).astype(np.float32)
    x = np.diff(x, prepend=0.0)          # tilt it to the top: air has almost nothing under 1 kHz
    return (amp * x / np.abs(x).max()).astype(np.float32)


def quiet(seconds):
    return np.zeros(int(seconds * SR), dtype=np.float32)


class IslandsTest(unittest.TestCase):
    def test_voice_and_air_are_told_apart_by_their_low_share(self):
        a = np.concatenate([quiet(0.1), tone(0.5), quiet(0.3), hiss(0.4), quiet(0.3), tone(0.2), quiet(0.1)])
        got = tts._islands(a, SR)
        self.assertEqual(3, len(got))
        self.assertAlmostEqual(0.1, got[0][0], delta=0.03)
        self.assertAlmostEqual(0.6, got[0][1], delta=0.03)
        self.assertGreater(got[0][3], 0.9)
        self.assertLess(got[1][3], tts.BREATH_SHARE)
        self.assertGreater(got[2][3], 0.9)

    def test_a_short_silence_does_not_split_a_stretch(self):
        a = np.concatenate([tone(0.3), quiet(0.03), tone(0.3), quiet(0.2), tone(0.3)])
        self.assertEqual(2, len(tts._islands(a, SR)))

    def test_nothing_in_a_silent_take(self):
        self.assertEqual([], tts._islands(quiet(1.0), SR))

    def test_phrases_join_across_a_closure_only(self):
        ph = tts._phrases(isl((0.1, 0.5), (0.62, 0.9), (1.3, 1.5)))
        self.assertEqual([(0.1, 0.9, 0, 1), (1.3, 1.5, 2, 2)], ph)


class PlanTest(unittest.TestCase):
    def plan(self, w, i, dur=None, **kw):
        return tts._plan(w, i, 1, dur or i[-1][1] + 0.02, **kw)

    def test_stub_of_the_tail_at_the_very_end_is_dropped(self):
        # 12/11 07시 #5: "…거임." ends 4.39, a 0.17 s "네" runs into the end of the file.
        # The old rule wanted the tail to end 0.12 s before the end and kept it.
        i = isl((3.06, 3.61), (3.66, 3.75), (3.8, 4.39), (5.35, 5.52))
        p = self.plan(words(("베꼈다는", 3.2, 3.94, 0.9), ("거임", 3.94, 4.38, 0.85), tail=("네", 5.28, 5.5, 0.97)), i, 5.52)
        self.assertAlmostEqual(4.39, p["sound"], places=2)
        self.assertAlmostEqual(0.17, p["after"], places=2)
        self.assertEqual([], p["flags"])

    def test_breath_between_sentence_and_tail_goes_too(self):
        # 12/16 18시 #8: sentence to 6.56, a 0.5 s breath, then "네". The old cut fell after the breath.
        i = isl((5.66, 6.56), (6.85, 7.36, AIR, -15.6), (7.95, 8.19))
        p = self.plan(words(("한다고", 5.9, 6.34, 0.76), tail=("네", 6.68, 7.4, 0.01)), i, 8.24)
        self.assertAlmostEqual(6.56, p["sound"], places=2)
        self.assertAlmostEqual(0.75, p["after"], places=2)

    def test_without_a_tail_the_last_word_stays_whole(self):
        # 12/11 18시 #12: no "네" was said; the old rule cut at the closure before "비쌈" and lost the word.
        i = isl((2.59, 3.27), (3.37, 3.63), (3.73, 4.48))
        p = self.plan(words(("더", 3.3, 3.54, 0.9), ("비쌈", 3.54, 4.36, 0.76), tail=("네", 4.54, 4.54, 0.002)), i, 4.5)
        self.assertAlmostEqual(4.48, p["sound"], places=2)
        self.assertEqual(0.0, p["after"])
        self.assertIn("abrupt", p["flags"])

    def test_last_syllable_after_a_closure_belongs_to_the_word(self):
        # "…준다고": 고 sits in its own 0.12 s stretch 0.07 s after the rest.
        i = isl((4.13, 5.39), (5.46, 5.58))
        p = self.plan(words(("준다고", 4.94, 5.4, 0.98), tail=("네", 5.58, 5.58, 0.004)), i, 5.6)
        self.assertAlmostEqual(5.58, p["sound"], places=2)

    def test_whispered_last_syllable_is_not_taken_for_a_breath(self):
        # 12/15 07시 title "…반포 아파트": 트 is air, but whisper counts it into the word.
        i = isl((2.09, 3.3), (3.41, 3.55), (3.64, 3.85, AIR), (4.92, 5.28))
        p = self.plan(words(("반포", 2.76, 3.18, 0.87), ("아파트", 3.18, 3.78, 0.99), tail=("네", 4.1, 5.12, 0.65)), i, 5.3)
        self.assertAlmostEqual(3.85, p["sound"], places=2)

    def test_air_that_starts_after_the_word_is_dropped_even_without_a_pause(self):
        # 12/11 18시 #5: a laugh of breath 0.18 s after "…나갔다고", tone "피식 헛웃음".
        i = isl((1.27, 2.15), (2.23, 3.07), (3.25, 3.71, AIR), (4.34, 4.77))
        p = self.plan(words(("나갔다고", 1.78, 2.52, 0.95), tail=("네", 3.52, 4.46, 0.04)), i, 4.8)
        self.assertAlmostEqual(3.07, p["sound"], places=2)

    def test_sound_long_after_the_word_is_not_the_word(self):
        # 12/17 07시 #11: a breath and a stub of "네", each under 0.2 s from the sound before it.
        i = isl((0.08, 3.63), (3.82, 3.93, AIR), (4.11, 4.32))
        p = self.plan(words(("먼저였음", 1.72, 2.96, 0.74), tail=("네", 4.02, 4.24, 0.04)), i, 4.34)
        self.assertAlmostEqual(3.63, p["sound"], places=2)

    def test_both_stretches_are_candidates_when_a_pause_precedes_the_last_word(self):
        # 12/11 07시 #7 "근데 여기서 … 반전.": whisper starts 반전 inside the stretch before the pause.
        i = isl((0.08, 0.43), (0.92, 1.64), (2.24, 2.84), (4.95, 5.22))
        w = words(("여기서", 0.9, 1.32, 0.9), ("반전", 1.32, 2.68, 0.9), tail=("네", 4.32, 5.12, 0.06))
        p = self.plan(w, i, 5.26)
        self.assertEqual([1, 2], p["ends"])            # _clean_take cuts at each and asks whisper again
        self.assertAlmostEqual(2.84, self.plan(w, i, 5.26, end_at=2)["sound"], places=2)
        self.assertAlmostEqual(1.64, self.plan(w, i, 5.26, end_at=1)["sound"], places=2)

    def test_a_held_note_is_faded_and_flagged(self):
        # 12/11 07시 title "…내용증명": the last sound hummed on for 1.8 s with "네" glued to it.
        i = isl((0.37, 2.78), (2.86, 5.75))
        p = self.plan(words(("내용증명", 3.04, 3.94, 0.32), tail=("네", 3.94, 5.64, 0.04)), i, 5.76)
        self.assertIn("held", p["flags"])
        self.assertAlmostEqual(3.94 + tts.HELD, p["end"], places=2)

    def test_a_tail_without_a_pause_is_cut_at_a_dip_inside_the_held_limit(self):
        i = isl((0.37, 2.78), (2.86, 5.75))
        p = self.plan(words(("내용증명", 3.04, 3.94, 0.32), tail=("네", 4.38, 5.64, 0.57)), i, 5.76)
        self.assertIn("glued", p["flags"])
        lo, hi = p["glued"]
        self.assertLess(lo, 3.94)
        self.assertAlmostEqual(3.94 + tts.HELD, hi, places=2)

    def test_long_air_in_front_is_cut_off_and_flagged(self):
        # 12/11 18시 #4 take 2: 2.5 s of hiss, 1.5 s of nothing, then the sentence.
        i = isl((0.08, 2.58, AIR, -13.9), (4.13, 4.9), (5.6, 5.8))
        p = self.plan(words(("저희는", 0.0, 4.4, 0.9), ("온", 4.4, 4.6, 0.9), ("건데요", 4.6, 4.9, 0.9),
                            tail=("네", 5.5, 5.8, 0.9)), i, 5.82)
        self.assertAlmostEqual(4.11, p["start"], places=2)      # at the sentence, not in the silence after the hiss
        self.assertIn("noise", p["flags"])
        self.assertAlmostEqual(2.5, p["air"], places=2)
        self.assertAlmostEqual(4.9, p["sound"], places=2)

    def test_a_sigh_inside_the_sentence_is_silenced(self):
        # 12/12 18시 #10, tone "한숨 섞어 담담하게": 0.6 s of air between two phrases.
        i = isl((0.08, 0.62), (1.02, 1.62, AIR, -16.0), (2.17, 4.55), (4.64, 5.09), (6.13, 6.27))
        p = self.plan(words(("사람을", 0.0, 2.6, 0.9), ("장사하니까", 3.92, 4.7, 0.93), tail=("네", 4.7, 6.24, 0.2)), i, 6.3)
        self.assertEqual([(1.02, 1.62)], p["mute"])
        self.assertAlmostEqual(5.09, p["sound"], places=2)

    def test_air_right_against_a_word_keeps_its_last_60_ms(self):
        # 12/11 18시 #3: 0.33 s of hiss 0.05 s before "직원이" - it may be the ㅈ, drawn out.
        i = isl((0.08, 0.41, AIR, -1.2), (0.46, 2.9), (3.6, 3.8))
        p = self.plan(words(("직원이", 0.0, 0.9, 0.9), ("거절함", 2.3, 2.9, 0.9), tail=("네", 3.5, 3.8, 0.9)), i, 3.82)
        self.assertAlmostEqual(0.35, p["start"], places=2)
        self.assertIn("noise", p["flags"])

    def test_a_short_airy_syllable_stays(self):
        # "흑백요리사": 흑 is 0.15 s of air between two closures.
        i = isl((2.0, 3.44), (3.5, 3.65, AIR, -27.6), (3.78, 4.6), (5.4, 5.6))
        p = self.plan(words(("흑백요리사", 3.4, 4.6, 0.9), tail=("네", 5.3, 5.6, 0.9)), i, 5.62)
        self.assertEqual([], p["mute"])
        self.assertEqual(0.0, p["air"])

    def test_medium_air_goes_only_between_clear_pauses(self):
        between = isl((0.1, 1.0), (1.3, 1.5, AIR), (1.8, 2.6), (3.4, 3.6))
        close = isl((0.1, 1.0), (1.3, 1.5, AIR), (1.58, 2.6), (3.4, 3.6))
        w = words(("가나다", 0.0, 1.0, 0.9), ("라마바", 1.7, 2.6, 0.9), tail=("네", 3.3, 3.6, 0.9))
        self.assertEqual([(1.3, 1.5)], self.plan(w, between, 3.62)["mute"])
        self.assertEqual([], self.plan(w, close, 3.62)["mute"])

    def test_a_breath_in_the_pause_cannot_be_the_last_word(self):
        # "…옴 … (흠) 네": whisper lets 옴 run on over the breath that follows it
        i = isl((0.1, 2.0), (2.5, 2.7, AIR), (3.4, 3.6))
        p = self.plan(words(("주문이", 0.0, 1.8, 0.9), ("옴", 1.8, 2.75, 0.9), tail=("네", 3.3, 3.6, 0.9)), i, 3.62)
        self.assertEqual([0], p["ends"])
        self.assertAlmostEqual(2.0, p["sound"], places=2)

    def test_without_alignment_the_pause_rule_still_cuts_a_short_tail(self):
        i = isl((0.1, 2.0), (2.6, 2.9, AIR), (3.4, 3.6))
        p = tts._plan([], i, 1, 3.62)
        self.assertIn("no-align", p["flags"])
        self.assertAlmostEqual(2.0, p["sound"], places=2)
        # a long last stretch is the sentence, not a tail
        p = tts._plan([], isl((0.1, 2.0), (2.6, 3.6)), 1, 3.62)
        self.assertAlmostEqual(3.6, p["sound"], places=2)

    def test_silent_take(self):
        self.assertEqual(["silent"], tts._plan([], [], 1, 1.0)["flags"])

    def test_the_cut_leaves_room_for_the_last_sound_to_ring(self):
        # nothing follows for a while: the fade-out gets ROOM after the sound
        i = isl((0.1, 2.0), (3.4, 3.6))
        p = self.plan(words(("가나다", 0.0, 2.0, 0.9), tail=("네", 3.3, 3.6, 0.9)), i, 3.62)
        self.assertAlmostEqual(2.0, p["sound"], places=2)
        self.assertAlmostEqual(2.0 + tts.ROOM, p["end"], places=2)
        # a breath 0.05 s later: the cut stays in front of it
        i = isl((0.1, 2.0), (2.05, 2.4, AIR), (3.4, 3.6))
        p = self.plan(words(("가나다", 0.0, 1.98, 0.9), tail=("네", 3.3, 3.6, 0.9)), i, 3.62)
        self.assertAlmostEqual(2.0, p["sound"], places=2)
        self.assertLessEqual(p["end"], 2.05 - 0.02 + 1e-6)
        # the audio stops with the sentence: never past the file
        i = isl((0.1, 2.0))
        p = self.plan(words(("가나다", 0.0, 2.0, 0.9), tail=("네", 2.0, 2.0, 0.0)), i, 2.02)
        self.assertLessEqual(p["end"], 2.02)


class CutTest(unittest.TestCase):
    def test_cut_keeps_the_span_fades_the_end_and_adds_room(self):
        a = np.concatenate([tone(1.0), quiet(0.5), tone(0.3)])
        out = tts._cut(a, SR, {"start": 0.0, "end": 1.0, "mute": []})
        self.assertEqual(int(1.1 * SR), len(out))
        self.assertLess(np.abs(out[int(0.999 * SR):]).max(), 0.02)        # faded out, then silence
        self.assertGreater(np.abs(out[int(0.5 * SR):int(0.6 * SR)]).max(), 0.25)

    def test_muted_stretch_is_silent_with_no_step_at_its_edges(self):
        a = tone(2.0)
        out = tts._cut(a, SR, {"start": 0.0, "end": 2.0, "mute": [(0.5, 1.0)]})
        self.assertEqual(0.0, float(np.abs(out[int(0.52 * SR):int(0.98 * SR)]).max()))
        self.assertLess(np.abs(np.diff(out[int(0.49 * SR):int(0.53 * SR)])).max(), 0.05)

    def test_clean_take_on_a_synthetic_take_without_whisper(self):
        # sentence (two tones), a breath, a tail stub at the very end; the words are given, as _align would
        a = np.concatenate([quiet(0.1), tone(0.8), quiet(0.07), tone(0.4), quiet(0.5), hiss(0.4), quiet(0.4), tone(0.15)])
        w = words(("가나다", 0.0, 0.9, 0.9), ("라마", 0.9, 1.36, 0.9), tail=("네", 2.6, 2.82, 0.9))
        import soundfile as sf
        with tempfile.TemporaryDirectory() as td:
            raw, dst = Path(td) / "raw.wav", Path(td) / "clean.wav"
            sf.write(str(raw), a, SR)
            note = tts._clean_take(raw, dst, "가나다 라마", words=w)
            out, _ = sf.read(str(dst), dtype="float32")
        self.assertAlmostEqual(1.37 + tts.ROOM, note["end"], delta=0.03)
        self.assertAlmostEqual(0.55, note["after"], delta=0.05)
        self.assertEqual([], note["flags"])
        self.assertAlmostEqual(1.37 + tts.ROOM - 0.08 + 0.1, len(out) / SR, delta=0.05)
        # the last 40 ms of the sentence's own sound are not faded any more
        tail = out[int((1.37 - 0.08 - 0.04) * SR):int((1.37 - 0.08) * SR)]
        self.assertGreater(float(np.abs(tail).max()), 0.25)


class TailHeardTest(unittest.TestCase):
    def w(self, *texts):
        return [tts.Word(t, k * 0.3, k * 0.3 + 0.3) for k, t in enumerate(texts)]

    def test_extra_word_at_the_end_is_noticed(self):
        self.assertTrue(tts._tail_heard(self.w("주문이", "옴.", "네."), "주문이 옴."))
        self.assertTrue(tts._tail_heard(self.w("다", "틀림", "내"), "다 틀림."))

    def test_a_sentence_that_ends_that_way_is_left_alone(self):
        self.assertFalse(tts._tail_heard(self.w("그게", "뭐", "네"), "그게 뭐 네"))
        self.assertFalse(tts._tail_heard(self.w("주문이", "옴."), "주문이 옴."))
        self.assertFalse(tts._tail_heard([], "주문이 옴."))


if __name__ == "__main__":
    unittest.main()
