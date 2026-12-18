"""Narration: Qwen3-TTS CustomVoice preset 'Sohee' with a delivery instruction.

Two backends render the same voice:
- "qwen": qwen-tts in-process. This is what GitHub Actions runs (CPU, ~5x
  realtime on 4 cores). Weights come from the Hugging Face cache.
- "voicebox": the Voicebox desktop app's local API, for previews on the PC.

Neither returns word timings, so faster-whisper measures them on the
rendered audio and the script's own words are laid onto that timeline.
The same transcript doubles as a pronunciation check: a take whose words
drift too far from the script (a swallowed ending, a slurred word) is
re-rolled with another seed.
"""
import difflib
import json
import os
import re
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from pipeline.util import ffprobe_duration, run, speech_bounds, to_wav

QWEN_MODEL = "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"
VOICEBOX_URL = "http://127.0.0.1:17493"
MIN_MATCH = 0.78     # transcript-vs-script similarity below this = re-roll
MAX_TAKES = 3
# Qwen3-TTS often stops before the last syllable has died away (음/함/임 cut off).
# Give it a throwaway tail after a pause so the real sentence ends naturally,
# then keep only the sentence (_clean_take).
TAIL = " ... 네."
TTS_VERSION = "sent-v5"   # part of the take cache key: bump when generation changes
# 2026-12-19 what a take may carry besides the sentence (_clean_take). Measured on fresh takes of the
# 12/11-12/17 scripts, see _clean_take.
CLOSURE = 0.2        # a silence shorter than this can sit inside a word (the stop before ㄸ/ㅃ/ㄲ holds up to 0.15 s)
HELD = 0.7           # the last syllable may ring this long after the word; more is a hum ("내용증명ㅇㅇㅇ" 1.2 s)
ROOM = 0.08          # quiet kept after the last stretch of the sentence, where the 40 ms fade-out then sits
BREATH_SHARE = 0.3   # share of a sound's energy under 1 kHz: voice 0.5-0.95, a breath, hiss or laugh of air under 0.25
BREATH_MIN = 0.18    # an airy sound shorter than this can be a syllable whispered between consonants (흑 0.15 s)
BREATH_SURE = 0.25   # from this length on no syllable is that airy: removed wherever it stands alone
# 2026-10-17 "pick the liveliest take": our openings measured 3.2-4.1 semitones of pitch spread and
# 5.3-6.7 syllables/s against 4.2-5.6 st and 6.7-8.4 syl/s for @dolongcha/@군림보/@통찰맨. Rendering
# a few takes and keeping the one with the most pitch movement (B test 10/13: 4.6 st, 7.3 syl/s)
# closes most of that gap with the same voice.
PICK_MATCH = 0.9    # takes at least this close to the script compete on liveliness


@dataclass
class Word:
    text: str
    start: float  # seconds
    end: float    # seconds


@dataclass
class TTSResult:
    audio_path: Path
    words: list[Word] = field(default_factory=list)
    duration: float = 0.0
    match: float = 1.0
    notes: dict = field(default_factory=dict)   # what the take cleaner dropped or flagged (_clean_take)


_qwen = None
_whisper = None


def _qwen_model():
    global _qwen
    if _qwen is None:
        import torch
        from qwen_tts import Qwen3TTSModel
        cuda = torch.cuda.is_available()
        if not cuda:
            torch.set_num_threads(os.cpu_count() or 4)
        _qwen = Qwen3TTSModel.from_pretrained(
            QWEN_MODEL, device_map="cuda" if cuda else "cpu",
            dtype=torch.bfloat16 if cuda else torch.float32)
    return _qwen


def release_models() -> None:
    """Free the 7 GB of TTS weights before the memory-hungry render steps."""
    global _qwen
    _qwen = None
    import gc
    gc.collect()


def _whisper_model():
    global _whisper
    if _whisper is None:
        from faster_whisper import WhisperModel
        _whisper = WhisperModel("small", device="cpu", compute_type="int8")
    return _whisper


def _load16k(path: Path):
    """16 kHz mono float32 via ffmpeg. faster-whisper's own decoder goes
    through PyAV, whose releases break its open() signature from time to time."""
    import subprocess

    import numpy as np
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-f", "f32le",
                          "-ac", "1", "-ar", "16000", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def _gen_qwen(text: str, speaker: str, instruct: str, seed: int, out: Path) -> None:
    import soundfile as sf
    import torch
    torch.manual_seed(seed)
    # 12.5 audio frames a second. Sohee reads about 5.5 syllables a second, so three times the text's length
    # plus 4 s is far more than any real take; the library's own limit (2048 frames = 164 s) would let a take
    # that never finds its end run for half an hour on the CPU runner.
    wavs, sr = _qwen_model().generate_custom_voice(
        text=text, speaker=speaker, language="Korean", instruct=instruct or None,
        max_new_tokens=int(12.5 * (len(text) / 6 * 3 + 4)))
    sf.write(str(out), wavs[0], sr)


def _gen_voicebox(text: str, profile_id: str, instruct: str, seed: int, out: Path) -> None:
    body = {"profile_id": profile_id, "text": text, "language": "ko", "seed": seed,
            "engine": "qwen_custom_voice"}
    if instruct:
        body["instruct"] = instruct
    req = urllib.request.Request(f"{VOICEBOX_URL}/generate", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    gid = json.load(urllib.request.urlopen(req, timeout=60))["id"]
    deadline = time.time() + 600
    while True:
        h = json.load(urllib.request.urlopen(f"{VOICEBOX_URL}/history/{gid}", timeout=60))
        if h.get("status") == "completed":
            break
        if h.get("status") in ("failed", "error") or time.time() > deadline:
            raise RuntimeError(f"voicebox {gid}: {h.get('status')} {h.get('error')}")
        time.sleep(1)
    out.write_bytes(urllib.request.urlopen(f"{VOICEBOX_URL}/audio/{gid}", timeout=60).read())


def _map_words(display: str, heard: list[Word]) -> list[Word]:
    """Lay the script's words onto the timeline whisper heard, by position:
    whisper's spelling drifts (삼백만 -> 300만) and its word split can differ,
    so each script word takes the span of whisper's characters at the same
    fraction of the sentence. Pauses whisper heard stay where they are."""
    chars: list[tuple[float, float]] = []
    for w in heard:
        n = max(1, len(w.text.strip()))
        step = (w.end - w.start) / n
        chars += [(w.start + k * step, w.start + (k + 1) * step) for k in range(n)]
    tokens = display.split()
    total = sum(len(t) for t in tokens)
    if not chars or not total:
        return []
    out, pos = [], 0
    for t in tokens:
        a = int(pos / total * len(chars))
        b = max(a, int((pos + len(t)) / total * len(chars)) - 1)
        out.append(Word(t, chars[a][0], chars[min(b, len(chars) - 1)][1]))
        pos += len(t)
    return out


def _islands(a, sr: int, below: float = 35.0, floor: float = -62.0, bridge: float = 0.04) -> list[tuple]:
    """Stretches of sound in a take: (start, end, level, low) - seconds, the peak level in dB against the
    take's loud level, and the share of the stretch's energy under 1 kHz (voice sits there, air does not).
    A 10 ms frame is sound when it is within `below` dB of the loud level (95th percentile) and above
    `floor` dBFS; a silence shorter than `bridge` does not split a stretch."""
    import numpy as np
    hop = int(sr * 0.01)
    n = len(a) // hop
    if n < 5:
        return []
    db = 20 * np.log10(np.sqrt((a[:n * hop].reshape(n, hop) ** 2).mean(axis=1)) + 1e-9)
    top = float(np.percentile(db, 95))
    on = (db > top - below) & (db > floor)
    gap = max(1, int(round(bridge / 0.01)))
    out, i = [], 0
    while i < n:
        if not on[i]:
            i += 1
            continue
        j = i
        while j < n and on[j:j + gap + 1].any():
            j += 1
        seg = a[i * hop:j * hop]
        spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
        f = np.fft.rfftfreq(len(seg), 1 / sr)
        low = float(spec[(f >= 80) & (f < 1000)].sum() / (spec[f >= 80].sum() + 1e-12))
        out.append((round(i * 0.01, 2), round(j * 0.01, 2), round(float(db[i:j].max() - top), 1), round(low, 3)))
        i = j
    return out


def _phrases(isl: list, bridge: float = CLOSURE) -> list[tuple]:
    """Stretches that belong together (a stop's closure between them): (start, end, first stretch, last stretch)."""
    out = []
    for k, x in enumerate(isl):
        if out and x[0] - out[-1][1] < bridge:
            out[-1] = (out[-1][0], x[1], out[-1][2], k)
        else:
            out.append((x[0], x[1], k, k))
    return out


def _syllables(word: str) -> int:
    return max(1, sum("가" <= c <= "힣" for c in word) + 2 * sum(c.isdigit() for c in word)
               + sum(c.isascii() and c.isalpha() for c in word) // 2)


def _align(samples, text: str) -> list[tuple]:
    """Where each word of a known text sits in a clip (16 kHz samples): (word, start, end, probability).
    faster-whisper lays the text's own tokens on the audio - the step behind its word timestamps - so nothing
    is recognised first, and a word that was never spoken comes back with a probability near zero.
    The first word always starts at 0 (the alignment begins on it); only its end is a real boundary."""
    from faster_whisper.audio import pad_or_trim
    from faster_whisper.tokenizer import Tokenizer
    m = _whisper_model()
    frames = m.feature_extractor.nb_max_frames
    if len(samples) > 29.5 * 16000:
        raise ValueError("clip over 30 s")
    tok = Tokenizer(m.hf_tokenizer, m.model.is_multilingual, task="transcribe", language="ko")
    enc = m.encode(pad_or_trim(m.feature_extractor(samples)[:, :frames]))
    tokens = [t for t in tok.encode(" " + text.strip()) if t < tok.eot]
    n = min(len(samples) // 160, frames)
    try:                      # faster-whisper 1.1+: a batch of token lists in, a list of lists out
        res = m.find_alignment(tok, [tokens], enc, n)
    except TypeError:         # before: one token list in, one list out
        res = m.find_alignment(tok, tokens, enc, n)
    if res and isinstance(res[0], list):
        res = res[0]
    return [(w["word"].strip(), float(w["start"]), float(w["end"]), float(w["probability"]))
            for w in res if w["word"].strip()]


def _script_words(words: list, n_tail: int) -> tuple[list, tuple | None]:
    """(the script's words, the tail word) out of _align's list, punctuation dropped."""
    content = [w for w in words if any(c.isalnum() for c in w[0])]
    if not n_tail:
        return content, None
    return content[:len(content) - n_tail], (content[-1] if len(content) > n_tail else None)


def _plan(words: list, isl: list, n_tail: int, dur: float, end_at: int | None = None) -> dict:
    """Which part of a take is the sentence. words: the script's words and then the tail's, laid on the audio
    by _align ([] when that failed); isl: _islands. Returns the span to keep, stretches to silence inside it
    and what was found (flags, seconds dropped) for the take picker and the log. "ends" lists every phrase
    the sentence could end in; end_at picks one of them (None: the likeliest)."""
    out = {"start": 0.0, "end": dur, "sound": dur, "mute": [], "glued": None, "ends": [], "flags": [],
           "after": 0.0, "before": 0.0, "air": 0.0}
    if not isl:
        out["flags"].append("silent")
        return out
    script, tail = _script_words(words, n_tail)
    ph = _phrases(isl)
    if script:
        # The sentence ends in the stretch of sound that holds its last word. whisper's span for that word
        # can reach into a neighbour: back into the word before when a pause precedes it ("여기서 … 반전"),
        # forward over a hum or breath that follows ("옴 … 흠"). Every stretch the span touches is a
        # candidate; the likeliest holds most of the time the word can take, counted from the span's start.
        last = script[-1]
        cands = [k for k, p in enumerate(ph) if min(p[1], last[2]) - max(p[0], last[1]) >= 0.03]
        if not cands:         # the word was put in a silence: the stretch that comes next is it
            cands = [next((k for k, p in enumerate(ph) if p[1] > last[1]), len(ph) - 1)]
        # a word has a vowel: a stretch that is nothing but air (a breath in the pause) cannot hold it
        cands = [k for k in cands if any(x[3] >= BREATH_SHARE for x in isl[ph[k][2]:ph[k][3] + 1])] or cands
        out["ends"] = cands
        hi = min(last[2], last[1] + 0.3 * _syllables(last[0]) + 0.2)
        e = end_at if end_at is not None else max(cands, key=lambda k: min(ph[k][1], hi) - max(ph[k][0], last[1]))
        word_end = min(max(last[2], ph[e][0]), ph[e][1]) if last[2] > ph[e][0] + 0.03 else ph[e][1]
    else:
        # No alignment: the old pause rule, at most two short stretches after a clear pause (a breath, "네").
        out["flags"].append("no-align")
        e = len(ph) - 1
        while e > 0 and len(ph) - 1 - e < 2 and ph[e][1] - ph[e][0] <= 0.6 and ph[e][0] - ph[e - 1][1] >= 0.25:
            e -= 1
        word_end = ph[e][1]
    k1 = ph[e][3]
    while k1 > ph[e][2] and isl[k1][0] > word_end + 0.3:
        # Sound that starts well after the word is over is not the word: a breath and a stub of "네", each
        # under 0.2 s from the one before, hang on the sentence like a closure would (a closure runs to 0.21 s).
        k1 -= 1
    while k1 > ph[e][2] and isl[k1][3] < BREATH_SHARE and isl[k1][0] >= word_end - 0.05:
        # Air hanging on the last syllable (a laugh of breath 0.1 s after "…다고"). Air that whisper counts
        # into the word stays: a last syllable can be whispered ("아파트", "없음" on a sighing tone).
        k1 -= 1
    end = isl[k1][1]
    word_end = min(word_end, end)
    if tail and tail[3] >= 0.5 and word_end + 0.08 < tail[2] <= end + 0.05:
        # the tail came without a pause: cut where the sound dips between the two, a held note included
        out["glued"] = (max(0.0, word_end - 0.02), min(tail[2] - 0.06, word_end + HELD))
        out["flags"].append("glued")
    elif end - word_end > HELD:
        end = word_end + HELD
        out["flags"].append("held")
    out["sound"] = min(dur, end)       # where the sentence's own sound ends; "end" is where the take is cut
    if not out["flags"] or out["flags"] == ["no-align"]:
        # The stretch ends where the level has fallen 35 dB; a closing ㅁ/ㄴ/ㅇ rings on below that. Keep up to
        # ROOM of it so the fade-out works on the ring, not on the consonant (12/14 07시 "…중이었음" came
        # back as "중이었어", 12/11 18시 "버려짐" as "버려져" when the fade sat inside the last 40 ms of sound).
        nxt = isl[k1 + 1][0] if k1 + 1 < len(isl) else dur + ROOM
        end += max(0.0, min(ROOM, nxt - 0.02 - end))
    out["end"] = min(dur, end)
    out["after"] = round(sum(x[1] - x[0] for x in isl[k1 + 1:]), 2)
    if not out["after"] and isl[k1][1] >= dur - 0.03 and "glued" not in out["flags"]:
        out["flags"].append("abrupt")      # no tail was said: the audio stops inside the sentence's own end
    # Air inside and in front of the sentence: a breath, a sigh, a hiss. Long ones go wherever they stand
    # alone; shorter ones only between clear pauses, where no whispered syllable can be.
    start_k = 0
    for k in range(k1 + 1):
        a0, a1, level, low = isl[k]
        if low >= BREATH_SHARE:
            continue
        before = a0 - isl[k - 1][1] if k else 9.0
        after = isl[k + 1][0] - a1 if k < k1 else 9.0
        if not (a1 - a0 >= BREATH_SURE or (a1 - a0 >= BREATH_MIN and before >= 0.15 and after >= 0.15)):
            continue
        if k == k1:           # the sentence's own last stretch is never air
            continue
        keep = 0.06 if after < 0.06 else 0.0     # right against a word it may be that word's consonant, drawn out
        if (level > -20 and a1 - a0 >= BREATH_SURE) or a1 - a0 >= 0.6:
            out["flags"].append("noise")
        out["air"] = round(out["air"] + (a1 - a0 - keep), 2)
        if k == start_k:      # nothing but air so far: the take starts after it, at the next sound
            start_k = k + 1
            out["start"] = a1 - keep if keep else max(a1, isl[k + 1][0] - 0.02)
            out["before"] = round(out["start"], 2)
        else:
            out["mute"].append((a0, a1 - keep))
    if start_k == 0:
        out["start"] = max(0.0, isl[0][0] - 0.02)
    return out


def _quietest(a, sr: int, lo: float, hi: float) -> float:
    """The quietest 20 ms inside [lo, hi] seconds."""
    import numpy as np
    win, hop = int(0.02 * sr), int(0.005 * sr)
    i0, i1 = max(0, int(lo * sr)), min(len(a) - win, int(hi * sr))
    if i1 <= i0:
        return max(lo, min(hi, (lo + hi) / 2))
    starts = range(i0, i1, hop)
    rms = [float(np.sqrt(np.mean(a[s:s + win] ** 2))) for s in starts]
    return (starts[int(np.argmin(rms))] + win / 2) / sr


def _cut(a, sr: int, plan: dict):
    """The planned part of a take: silenced stretches fade in and out over 8 ms, the end fades over 40 ms
    (no click) and 0.1 s of room follows."""
    import numpy as np
    a = a.copy()
    ramp = int(0.008 * sr)
    for m0, m1 in plan["mute"]:
        i0, i1 = int(m0 * sr), int(m1 * sr)
        if i1 - i0 <= 2 * ramp:
            continue
        a[i0:i0 + ramp] *= np.linspace(1, 0, ramp, dtype=np.float32)
        a[i0 + ramp:i1 - ramp] = 0
        a[i1 - ramp:i1] *= np.linspace(0, 1, ramp, dtype=np.float32)
    piece = a[int(plan["start"] * sr):int(plan["end"] * sr)].copy()
    fi, fo = min(int(0.005 * sr), len(piece)), min(int(0.04 * sr), len(piece))
    piece[:fi] *= np.linspace(0, 1, fi, dtype=np.float32)
    piece[len(piece) - fo:] *= np.linspace(1, 0, fo, dtype=np.float32)
    return np.concatenate([piece, np.zeros(int(0.1 * sr), dtype=np.float32)])


def _clean_take(raw: Path, dst: Path, text: str, words: list | None = None) -> dict:
    """Write only the sentence of a raw take ("<sentence> ... 네.") to `dst`, still at natural speed.

    2026-12-19 (사용자: "가끔 이상한 잡소리가 섞여 들어갈 때가 있어"). Until now the tail was cut by a pause rule
    on the sped-up take: the last silence that ends inside the final second and at least 0.12 s before the
    end. Qwen3-TTS stops the audio the moment the last word has begun, so "네" is often a 0.1 s stub and
    the rule let it through; and whatever came between the sentence and "네" (the breath before it) stayed.
    Now whisper lays the script on the take (_align) and the take is cut after the stretch of sound that holds
    the script's last word, whatever follows it; long breaths, sighs and hiss in front of and inside the
    sentence are silenced (_plan). The numbers behind the thresholds are in tools/TTS_NOISE.md.
    """
    import soundfile as sf
    a, sr = sf.read(str(raw), dtype="float32")
    if a.ndim > 1:
        a = a.mean(axis=1)
    isl = _islands(a, sr)
    n_tail = sum(any(c.isalnum() for c in t) for t in TAIL.split())
    if words is None:
        words = []
        if isl:
            try:
                words = _align(_load16k(raw), text + TAIL)
            except Exception as ex:     # whisper's alignment step is not public API: the pause rule still works
                print(f"    align failed ({type(ex).__name__}: {str(ex)[:80]}) - pause rule")
    was, _ = _script_words(words, n_tail)
    tmp = dst.with_suffix(".chk.wav")

    def made(plan: dict):
        if plan["glued"]:
            plan["end"] = _quietest(a, sr, *plan["glued"])
        return _cut(a, sr, plan)

    def heard_again(samples) -> list:
        """The script's words on a cut of the take (no tail in the text: it should be gone)."""
        sf.write(str(tmp), samples, sr)
        try:
            return _script_words(_align(_load16k(tmp), text), 0)[0]
        finally:
            tmp.unlink(missing_ok=True)

    plan = _plan(words, isl, n_tail, len(a) / sr)
    out = made(plan)
    try:
        if len(plan["ends"]) > 1:
            # Several stretches could hold the last word: cut after each and lay the script on the cut.
            # Where the word is missing its probability collapses; the earliest cut that keeps it wins.
            trials = []
            for k in plan["ends"]:
                p = _plan(words, isl, n_tail, len(a) / sr, end_at=k)
                o = made(p)
                now = heard_again(o)
                trials.append((now[-1][3] if now else 0.0, p, o))
            best = max(t[0] for t in trials)
            sure, plan, out = next(t for t in trials if t[0] >= 0.6 * best)
            plan["flags"].append("end-checked")
        if was and (plan["mute"] or plan["before"]):
            # Silencing must not cost a word: if a word that was clear on the raw take is half as sure on the
            # cleaned one, the "air" was part of it - keep everything up to the end cut.
            now = heard_again(out)
            if [w[0] for w, v in zip(was, now) if w[3] >= 0.4 and v[3] < 0.5 * w[3]]:
                plan.update(mute=[], start=max(0.0, isl[0][0] - 0.02), before=0.0, air=0.0)
                plan["flags"] = [f for f in plan["flags"] if f != "noise"] + ["kept-air"]
                out = _cut(a, sr, plan)
    except Exception as ex:
        print(f"    re-check failed ({type(ex).__name__}: {str(ex)[:80]}) - first plan kept")
    sf.write(str(dst), out, sr)
    return {k: plan[k] for k in ("flags", "after", "before", "air")} | {"end": round(plan["end"], 2), "start": round(plan["start"], 2)}


def _squeeze_pauses(path: Path, keep: float = 0.1, longer_than: float = 0.15) -> None:
    """Shorten every pause inside the sentence to `keep` seconds, in place.

    Qwen3-TTS stops for 0.4-0.7 s mid-sentence ("근데 ... 데려간 이유가"), most of
    all on tones like 비밀 털어놓듯 / 뜸 들이며. @dolongcha and @군림보 never pause
    longer than ~0.2 s, so ours sounded chopped into odd phrases (2026-10-07).
    """
    import numpy as np
    import soundfile as sf
    a, sr = sf.read(str(path), dtype="float32")
    if a.ndim > 1:
        a = a.mean(axis=1)
    hop = int(sr * 0.01)
    n = len(a) // hop
    if n < 10:
        return
    db = 20 * np.log10(np.sqrt((a[:n * hop].reshape(n, hop) ** 2).mean(axis=1)) + 1e-9)
    quiet = db < max(np.percentile(db, 90) - 30, -55)
    voiced = np.flatnonzero(~quiet)
    if len(voiced) < 2:
        return
    first, last = voiced[0], voiced[-1]   # lead-in / tail are trimmed elsewhere
    pieces, pos, i = [], 0, first
    ramp = int(0.005 * sr)                # 5 ms down and up at each join: two unequal noise floors meet without a tick
    while i <= last:
        if not quiet[i]:
            i += 1
            continue
        j = i
        while j <= last and quiet[j]:
            j += 1
        if (j - i) * 0.01 > longer_than:
            half = int(keep / 2 * sr)
            s, e = i * hop, j * hop
            piece = a[pos:s + half].copy()
            piece[-ramp:] *= np.linspace(1, 0, ramp, dtype=np.float32)
            if pieces:
                piece[:ramp] *= np.linspace(0, 1, ramp, dtype=np.float32)
            pieces.append(piece)
            pos = e - half
        i = j
    if not pieces:
        return
    piece = a[pos:].copy()
    piece[:ramp] *= np.linspace(0, 1, ramp, dtype=np.float32)
    pieces.append(piece)
    sf.write(str(path), np.concatenate(pieces), sr)


CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
JONG = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"


def _norm(s: str) -> str:
    """Compare by sound, not spelling: whisper writes what it hears, and Korean
    liaison makes "한 말이 더 가관임" sound like "한 마리 더 가과님". Split syllables
    into jamo and drop the silent initial ㅇ, and the two become identical."""
    out = []
    for ch in re.sub(r"[^0-9A-Za-z가-힣]", "", s).lower():
        code = ord(ch) - 0xAC00
        if 0 <= code < 11172:
            c, j, t = code // 588, (code % 588) // 28, code % 28
            out.append(("" if CHO[c] == "ㅇ" else CHO[c]) + JUNG[j] + JONG[t].strip())
        else:
            out.append(ch)
    return "".join(out)


def pitch_spread(path: Path) -> float:
    """Standard deviation of the voice's pitch in semitones - how much the line moves
    up and down. A flat read-aloud take scores ~3, a lively storyteller ~5."""
    import numpy as np
    try:
        import librosa
    except ImportError:   # no pitch tracker: every take ties and the closest match wins
        return 0.0
    y = _load16k(path)
    f0, voiced, _ = librosa.pyin(y, fmin=80, fmax=500, sr=16000, frame_length=1024)
    f0 = f0[voiced & ~np.isnan(f0)]
    if len(f0) < 10:
        return 0.0
    return float(np.std(12 * np.log2(f0 / np.median(f0))))


def pitch_median(path: Path) -> float:
    """Median pitch of the voice in Hz (0.0 when it cannot be measured)."""
    import numpy as np
    try:
        import librosa
    except ImportError:
        return 0.0
    f0, voiced, _ = librosa.pyin(_load16k(path), fmin=80, fmax=600, sr=16000, frame_length=1024)
    f0 = f0[voiced & ~np.isnan(f0)]
    return float(np.median(f0)) if len(f0) >= 10 else 0.0


def _off_band(hz: float, band) -> float:
    """Semitones outside the wanted pitch band (0 inside it, or when there is no band / no measurement)."""
    import math
    if not band or not hz:
        return 0.0
    lo, hi = band
    return 12 * math.log2(lo / hz) if hz < lo else 12 * math.log2(hz / hi) if hz > hi else 0.0


def _similarity(heard: str, *scripts: str) -> float:
    h = _norm(heard)
    return max(difflib.SequenceMatcher(None, h, _norm(s)).ratio() for s in scripts if s)


def synthesize(
    text: str,
    out_wav: Path,
    *,
    engine: str,
    voice: str,
    instruct: str = "",
    speed: float = 1.0,
    display: str | None = None,
    seed: int = 7,
    head_pad: float = 0.05,
    tail_pad: float = 0.12,
    takes: int = 1,
    pitch_band: tuple | None = None,
) -> TTSResult:
    """Render one segment, trimmed of dead air, with word timings.

    text is what the voice reads (numbers spelled out); display is what the
    captions show. takes=1: takes that mishear the script get re-rolled up to
    MAX_TAKES times and the closest one is kept. takes>1: that many takes are
    rendered and, among those that match the script (PICK_MATCH), the one whose
    pitch moves most wins - a long or rushed outlier is marked down.
    """
    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    display = display or text
    gen = _gen_qwen if engine == "qwen" else _gen_voicebox

    # Same sentence, same voice settings -> reuse the take (re-renders and retries skip TTS)
    import hashlib
    import shutil
    key = hashlib.sha1(json.dumps([TTS_VERSION, engine, voice, instruct, speed, seed, text, display, takes]
                                             + ([list(pitch_band)] if pitch_band else []),
                                  ensure_ascii=False).encode()).hexdigest()[:20]
    cdir = Path(__file__).resolve().parent.parent / "cache" / "tts"
    if (cdir / f"{key}.json").exists() and (cdir / f"{key}.wav").exists():
        meta = json.loads((cdir / f"{key}.json").read_text(encoding="utf-8"))
        shutil.copyfile(cdir / f"{key}.wav", out_wav)
        return TTSResult(out_wav, [Word(*w) for w in meta["words"]], meta["duration"], meta["match"],
                         meta.get("notes") or {})
    res = _synthesize_fresh(text, out_wav, gen=gen, voice=voice, instruct=instruct, speed=speed,
                            display=display, seed=seed, head_pad=head_pad, tail_pad=tail_pad, takes=takes,
                            pitch_band=pitch_band)
    cdir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(out_wav, cdir / f"{key}.wav")
    (cdir / f"{key}.json").write_text(json.dumps(
        {"words": [[w.text, w.start, w.end] for w in res.words], "duration": res.duration, "match": res.match,
         "notes": res.notes}, ensure_ascii=False), encoding="utf-8")
    return res


# What a take loses in the pick for each thing the cleaner found (in semitones of pitch spread, the unit the
# takes compete in; lively takes lead flat ones by 0.5-1.5). A take is still used when every take has the flaw.
FLAWS = {"noise": 3.0,        # a loud or long breath, sigh or hiss was silenced - the take around it is rarely right
         "kept-air": 3.0,     # air that could not be taken out without hurting a word
         "tail-heard": 3.0,   # whisper still hears the throwaway word at the end
         "held": 2.0,         # the last syllable hummed on and was faded
         "glued": 2.0,        # the tail came without a pause and was cut at a dip
         "no-align": 1.0,     # cut by the pause rule only
         "abrupt": 1.0}       # no tail was said, so Qwen's early stop sits on the sentence's own last syllable
# These never win against a take without them, however lively it measures. On the 178 test sentences the old
# pick, which knew nothing of them, put 8 such takes into videos although a sound take was there each time
# (a hum with the tail glued on, loud breaths, a first consonant hissing for 0.3 s) - tools/TTS_NOISE.md.
REPAIRED = {"noise", "kept-air", "tail-heard", "held", "glued"}


def _tail_heard(heard: list[Word], text: str) -> bool:
    """whisper hears the throwaway word after the sentence (spelled 네/내/넹/예 …) though the script does not end so."""
    said, want = _norm(" ".join(w.text for w in heard)), _norm(text)
    tails = {_norm(t) for t in ("네", "내", "넵", "넹", "예", "네에")}
    return bool(heard) and _norm(heard[-1].text) in tails and not any(want.endswith(t) for t in tails) \
        and len(said) > len(want)


def _take(text, out_wav, take, *, gen, voice, instruct, speed, display, seed):
    """One rendered take: (match, path, heard words, duration, notes of the cleaner)."""
    raw = out_wav.with_suffix(f".take{take}.wav")
    clean = out_wav.with_suffix(f".take{take}.clean.wav")
    sped = out_wav.with_suffix(f".take{take}.sped.wav")
    gen(text + TAIL, voice, instruct, seed + take * 101, raw)
    notes = _clean_take(raw, clean, text)
    raw.unlink(missing_ok=True)
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(clean),
         "-af", f"atempo={speed:.3f}", "-ar", "24000", "-ac", "1", str(sped)])
    clean.unlink(missing_ok=True)
    _squeeze_pauses(sped)
    heard = hear(sped)
    if _tail_heard(heard, text):
        notes["flags"].append("tail-heard")
    return _similarity(" ".join(w.text for w in heard), text, display), sped, heard, ffprobe_duration(sped), notes


def hear(path: Path) -> list[Word]:
    """What whisper hears in a clip, word by word, on the clip's own timeline."""
    segs, _ = _whisper_model().transcribe(_load16k(path), language="ko", word_timestamps=True)
    return [Word(w.word.strip(), w.start, w.end) for s in segs for w in (s.words or []) if w.word.strip()]


def _synthesize_fresh(text, out_wav, *, gen, voice, instruct, speed, display, seed, head_pad, tail_pad,
                      takes=1, pitch_band=None) -> TTSResult:

    best = None
    if takes > 1:
        cands = [_take(text, out_wav, k, gen=gen, voice=voice, instruct=instruct, speed=speed,
                       display=display, seed=seed) for k in range(takes)]
        ok = [c for c in cands if c[0] >= PICK_MATCH] or [max(cands, key=lambda c: c[0])]
        med = sorted(c[3] for c in ok)[len(ok) // 2]
        spread = {id(c): pitch_spread(c[1]) for c in ok}
        # 2026-11-24 the title: 132 videos - a flat title read (median under 230 Hz) kept 3.4 points fewer feed
        # viewers than its week's median, a lively one (290-320 Hz) 3.2 more; above 320 it falls again.
        # With a band the take closest to it wins (1 point per semitone outside), liveliness breaks ties.
        level = {id(c): pitch_median(c[1]) for c in ok} if pitch_band else {}
        # 2026-12-19 a take the cleaner had to repair loses to a clean one (FLAWS), before liveliness counts.
        flaw = {id(c): sum(FLAWS.get(f, 0.0) for f in set(c[4]["flags"])) for c in cands}
        sound = [c for c in ok if not REPAIRED & set(c[4]["flags"])] or ok
        pick = max(sound, key=lambda c: spread[id(c)] - 2.0 * abs(c[3] - med) / med
                   - 1.0 * _off_band(level.get(id(c), 0.0), pitch_band) - flaw[id(c)])
        print("    takes " + " ".join(f"[m{c[0]:.2f} {spread.get(id(c), 0):.1f}st {c[3]:.1f}s"
                                      + (f" {level[id(c)]:.0f}Hz" if id(c) in level else "")
                                      + ("".join(f" {f}" for f in c[4]["flags"])) + "]" for c in cands)
              + f" -> {cands.index(pick) + 1}")
        for c in cands:
            if c is not pick:
                c[1].unlink(missing_ok=True)
        best = pick[:3] + (pick[4],)
    for take in range(MAX_TAKES if best is None else 0):
        match, sped, heard, _, notes = _take(text, out_wav, take, gen=gen, voice=voice, instruct=instruct,
                                             speed=speed, display=display, seed=seed)
        if best is None or match > best[0]:
            if best:
                best[1].unlink(missing_ok=True)
            best = (match, sped, heard, notes)
        else:
            sped.unlink(missing_ok=True)
        if match >= MIN_MATCH:
            break
        print(f"    take {take + 1}: match {match:.2f} < {MIN_MATCH} - re-rolling")

    match, sped, heard, notes = best
    if notes["after"] or notes["air"] or notes["flags"]:
        print(f"    cleaned: {notes['after']:.2f}s after the sentence, {notes['air']:.2f}s of air"
              + ("".join(f", {f}" for f in notes["flags"])))
    words = _map_words(display, heard)
    if not words:
        to_wav(sped, out_wav)
        sped.unlink(missing_ok=True)
        return TTSResult(out_wav, [], ffprobe_duration(out_wav), match, notes)

    raw_duration = ffprobe_duration(sped)
    audio_start, audio_end = speech_bounds(sped)
    start = max(0.0, min(audio_start, words[0].start) - head_pad)
    end = min(raw_duration, audio_end + tail_pad)
    to_wav(sped, out_wav, start=start, end=end)
    sped.unlink(missing_ok=True)
    duration = ffprobe_duration(out_wav)
    # Keep every word inside the trimmed clip: a cue that outlives its clip
    # overlaps the next segment's first cue and the two render garbled.
    shifted = [Word(w.text, min(max(0.0, w.start - start), duration),
                    min(max(0.0, w.end - start), duration)) for w in words]
    return TTSResult(out_wav, shifted, duration, match, notes)
