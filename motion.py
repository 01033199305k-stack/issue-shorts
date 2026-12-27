"""Motion renderer in the reference channel's (@군림보) style.

The frame: black, a two-line title on top (white + yellow) that never moves,
a white panel underneath where いらすとや people and props pop in one by one
as the narration reaches them, and the caption phrase (up to 2 lines) over the
bottom of the panel, coloured by the sentence's role (segment "cap": narr / hit /
quote / shout / sweet / react - @dolongcha style, 2026-10-08). Scenes can punch,
push or pull the camera ("visual.cam") and enter with a whoosh or a flash ("visual.tr").

Every element is a function of t: the page exposes render(t) and headless
Chrome captures it frame by frame (same idea as news-factory/motion.py), so a
render is reproducible and needs no GPU.

Segment visual spec (script v2):
    "visual": {"bg": "white", "items": [
        {"type": "illust", "q": "タクシー 乗車拒否", "pos": "left", "size": "l", "at": 0.0, "fx": "slide-right"},
        {"type": "text", "text": "45kg", "style": "big", "pos": "top-right", "at": 0.5, "fx": "pop"},
        {"type": "crowd", "q": "男の子", "count": 12, "pos": "center", "at": 0.2},
        {"type": "emoji", "text": "💥", "pos": "right", "size": "m", "at": 0.6, "fx": "shake"}]}
Old v1 "card" specs are converted by card_to_visual().

2026-10-12 @통찰맨 look: "bg" may name a place photo (assets/places/<bg>.jpg - office, hospital,
street...) and the scene's people then stand in it, big and cut off by the panel's bottom edge.
Story props are drawn here, not searched for: {"type": "doc", "title": "계약서", "lines": [...],
"mark": 1} (paper with a red circle drawn round line `mark`), {"type": "sms", "from": "회사",
"lines": [...]} (phone with text bubbles), {"type": "price", "label": "냉장고", "old": "135만 원",
"new": "108만 원"} and {"type": "warn"} (big yellow warning sign over a greyed-out scene).
"""
import datetime as dt
import html as _html
import json
import math
import os
import re
import subprocess
from pathlib import Path

W, H, FPS = 1080, 1920, 30
PANEL_TOP, PANEL_H = 470, 960   # reference proportions: one picture fills a near-square panel
LEAD = 0.18          # visuals land a hair before the voice (J-cut) - late visuals feel slow

POS = {  # centre points in panel coordinates (1080 x 960); the one-line caption owns y > ~860
    "center": (540, 440), "left": (290, 455), "right": (790, 455),
    "top": (540, 120), "bottom": (540, 700),
    "top-left": (270, 140), "top-right": (810, 140),
    "bottom-left": (270, 700), "bottom-right": (810, 700),
}
SIZE = {"s": 260, "m": 440, "l": 600, "xl": 760}
Z = {"illust": 1, "crowd": 1, "emoji": 2, "text": 3}   # words always sit on top of pictures
BG = {
    "white": "#ffffff",
    "sky": "linear-gradient(180deg,#bfe3ff 0%,#eaf6ff 100%)",
    "beach": "linear-gradient(180deg,#8fd3ff 0%,#d8f1ff 55%,#f6e3b4 56%,#f1d79c 100%)",
    "room": "linear-gradient(180deg,#fbf3e6 0%,#f3e4cc 100%)",
    "city": "linear-gradient(180deg,#dfe7f1 0%,#c9d5e4 100%)",
    "paper": "#fffdf3",
    "night": "linear-gradient(180deg,#1b2440 0%,#0b1020 100%)",
    "red": "radial-gradient(circle at 50% 45%,#ff6b6b 0%,#c81e1e 100%)",
}
PLACES_DIR = Path(__file__).resolve().parent / "assets" / "places"   # CC0 photos, blurred (CREDITS.md)
PLACES = sorted(x.stem for x in PLACES_DIR.glob("*.jpg"))
PROPS = {"doc", "sms", "price", "warn"}
SHAKE_SFX = {"punch", "stamp", "exclaim"}
CAPTION_LIKE = {"label", "small", "bubble", "red", "big", "stamp"}   # dropped: they repeat the caption


def esc(s) -> str:
    return _html.escape(str(s or "")).replace("\n", "<br>")


def file_url(p) -> str:
    return "file:///" + os.path.abspath(p).replace("\\", "/").lstrip("/")


# ─────────────────────────────────────────── v1 card -> v2 visual
def card_to_visual(c: dict) -> dict:
    k, items = c.get("kind"), []
    if k == "scene":
        glyphs = _split_emoji(c.get("emoji", ""))[:3]
        slots = {1: ["center"], 2: ["left", "right"], 3: ["left", "center", "right"]}.get(len(glyphs), ["center"])
        for n, (g, p) in enumerate(zip(glyphs, slots)):
            items.append({"type": "emoji", "text": g, "pos": p, "size": "m", "at": 0.08 * n, "fx": "pop"})
        if c.get("label"):
            items.append({"type": "text", "text": c["label"], "style": "label", "pos": "top", "at": 0.15, "fx": "pop"})
    elif k == "number":
        if c.get("label"):
            items.append({"type": "text", "text": c["label"], "style": "label", "pos": "top", "at": 0.0, "fx": "pop"})
        items.append({"type": "text", "text": c.get("value", ""), "style": "big", "pos": "center", "at": 0.1, "fx": "pop"})
    elif k == "quote":
        for n, line in enumerate((c.get("lines") or [])[:2]):
            items.append({"type": "text", "text": line, "style": "bubble",
                          "pos": "top-left" if n == 0 else "bottom-right", "at": 0.05 + 0.35 * n, "fx": "pop"})
    elif k == "stamp":
        items.append({"type": "text", "text": c.get("word", ""), "style": "stamp", "pos": "center", "at": 0.1, "fx": "stamp"})
    elif k == "list":
        items.append({"type": "text", "text": c.get("head", ""), "style": "label", "pos": "top", "at": 0.0, "fx": "pop"})
        rows = (c.get("items") or [])[:3]
        for n, row in enumerate(rows):
            items.append({"type": "text", "text": row, "style": "row", "pos": "center",
                          "dy": (n - (len(rows) - 1) / 2) * 120, "at": 0.15 + 0.25 * n, "fx": "slide-left"})
    return {"bg": "white", "items": items}


def _split_emoji(s: str) -> list[str]:
    # group ZWJ sequences / variation selectors with their base character
    out, cur = [], ""
    for ch in s:
        if cur and (ch in "\u200d\ufe0f" or cur.endswith("\u200d") or 0x1F3FB <= ord(ch) <= 0x1F3FF):
            cur += ch
        else:
            if cur.strip():
                out.append(cur)
            cur = ch
    if cur.strip():
        out.append(cur)
    return out


# ─────────────────────────────────────────── captions (phrase cues)
# Korean phrases that must stay on one caption line: a number/determiner and
# the counter after it ("두 번", "한 마리", "3m 넘는" is fine to split).
_BEFORE_COUNTER = {"한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉", "열", "몇", "첫", "그", "이",
                   "저", "이런", "그런", "저런", "어떤", "무슨", "각", "매", "약", "총", "단", "딱", "무려", "안",
                   "못", "더", "덜", "꽤", "너무", "제일", "가장", "아주", "진짜", "또", "다", "온", "새", "옛", "헌"}
_COUNTERS = ("번", "명", "개", "마리", "살", "원", "년", "개월", "가구", "짜리", "쯤", "정도", "킬로", "미터",
             "센티", "퍼센트", "층", "권", "장", "배", "대", "곳", "건", "차례", "시간", "분", "초")
# words that lean on the word before them ("적립해 줌", "삭제돼 버림", "조사 중이고")
_LEANS_BACK = ("줌", "줘", "준", "주고", "줬", "주는", "버림", "버려", "버렸", "버린", "두고", "둠", "뒀", "놓고",
               "놓음", "놨", "중", "대로", "수 ", "뿐", "만큼", "듯", "척", "채")
_PUNCT_END = (",", ".", "?", "!", "…", "·", ")", "\"", "'", "”", "’")


def _break_cost(a: str, b: str) -> float:
    """How bad it is to break a caption between word a and word b (0 = natural) - spelling only,
    used when Kiwi is missing. _pos_cost is the real rule."""
    if a.endswith(_PUNCT_END):
        return 0.0
    if a in _BEFORE_COUNTER or (a[-1:].isdigit() and not b[:1].isdigit()):
        return 100.0
    # "10만 / 원이냐", "몇천 / 원": a number ending in a unit still needs its counter
    if (any(c.isdigit() for c in a) or a in ("몇십", "몇백", "몇천", "몇만")) and a[-1:] in "십백천만억조" \
            and b.startswith(("원", "명", "개", "번", "살", "년", "분", "배")):
        return 100.0
    if any(c.isdigit() for c in a) and any(b.startswith(k) and len(b) - len(k) <= 1 for k in _COUNTERS):
        return 100.0
    if b.startswith(_LEANS_BACK) or b.rstrip(",.?!") in ("수", "것", "거", "데", "적", "때"):
        return 60.0
    if len(a) == 1 or len(b) == 1:
        return 30.0   # a lone one-syllable word left dangling reads as a typo
    return 10.0


# 2026-10-22 (사용자: "이상하게 줄바꿈"): the spelling rules above let through "불 / 꺼진 동물병원",
# "10만 / 원이냐", "메뉴 / 이름에만", "기사님 / 쪽에서", "돌려 / 본", "좋았다는 / 거임". Those are
# grammar, so the break is judged on Kiwi's part-of-speech tags of the two words around it.
_KIWI = None
_PUNCT_TAGS = {"SF", "SP", "SS", "SSO", "SSC", "SE", "SO", "SW"}
_NOUNISH = {"NNG", "NNP", "NNB", "NR", "NP", "SN", "SL", "SH", "XSN", "XR"}
_PARTICLES = {"JKS", "JKO", "JKB", "JX", "JKC", "JKV", "JKQ"}
_AUX = ("보", "주", "버리", "놓", "두", "있", "내", "가", "오", "대", "싶")
_TIME_END = {"때", "순간", "후", "뒤", "전", "중", "동안", "다음", "무렵", "날", "사이", "당시"}   # "고등학생 때 / ..." ends a clause


def _kiwi():
    global _KIWI
    if _KIWI is None:
        try:
            from kiwipiepy import Kiwi
            _KIWI = Kiwi()
            for w in ("좋아요", "썰가챠", "가챠냥"):   # the like button, not "좋다 + 어요"
                _KIWI.add_user_word(w, "NNP")
        except Exception as ex:   # caption breaks fall back to the spelling rules
            print(f"  kiwi unavailable ({ex}) - caption breaks use the spelling rules")
            _KIWI = False
    return _KIWI or None


def _word_tags(texts: list[str]):
    """Per word: ((first form, tag), (last form, tag)) ignoring punctuation; None without Kiwi."""
    import bisect
    k = _kiwi()
    if not k or not texts:
        return None
    starts, pos = [], 0
    for t in texts:
        starts.append(pos)
        pos += len(t) + 1
    morphs = [[] for _ in texts]
    for tok in k.tokenize(" ".join(texts)):
        tag = tok.tag.split("-")[0]   # VV-I (irregular) -> VV
        if tag not in _PUNCT_TAGS:
            morphs[bisect.bisect_right(starts, tok.start) - 1].append((tok.form, tag))
    return [(m[0], m[-1]) if m else (("", "SW"), ("", "SW")) for m in morphs]


def _pos_cost(a: str, b: str, ta, tb) -> float:
    """Break cost between words a and b from their tags (see _word_tags)."""
    (_, _), (al, alt) = ta
    (bf, bt), _ = tb
    if a.endswith(_PUNCT_END) or alt in ("EF", "ETN", "IC"):   # sentence end (음슴체 -음/-함) / "헐"
        return 0.0
    if alt == "MM" or (alt in ("SN", "NR") and bt in ("NNB", "NR", "SN", "NNG")):
        return 100.0                     # 한 / 사람, 10만 / 원
    if bt == "NNB":
        return 80.0                      # 기사님 / 쪽에서, 좋았다는 / 거임, 아기 / 때문에
    if alt in ("NNG", "NNB") and al in _TIME_END:
        return 6.0                       # 고등학생 때 / 여친한테, 좌회전하던 순간 / 벤치의
    if alt == "ETM":                     # 올라간 / 고기 양이 (a long clause may still break here),
        return 45.0 if bt in _NOUNISH else 20.0   # 닦은 / 젖은 상품을 (two modifiers) is milder
    if bt == "VX" or (alt == "EC" and al in ("어", "아", "여", "해", "고") and bf in _AUX):
        return 70.0                      # 돌려 / 본, 적립해 / 줌
    if alt == "MAG":
        return 70.0 if len(a) == 1 else 30.0   # 못 / 나오는, 진짜 / 주소로
    if alt in _NOUNISH and bt in _NOUNISH:
        return 55.0                      # 메뉴 / 이름, 남자 / 손님들
    if alt in _NOUNISH and bt in ("VV", "VA"):
        return 12.0                      # 닉네임 / 불러 주는 게 (particle dropped); 불 / 꺼진 gets +20 below
    if alt == "JKG":
        return 40.0                      # 남자의 / 소변
    if alt == "JC":
        return 15.0                      # 포크랑 / 숟가락
    if alt in ("JKS", "JKO"):
        return 8.0                       # BJ가 / ...  (a clause boundary reads better)
    if alt in _PARTICLES:
        return 5.0                       # 사장님은 / ..., 고깃집에서 / ...
    if alt == "EC":
        return 3.0                       # 갔더니 / ..., 끝내고 / ...
    if alt == "MAJ":
        return 8.0                       # 근데 / ...
    return 15.0


def _break_costs(words) -> list[float]:
    """costs[k] = how bad a break between words[k-1] and words[k] is (costs[0] unused)."""
    texts = [w.text for w in words]
    tags = _word_tags(texts)
    out = [0.0]
    for k in range(1, len(texts)):
        a, b = texts[k - 1], texts[k]
        c = _pos_cost(a, b, tags[k - 1], tags[k]) if tags else _break_cost(a, b)
        if tags and c >= 10 and (len(a) == 1 or len(b.rstrip(",.?!~")) == 1):
            c += 20.0   # a lone one-syllable word left dangling reads as a typo
        out.append(c)
    return out


def _cw(ch: str) -> float:
    """Width of one character in Hangul-syllable units, measured on Do Hyeon (2026-10-22):
    Hangul .77 em, digits/Latin .51, punctuation .34, space .30."""
    if ch.isascii():
        return 0.39 if ch == " " else 0.66 if ch.isalnum() else 0.44
    return 1.0


def _width(ws) -> float:
    return sum(_cw(c) for w in ws for c in w.text) + 0.39 * max(0, len(ws) - 1)


OVER = 1.5          # a line may run this far past line_chars (the box shrinks to fit) ...
OVER_COST = 15.0    # ... at this cost per unit, when that saves a bad break
BALANCE = 0.6       # cost per unit of length difference between the two lines of a cue


def _line_cost(ws, line_chars: int) -> float | None:
    over = _width(ws) - line_chars
    return 0.0 if over <= 0 else (over * OVER_COST if over <= OVER else None)


def _best_lines(ws, line_chars: int, max_lines: int = 2, costs=None, base: int = 0):
    """Split one cue into 1-2 lines at the most natural point; None if it cannot fit.
    costs/base: break costs of the whole sentence and where ws starts in it."""
    one = _line_cost(ws, line_chars)
    best = (one, [ws]) if one is not None else None
    if max_lines < 2 or (one == 0.0):
        return best
    for k in range(1, len(ws)):
        a, b = ws[:k], ws[k:]
        ca, cb = _line_cost(a, line_chars), _line_cost(b, line_chars)
        if ca is None or cb is None:
            continue
        brk = costs[base + k] if costs else _break_cost(a[-1].text, b[0].text)
        c = brk * 0.6 + abs(_width(a) - _width(b)) * BALANCE + ca + cb
        if _width(b) < 0.42 * _width(a) or _width(a) < 0.42 * _width(b):   # '... 싹 들고 / 나감.' (2026-10-25)
            c += 40.0
        if best is None or c < best[0]:
            best = (c, [a, b])
    return best


def _phrase_cues(words, line_chars: int, max_words: int, max_lines: int = 2):
    """Split one sentence into caption cues (each 1-2 lines) at natural breaks.
    Dynamic programming over cue boundaries: break costs + a small per-cue cost."""
    n = len(words)
    costs = _break_costs(words)
    INF = float("inf")
    dp = [(INF, None, None)] * (n + 1)
    dp[0] = (0.0, None, None)
    for j in range(1, n + 1):
        for i in range(max(0, j - max_words), j):
            if dp[i][0] == INF:
                continue
            fit = _best_lines(words[i:j], line_chars, max_lines, costs, i)
            if fit is None:
                if j - i == 1:          # a single word longer than the line - show it anyway
                    fit = (50.0, [words[i:j]])
                else:
                    continue
            edge = costs[i] if i else 0.0
            w = _width(words[i:j])      # no lone "자," / "근데" / "없이 나감." cue
            short = 0.0 if j - i == n else 25.0 if w <= 5 else 10.0 if w <= 7 else 0.0
            c = dp[i][0] + edge + fit[0] + short + 8.0
            if c < dp[j][0]:
                dp[j] = (c, i, fit[1])
    out, j = [], n
    while j > 0:
        _, i, lines = dp[j]
        out.append(lines)
        j = i
    return out[::-1]


def bad_breaks(cues, words, limit: float = 50.0) -> list[str]:
    """Caption breaks (between cues or lines) that still cost >= limit - for the QA report."""
    out = []
    for n, seg in enumerate(words):
        costs = _break_costs(seg)
        cut = {}
        k = 0
        for c in (c for c in cues if c.get("seg") == n):
            for li, ln in enumerate(c["lines"]):
                k += len(ln)
                cut[k] = "/" if li < len(c["lines"]) - 1 else "|"
        for k, mark in cut.items():
            if 0 < k < len(seg) and costs[k] >= limit:
                out.append(f"{seg[k - 1].text} {mark} {seg[k].text} ({costs[k]:.0f})")
    return out


# a shouted line is cut into short one-line bursts and drawn huge (@dolongcha: "너 한 번만 더 울어" = one
# line, 87 px glyphs, 806 px wide); the closing reaction gets short big lines too
CUE_SHAPE = {"shout": (9, 4, 1), "react": (12, 6, 2)}   # line_chars, max_words, max_lines


def caption_cues(words, line_chars: int = 11, max_words: int = 6, max_lines: int = 2, styles=None) -> list[dict]:
    """[{s, e, lines:[[(text, start, end), ...], ...]}] - at most 2 lines per cue,
    broken at punctuation and never between a number/determiner and its counter.
    styles: each sentence's cap (shout/react cues are cut shorter - CUE_SHAPE)."""
    cues = []
    for n, seg in enumerate(words):
        shape = CUE_SHAPE.get((styles or [])[n] if n < len(styles or []) else None, (line_chars, max_words, max_lines))
        for lines in _phrase_cues(seg, *shape):
            cues.append({"s": lines[0][0].start, "e": lines[-1][-1].end, "seg": n,
                         "lines": [[(w.text, round(w.start, 3), round(w.end, 3)) for w in ln] for ln in lines]})
    # hold each phrase until the next one starts (no flicker between words)
    for a, b in zip(cues, cues[1:]):
        a["e"] = max(a["e"], b["s"])
    return cues


# ─────────────────────────────────────────── HTML
CSS = """
@font-face { font-family: BH; src: url('FONT'); }
@font-face { font-family: CAP; src: url('CAPFONT'); }
* { margin:0; padding:0; box-sizing:border-box; }
html, body { width:1080px; height:1920px; background:#000; overflow:hidden; }
body { font-family: BH, 'Malgun Gothic', 'Noto Sans CJK KR', sans-serif; color:#fff; }
#title { position:absolute; top:150px; left:30px; right:30px; height:310px; display:flex;
  flex-direction:column; justify-content:center; align-items:center; text-align:center;
  line-height:1.18; letter-spacing:-1px; }
#title div { white-space:nowrap; }
#title .t2 { color:#FFE14D; }
#panel { position:absolute; top:470px; left:0; width:1080px; height:960px; overflow:hidden; background:#fff; }
#cam { position:absolute; inset:0; transform-origin:540px 430px; }
.sc { position:absolute; inset:0; visibility:hidden; }
.it { position:absolute; left:0; top:0; will-change:transform,opacity; }
.it img { width:100%; height:100%; object-fit:contain; display:block; }
.emo { font-family:'Segoe UI Emoji','Noto Color Emoji','Apple Color Emoji',sans-serif; line-height:1;
  display:flex; align-items:center; justify-content:center; }
.tx { white-space:nowrap; text-align:center; line-height:1.1; }
.tx.big { color:#111; background:#FFE14D; padding:10px 34px 4px; border-radius:18px; font-size:150px;
  box-shadow:0 10px 0 rgba(0,0,0,.18); }
.tx.label { color:#111; font-size:84px; -webkit-text-stroke:0; text-shadow:
  -5px -5px 0 #fff, 5px -5px 0 #fff, -5px 5px 0 #fff, 5px 5px 0 #fff, 0 6px 0 #fff, 0 -6px 0 #fff, 6px 0 0 #fff, -6px 0 0 #fff; }
.tx.small { color:#222; font-size:52px; text-shadow:   /* white rim: small words often land on a picture */
  -4px -4px 0 #fff, 4px -4px 0 #fff, -4px 4px 0 #fff, 4px 4px 0 #fff, 0 5px 0 #fff, 0 -5px 0 #fff, 5px 0 0 #fff, -5px 0 0 #fff; }
.tx.red { color:#e01e1e; font-size:120px; text-shadow:0 6px 0 rgba(0,0,0,.15); }
.tx.stamp { color:#e01e1e; border:14px solid #e01e1e; border-radius:24px; padding:8px 40px 0; font-size:150px; }
.tx.bubble { color:#111; background:#fff; border:7px solid #111; border-radius:46px; padding:20px 40px 12px;
  font-size:72px; box-shadow:0 8px 0 rgba(0,0,0,.15); }
.tx.row { color:#111; background:#fff; border:6px solid #111; border-radius:20px; padding:16px 32px 8px;
  font-size:64px; text-align:left; }
/* opening 'community post' card (@dolongcha style): board line, post title, writer line */
.tx.post { color:#111; background:#fff; text-align:left; white-space:normal; padding:0 40px;
  font-family:'Noto Sans CJK KR','Malgun Gothic',sans-serif; font-weight:500; flex-direction:column;
  align-items:flex-start !important; justify-content:center; }
.post .board { color:#19b35b; font-size:40px; font-weight:700; margin-bottom:38px; }
.post .ttl { line-height:1.3; letter-spacing:-1px; white-space:pre; }   /* only the script's own 
 breaks */
.post .meta { display:flex; align-items:center; gap:18px; margin-top:44px; color:#999; font-size:34px; }
.post .meta b { color:#333; font-weight:700; }
.post .ava { width:70px; height:70px; border-radius:50%; background:#e6e6e6; }
#credit { display:none; position:absolute; top:14px; left:20px; right:20px; font-family:'Malgun Gothic','Noto Sans CJK KR',sans-serif;
  font-weight:700; font-size:24px; color:rgba(0,0,0,.42); white-space:nowrap; overflow:hidden; z-index:5; }
#credit.dark { color:rgba(255,255,255,.55); }
/* stock footage behind a scene's items, swapped frame by frame; '자료화면' so it never passes as the real event */
.bgv { position:absolute; left:-30px; top:-30px; width:1140px; height:1020px; object-fit:cover; z-index:0; }   /* wider than the panel like .pbg: the pan must not show the panel behind it */
#tag { visibility:hidden; position:absolute; right:18px; top:16px; z-index:4; font-family:'Noto Sans CJK KR','Malgun Gothic',sans-serif;
  font-weight:700; font-size:30px; color:#fff; background:rgba(0,0,0,.5); padding:4px 14px; border-radius:8px; }
/* captions like @dolongcha (2026-10-08): up to 2 big lines in a see-through grey box laid over the
   bottom of the picture, and the colour tells what the line is - narration white, the key action red,
   someone's reported words yellow, a shouted line big yellow-orange, a sweet/sly line pink neon,
   the closing reaction white with a black rim */
#cap { position:absolute; left:0; right:0; top:1430px; height:0; z-index:9; }
#cap .box { position:absolute; left:50%; bottom:28px; transform:translateX(-50%); transform-origin:50% 100%;
  background:rgba(40,40,40,.8); padding:8px 24px 0; border-radius:4px; text-align:center; color:#fff;
  font-family:CAP, BH, 'Malgun Gothic', sans-serif; font-size:90px; line-height:1.14; white-space:nowrap;
  -webkit-text-stroke:2px currentColor; }   /* Do Hyeon is lighter than the reference's caption face */
/* karaoke: the boxed lines start white and each word takes the line's colour as it is read -
   yellow for narration and quotes, red for the key action (restored 2026-10-09) */
#cap .box .w.on { color:#FFE14D; }
#cap .box.hit .w.on { color:#FF7B6E; }
#cap .box.shout, #cap .box.sweet, #cap .box.react { background:none; padding:0 16px; -webkit-text-stroke:0; }
#cap .ol { position:absolute; inset:0; padding:inherit; z-index:0; }
#cap .fg { position:relative; z-index:1; }
#cap .box.shout { font-family:BH, sans-serif; font-size:146px; line-height:1.1; }
#cap .shout .ol { color:#4a1800; -webkit-text-stroke:32px #4a1800; text-shadow:0 12px 0 rgba(0,0,0,.35); }
#cap .shout .fg .ln { background:linear-gradient(180deg,#FFF7A8 0%,#FFD43B 48%,#FF8F1F 100%);
  -webkit-background-clip:text; background-clip:text; color:transparent; }
#cap .box.sweet { font-size:84px; }
#cap .sweet .ol { color:#fff; -webkit-text-stroke:14px #fff; filter:drop-shadow(0 0 10px #ff5fd6) drop-shadow(0 0 22px #ff5fd6); }
#cap .sweet .fg { color:#F23BC4; }
#cap .box.react { font-family:BH, sans-serif; font-size:108px; }
#cap .react .ol { color:#111; -webkit-text-stroke:24px #111; }
#cap .react .fg { color:#fff; }
/* @통찰맨 (2026-10-12): a place photo behind the scene - inside .sc so it zooms and slides with it */
.pbg { position:absolute; left:-30px; top:-30px; width:1140px; height:1020px; background-size:cover;
  background-position:center; z-index:0; }
.pbg.gray { filter:grayscale(1) brightness(.72); }
.on-place img { filter:drop-shadow(0 10px 18px rgba(0,0,0,.35)); }
/* story props: a paper document, a phone with text bubbles, a price tag, a warning sign */
.doc { background:#fff; color:#111; border-radius:6px; padding:46px 54px 0; box-shadow:0 18px 40px rgba(0,0,0,.35);
  font-family:'Noto Sans CJK KR','Malgun Gothic',sans-serif; font-weight:700; display:flex; flex-direction:column;
  align-items:center; clip-path:polygon(0 0,100% 0,100% calc(100% - 70px),calc(100% - 70px) 100%,0 100%); }
.doc .dt { font-family:BH, sans-serif; font-weight:400; font-size:120px; letter-spacing:4px; margin-bottom:26px;
  white-space:nowrap; }   /* '사건반장 제보' wrapped to '제 / 보' (2026-10-21) - fitText shrinks it instead */
.doc .dl { font-size:56px; line-height:1.55; position:relative; white-space:nowrap; }
.doc .mk { position:absolute; left:-30px; top:-14px; width:calc(100% + 60px); height:calc(100% + 28px); overflow:visible; }
.doc .mk ellipse { fill:none; stroke:#e01e1e; stroke-width:9; stroke-linecap:round; }
.doc .fold { position:absolute; right:0; bottom:0; width:70px; height:70px;
  background:linear-gradient(135deg,#d9d9d9 0%,#f4f4f4 50%,transparent 50%); }
.sms { background:#111; border-radius:64px; padding:26px; box-shadow:0 18px 40px rgba(0,0,0,.4); }
.sms .scr { width:100%; height:100%; background:#1c1c1e; border-radius:44px; padding:38px 30px; display:flex; flex-direction:column;
  font-family:'Noto Sans CJK KR','Malgun Gothic',sans-serif; color:#fff; }
.sms .hd { text-align:center; font-size:36px; color:#aaa; margin-bottom:8px; }
.sms .who { text-align:center; font-size:54px; font-weight:700; margin-bottom:34px; }
.sms .bb { align-self:flex-start; background:#3a3a3c; border-radius:30px; padding:22px 32px; font-size:62px; line-height:1.35;
  margin-bottom:18px; max-width:100%; white-space:nowrap; }
.price { background:#fff; border-radius:22px; border:8px solid #111; box-shadow:0 16px 36px rgba(0,0,0,.35); color:#111;
  display:flex; flex-direction:column; align-items:center; justify-content:center; font-family:BH, sans-serif; font-weight:400; }
.price > div { white-space:nowrap; }
.price .pl { font-size:76px; margin-bottom:10px; }
.price .po { font-size:70px; color:#888; text-decoration:line-through; text-decoration-color:#e01e1e; text-decoration-thickness:8px; }
.price .pn { font-size:130px; color:#e01e1e; line-height:1.1; }
.warn .tri { position:absolute; inset:0; background:#111; clip-path:polygon(50% 0,100% 92%,0 92%); }
.warn .tri2 { position:absolute; inset:0; background:#FFD400; clip-path:polygon(50% 9%,93.5% 88%,6.5% 88%); }
.warn .ex { position:absolute; left:0; right:0; top:30%; text-align:center; font-family:BH, sans-serif; color:#111; }
/* white flash for a reveal cut, and the sparkle stars of fx 'sparkle' */
#flash { position:absolute; inset:0; background:#fff; opacity:0; z-index:8; pointer-events:none; }
.spk { position:absolute; width:96px; height:96px; margin:-48px 0 0 -48px; background:#FFF6B0; opacity:0;
  clip-path:polygon(50% 0,61% 39%,100% 50%,61% 61%,50% 100%,39% 61%,0 50%,39% 39%);
  filter:drop-shadow(0 0 10px #FFD400); }
.cat { overflow:visible; display:block; }
.post .ava.cat { background:none; border-radius:0; }
"""

# The channel cat 가챠냥 (post-card avatar): round face, big shiny eyes. 2026-10-17 the first version was
# a heart with ears and the user found it creepy.
def cat_svg(cls: str = "cat") -> str:
    fur, line, inner = "#FFF6E6", "#4a3426", "#ffb3c1"
    return (f'<svg class="{cls}" viewBox="-6 2 112 96">'
            f'<path d="M12 44 L14 6 Q15 1 20 4 L46 20 Z" fill="{fur}" stroke="{line}" stroke-width="5" stroke-linejoin="round"/>'
            f'<path d="M88 44 L86 6 Q85 1 80 4 L54 20 Z" fill="{fur}" stroke="{line}" stroke-width="5" stroke-linejoin="round"/>'
            f'<path d="M19 30 L20 13 L34 22 Z" fill="{inner}"/><path d="M81 30 L80 13 L66 22 Z" fill="{inner}"/>'
            f'<path d="M50 14 C79 14 96 33 96 57 C96 80 76 94 50 94 C24 94 4 80 4 57 C4 33 21 14 50 14 Z" fill="{fur}" stroke="{line}" stroke-width="5"/>'
            f'<ellipse cx="33" cy="55" rx="7" ry="8.5" fill="{line}"/><ellipse cx="67" cy="55" rx="7" ry="8.5" fill="{line}"/>'
            '<circle cx="30.5" cy="51.5" r="2.8" fill="#fff"/><circle cx="64.5" cy="51.5" r="2.8" fill="#fff"/>'
            '<ellipse cx="21" cy="67" rx="7" ry="4.2" fill="#ff9fb2" opacity=".85"/><ellipse cx="79" cy="67" rx="7" ry="4.2" fill="#ff9fb2" opacity=".85"/>'
            '<path d="M46.5 63 Q50 61.5 53.5 63 Q50 67.5 46.5 63 Z" fill="#ff7d96"/>'
            f'<path d="M43 69 Q46.5 73 50 69 Q53.5 73 57 69" fill="none" stroke="{line}" stroke-width="3" stroke-linecap="round"/></svg>')


# YouTube's topic like animations: on a matching video the like button itself turns into a topic icon
# (2025-10 long videos, 2026 the Shorts heart; our own dog short turned into a paw - user, 2026-10-17).
# The video only says so: the renderer appends this line as the last sentence when the script sets
# "like_egg" and config like_cta.eggs allows it (사용자: "읽어 주는 게 더 좋지 않나").
# Shapes as reported for the 2025-10 long-video set (Android Police, 9to5Google, GadgetBond - "보도 기준",
# 사용자 2026-10-17); dog, cat and car checked on Shorts by the user (2026-10-17).
# The button follows what is ON SCREEN when it is pressed, not the whole video (사용자 2026-10-17, 10/10 dog
# short: heart over the court scene stayed a heart, over the dog drawing it became a paw). So the last line
# shows a big いらすとや drawing of the thing ("q") the whole time it is spoken.
EGGS = {
    "dog": {"shape": "강아지 발바닥", "icon": "🐾", "q": ["犬", "子犬"]},
    "cat": {"shape": "고양이", "icon": "🐱", "q": ["三毛猫", "猫の親子"]},
    "food": {"shape": "포크랑 숟가락", "icon": "🥄", "q": ["オムライス", "ハンバーグ", "ラーメン"]},
    "car": {"shape": "연기 나는 타이어", "icon": "🛞", "q": ["乗用車", "軽自動車"]},
    "learning": {"shape": "반짝이는 전구", "icon": "💡", "q": ["英語を勉強する女の子", "教科書を一緒に読む学生"]},
    "music": {"shape": "춤추는 음표", "icon": "🎵", "q": ["アコースティックギター", "エレキギター"]},
    "travel": {"shape": "비행기", "icon": "✈️", "q": ["着陸した飛行機", "飛行機のキャラクター"]},
    "comedy": {"shape": "웃는 얼굴", "icon": "😂", "q": ["漫才", "お笑い芸人"]},
    "horror": {"shape": "놀란 얼굴", "icon": "😱", "q": ["ハロウィンのイラスト「おばけ」", "おばけの仮装"]},
    "soccer": {"shape": "축구공", "icon": "⚽", "q": ["サッカーボール", "サッカー"]},
    "baseball": {"shape": "야구공", "icon": "⚾", "q": ["ボール 野球 グローブ", "ボール 野球"]},
    "basketball": {"shape": "농구공", "icon": "🏀", "q": ["バスケットボールのイラスト", "バスケットボール"]},
}


def egg_parts(egg) -> tuple[str | None, list]:
    """like_egg is "dog" or {"topic": "food", "q": ["フライドチキン"]} (the story's own thing)."""
    if isinstance(egg, dict):
        q = egg.get("q") or []
        return egg.get("topic"), ([q] if isinstance(q, str) else list(q))
    return egg, []


def egg_segment(egg: str, q: list | None = None) -> dict:
    """The spoken easter-egg line over a big drawing of the thing, heart -> icon along the top."""
    e = EGGS[egg]
    # "지금": the button only turns while the drawing is on screen (사용자: "누르는 타이밍도 알려줘야")
    say = f"지금 좋아요 누르면 좋아요가 {e['shape']}{'으로' if (ord(e['shape'][-1]) - 0xAC00) % 28 not in (0, 8) else '로'} 변해요"
    return {"text": say + "~", "say": say, "sfx": "whoosh", "cap": "sweet", "hold": 2.0,
            "tone": "친구한테 비밀 알려 주듯 신나게, 끝을 살짝 올려서",
            "visual": {"bg": "white", "items": [
                {"type": "illust", "q": list(q or []) + e["q"], "pos": "center", "size": "xl", "at": 0.0, "fx": "pop"},
                {"type": "emoji", "text": "❤️", "pos": "top-left", "size": "s", "at": 0.0, "fx": "pop", "fixed": True},
                {"type": "emoji", "text": "➡️", "pos": "top", "size": "s", "at": 0.3, "fx": "slide-left", "fixed": True},
                {"type": "emoji", "text": e["icon"], "pos": "top-right", "size": "s", "at": 0.5, "fx": "sparkle", "fixed": True}]}}


JS = r"""
const C = x => x < 0 ? 0 : x > 1 ? 1 : x;
const eo = x => 1 - Math.pow(1 - C(x), 3);
const sm = x => { x = C(x); return x * x * (3 - 2 * x); };
const KB_Z = .07, KB_PAN = 36, DRIFT = 44;   // per scene: 7 % zoom, 36 px pan, a lone picture drifts 44 px more
const eb = x => { x = C(x); const a = 1.7, b = a + 1; return 1 + b * Math.pow(x - 1, 3) + a * Math.pow(x - 1, 2); };
const bounce = x => { x = C(x); const n = 7.5625, d = 2.75;
  if (x < 1/d) return n*x*x; if (x < 2/d) return n*(x-=1.5/d)*x+.75; if (x < 2.5/d) return n*(x-=2.25/d)*x+.9375; return n*(x-=2.625/d)*x+.984375; };
const D = window.DATA;
const scenes = [...document.querySelectorAll('.sc')];
const cam = document.getElementById('cam');
const panel = document.getElementById('panel');
const credit = document.getElementById('credit');
const tagEl = document.getElementById('tag');   // on the panel, not in the scene: the zoom and pan cut its right edge off
const capEl = document.getElementById('cap');
const flashEl = document.getElementById('flash');
let lastCue = -2;

function fmtNum(v, dec) { const s = v.toFixed(dec); const [a, b] = s.split('.');
  return a.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + (b ? '.' + b : ''); }

function item(el, d, t, s) {
  // items that open the scene start 0.14 s before the cut, so the cut lands on them mid-pop
  const t0 = s.start + d.at * (s.end - s.start) - D.lead - (d.at < 0.05 ? 0.14 : 0);
  const p = (t - t0) / 0.42, life = t - t0;
  let x = d.x, y = d.y, sc = 1, rot = d.rot || 0, op = 1;
  el._life = life;
  if (p <= 0) { el.style.opacity = 0; return; }
  switch (d.fx) {
    case 'pop': sc = .35 + .65 * eb(p); op = C(p * 3); break;
    case 'drop': y = d.y - 420 * (1 - bounce(p * .8)); op = C(p * 4); break;
    case 'slide-left': x = d.x + 700 * (1 - eo(p)); op = C(p * 3); break;
    case 'slide-right': x = d.x - 700 * (1 - eo(p)); op = C(p * 3); break;
    case 'zoom': sc = .15 + .85 * eo(p); op = C(p * 2); break;
    case 'fade': op = eo(p); break;
    case 'shake': sc = .35 + .65 * eb(p); op = C(p * 3); x += Math.sin(life * 55) * 18 * Math.max(0, 1 - life / .5); break;
    case 'stamp': sc = 2.6 - 1.6 * eo(p * 1.4); op = C(p * 4); rot = d.rot || -9; break;
    case 'run-left': x = d.x + 260 - 520 * C(life / Math.max(.8, s.end - t0)); op = C(p * 3); y += Math.abs(Math.sin(life * 9)) * -14; break;
    case 'run-right': x = d.x - 260 + 520 * C(life / Math.max(.8, s.end - t0)); op = C(p * 3); y += Math.abs(Math.sin(life * 9)) * -14; break;
    case 'sparkle': sc = .8 + .2 * eo(p); op = eo(p * 1.3); break;
    default: sc = .35 + .65 * eb(p); op = C(p * 3);
  }
  if (d.fx === 'sparkle') {   // stars twinkle around the picture for ~1.6 s, then fade out
    const stars = el.querySelectorAll('.spk'), fade = C(1 - (life - 1.2) / .5);
    stars.forEach((st, m) => { const ph = life * 7 + m * 1.9, a = Math.abs(Math.sin(ph));
      st.style.opacity = (C(life * 4) * fade * (.25 + .75 * a)).toFixed(3);
      st.style.transform = `scale(${(.35 + .85 * a).toFixed(3)}) rotate(${(life * 60 + m * 40) % 360}deg)`; });
  }
  const mk = d.type === 'doc' ? el.querySelector('.mk ellipse') : null;
  if (mk) mk.style.strokeDashoffset = (1 - eo((life - .55) / .45)).toFixed(3);   // red circle drawn after the paper lands
  // idle life: illustrations breathe so nothing on screen is ever frozen
  if (d.type === 'illust' || d.type === 'emoji') { y += Math.sin(life * 2.4 + d.seed) * 6; sc *= 1 + Math.sin(life * 1.7 + d.seed) * .012; }
  if (d.drift) x += d.drift * DRIFT * (sm((t - s.start) / Math.max(1, s.end - s.start)) - .5);   // walks across, ahead of the pan
  el.style.opacity = op;
  el.style.transform = `translate(${x - d.w / 2}px, ${y - d.h / 2}px) scale(${sc}) rotate(${rot}deg)`;
  if (d.num) {   // count-up
    const k = eo((t - t0) / .7);
    el.textContent = d.num.pre + fmtNum(d.num.v * k, d.num.dec) + d.num.post;
  }
  if (d.type === 'crowd') {
    const kids = el.children, n = kids.length;
    for (let i = 0; i < n; i++) { const q = (life - i * .05) / .25; kids[i].style.opacity = C(q * 2);
      kids[i].style.transform = `scale(${.3 + .7 * eb(q)})`; }
  }
}

const TR = .24;   // whoosh transition length
const OUTLINED = new Set(['shout', 'sweet', 'react']);   // drawn as a rim layer + a fill layer, no box
const CAP_MAX_W = 880;   // centred caption box ends at x 980 - right of that the like/comment buttons sit (phone)

window.render = function (t) {
  let shake = 0, flash = 0;
  const waits = [];
  scenes.forEach((el, i) => {
    const s = D.scenes[i], nx = D.scenes[i + 1];
    const t0 = s.start - D.lead, age = t - t0;
    const on = t >= t0 && (!nx || t < nx.start - D.lead);
    // a 'whoosh' cut keeps the old scene on screen for TR s, sliding out blurred under the new one
    const out = !on && nx && nx.tr === 'whoosh' && t >= nx.start - D.lead && t < nx.start - D.lead + TR;
    el.style.visibility = on || out ? 'visible' : 'hidden';
    if (!on && !out) return;
    const prog = C((t - s.start) / Math.max(1, s.end - s.start));
    let z = 1.05 - .05 * eo(age / .16) + .03 * prog, tx = 0, px = 0, blur = 0, op = 1, ox = 540, oy = 430;
    if (s.kb && !s.cam) {   // Ken Burns: push in after the landing (or pull out from 1.07) while panning
      const k = sm(prog);
      z = s.kb > 0 ? (1.05 - .05 * eo(age / .16)) + KB_Z * k : 1 + KB_Z * (1 - k);
      px = s.pan * KB_PAN * (k - .5);
    }
    if (s.cam === 'punch') { z = 1 + .3 * eo(age / .18); ox = s.focus[0]; oy = s.focus[1];
      if (on && age < .35) shake = Math.max(shake, .7 * (1 - age / .35)); }
    else if (s.cam === 'push') z = 1 + .16 * prog * prog * (3 - 2 * prog);
    else if (s.cam === 'pull') z = 1.2 - .2 * eo(age / Math.max(.8, s.end - t0));
    else if (s.cam === 'detail') { z = 1 + ((s.zmax || 1.3) - 1) * sm((age - .9) / 1.1); ox = s.focus[0]; oy = s.focus[1]; }   // after the circle is drawn
    if (on && s.tr === 'whoosh' && age < TR) { const k = age / TR; tx = 640 * (1 - eo(k)); blur = 18 * (1 - k); }
    if (on && s.tr === 'flash' && age < .26) flash = 1 - age / .26;
    if (out) { const k = (t - (nx.start - D.lead)) / TR; tx = -640 * eo(k); blur = 18 * k; op = 1 - k; }
    el.style.transform = `translateX(${(tx + px).toFixed(1)}px) scale(${z.toFixed(4)})`;
    const pb = s.place && el.querySelector('.pbg');   // parallax: the room slides half as far as the people in it
    if (pb) pb.style.transform = px ? `translateX(${(-.5 * px).toFixed(1)}px)` : '';
    el.style.transformOrigin = `${ox}px ${oy}px`;
    el.style.filter = blur > .3 ? `blur(${blur.toFixed(1)}px)` : '';
    el.style.opacity = op;
    el.style.zIndex = out ? 0 : 1;
    if (out) { s.items.forEach((d, j) => item(el.children[j], d, t, s)); return; }
    panel.style.background = s.place ? '#000' : s.bg;
    credit.className = s.dark ? 'dark' : '';
    tagEl.textContent = s.clip ? s.clip.tag : '';
    tagEl.style.visibility = s.clip ? 'visible' : 'hidden';
    if (s.clip) {   // stock clip: next frame (loops if the sentence outlasts the clip)
      const k = Math.floor(Math.max(0, t - (s.start - D.lead)) * D.fps) % s.clip.n + 1;
      const img = el.querySelector('.bgv');
      if (img.dataset.k != k) { img.dataset.k = k; img.src = s.clip.base + String(k).padStart(4, '0') + '.jpg';
        waits.push(img.decode().catch(() => {})); }
    }
    s.items.forEach((d, j) => item(el.children[j], d, t, s));
    if (s.shake) { const k = t - s.start + D.lead; if (k >= 0 && k < .38) shake = (1 - k / .38); }
    s.items.forEach(d => { if (d.fx === 'stamp') { const k = t - (s.start + d.at * (s.end - s.start) - D.lead) - .2;
      if (k >= 0 && k < .3) shake = Math.max(shake, 1 - k / .3); } });
  });
  cam.style.transform = shake ? `translate(${Math.sin(t * 90) * 16 * shake}px, ${Math.cos(t * 75) * 12 * shake}px)` : '';
  flashEl.style.opacity = flash.toFixed(3);
  // captions: boxed lines light up word by word (karaoke); outlined ones land whole
  let k = -1;
  for (let i = 0; i < D.caps.length; i++) if (t >= D.caps[i].s - .05 && t < D.caps[i].e) { k = i; break; }
  if (k !== lastCue) {
    capEl.innerHTML = '';
    if (k >= 0) {
      const c = D.caps[k], st = c.st || 'narr';
      const word = OUTLINED.has(st) ? w => w[0] : w => `<span class="w">${w[0]}</span>`;
      const lines = c.lines.map(ln => '<div class="ln">' + ln.map(word).join(' ') + '</div>').join('');
      capEl.innerHTML = `<div class="box ${st}">` + (OUTLINED.has(st) ? `<div class="ol">${lines}</div><div class="fg">${lines}</div>` : lines) + '</div>';
      const box = capEl.firstChild;
      box.dataset.fit = Math.min(1, CAP_MAX_W / box.offsetWidth);   // never under the like/comment rail
    }
    lastCue = k;
  }
  if (k >= 0) {
    const c = D.caps[k], box = capEl.firstChild, fit = +box.dataset.fit, a = t - c.s + .05;
    let sc = .92 + .08 * eo(a / .14), dx = 0, dy = 0, op = 1;
    if (c.st === 'shout') { sc = 1.5 - .5 * eb(a / .2); const q = Math.max(0, 1 - a / .35);
      dx = Math.sin(t * 80) * 12 * q; dy = Math.cos(t * 67) * 7 * q; }
    else if (c.st === 'sweet') { sc = .9 + .1 * eo(a / .3); op = C(a / .2); dy = Math.sin(a * 3.2) * 5; }
    if (!OUTLINED.has(c.st || 'narr')) { const ws = box.querySelectorAll('.w'); let n = 0;
      c.lines.forEach(ln => ln.forEach(w => { ws[n++].classList.toggle('on', t >= w[1] - .03); })); }
    box.style.opacity = op;
    box.style.transform = `translate(calc(-50% + ${dx.toFixed(1)}px), ${dy.toFixed(1)}px) scale(${(sc * fit).toFixed(4)})`;
  }
  return Promise.all(waits);   // capture waits until the clip frame is decoded
};
// ── text fitting (2026-10-22, 사용자: "이상하게 줄바꿈하거나 짤리는 부분"): Python only guesses widths from
// character counts, so a doc title like '사건반장 제보' wrapped to '제 / 보' and pushed the paper's last line
// under the caption box. Every fixed word box is shrunk here, with the real fonts, until its words fit.
const PARENT_FIT = '#title > div, .doc .dt, .doc .dl, .price > div, .post .ttl';   // shrink-wrapped lines in a column
const SELF_FIT = '.it.tx:not(.post), .sms .bb';                                    // words inside a sized box
function room(el) {   // free width (px) around the words; < 0 = they overflow
  if (el.matches(PARENT_FIT)) {
    const p = el.parentElement, cs = getComputedStyle(p);
    return p.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) - el.offsetWidth
      - (el.matches('.price > div') ? 40 : 0);
  }
  return el.clientWidth - el.scrollWidth;
}
function shrink(el, target, fits) {
  let fs = parseFloat(getComputedStyle(target).fontSize), n = 0;
  while (!fits() && fs > 16 && n++ < 80) { fs *= .97; target.style.fontSize = fs.toFixed(1) + 'px'; }
}
function fitText() {
  const title = document.getElementById('title'), lines = [...title.children];
  shrink(lines[0], title, () => lines.every(el => room(el) >= 0));   // both title lines keep one size
  document.querySelectorAll(PARENT_FIT + ', ' + SELF_FIT).forEach(el => {
    if (!el.matches('#title > div')) shrink(el, el, () => room(el) >= 0);
  });
}

// ── QA: what a phone viewer would see cut, covered or overflowing at time t, measured on the page.
// capture() calls it at every caption's middle and just before every cut; run.py keeps a video
// with problems off the public schedule.
const RAIL_X = 980;
const TEXT_SEL = '.it.tx:not(.post), .doc .dt, .doc .dl, .sms .bb, .price > div, .post .ttl';
function lineCount(el) {   // rendered lines of the element's own text (a wrapped '제 / 보' gives 2)
  const tops = [], w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  for (let n = w.nextNode(); n; n = w.nextNode()) {
    const r = document.createRange(); r.selectNodeContents(n);
    for (const q of r.getClientRects()) if (q.width > 1) tops.push(q.top);
  }
  tops.sort((a, b) => a - b);
  const gap = .5 * parseFloat(getComputedStyle(el).fontSize);
  return tops.filter((y, i) => i === 0 || y - tops[i - 1] > gap).length;
}
function bottomIn(el, card) {   // el's bottom edge in the card's own (untransformed) coordinates
  let top = 0;
  for (let n = el; n && n !== card; n = n.offsetParent) top += n.offsetTop;
  return top + el.offsetHeight;
}
function opacityOf(el) { let o = 1; for (let e = el; e && e !== document.body; e = e.parentElement) o *= +getComputedStyle(e).opacity; return o; }
// how far the words' corners reach into the red ellipse (box left/top/width/height in the line's own px):
// > 1 = the stroke (9 px, centred on the path) runs through the ink. Glyph ink is ~.84 em tall.
function markK(ln, l, t, w, h, fs) {
  const mk = ln.querySelector('.mk'), el = mk && mk.querySelector('ellipse'), vb = mk && mk.viewBox.baseVal;
  const sx = el ? w / vb.width : 1, sy = el ? h / vb.height : 1;
  const rx = (el ? el.rx.baseVal.value * sx : w / 2) - 4.5, ry = (el ? el.ry.baseVal.value * sy : h / 2) - 4.5;   // stroke's inner edge
  const cx = l + (el ? el.cx.baseVal.value * sx : w / 2), cy = t + (el ? el.cy.baseVal.value * sy : h / 2);
  const ex = Math.abs(cx - ln.offsetWidth / 2) + ln.offsetWidth / 2, ey = Math.abs(cy - ln.offsetHeight / 2) + .45 * fs;
  return (ex / rx) ** 2 + (ey / ry) ** 2;
}
// 2026-10-25 (사용자: "동그라미 치는 부분이 이상하게 짤리거나"): the ring was the line box + 30 px, so a wide line's
// ends ran through the stroke, and anything past the paper was clipped by its folded-corner clip-path. Size the
// ellipse to really contain the words, inside the paper's 54 px side padding; shrink the line if it cannot.
function fitMarks() {
  // Python sizes a paper's lines from character counts, which runs small on lines with digits and spaces
  // ('04:39 돈통 열고 나감' came out at ~30 px on a 760 px paper). Grow them together, up to 72 px, while the
  // widest stays under 560 px (room for the ring) and the extra height fits the paper's empty foot (90 px).
  document.querySelectorAll('.doc').forEach(doc => {
    const ls = [...doc.querySelectorAll('.dl')];
    if (!ls.length) return;
    const fs0 = parseFloat(getComputedStyle(ls[0]).fontSize), top = fs0 + 90 / (1.55 * ls.length);
    let fs = fs0;
    const widest = () => Math.max(...ls.map(l => l.offsetWidth));
    while (fs * 1.03 <= Math.min(72, top) && widest() * 1.03 <= 560) {
      fs *= 1.03; ls.forEach(l => { l.style.fontSize = fs.toFixed(1) + 'px'; });
    }
  });
  document.querySelectorAll('.doc .mk').forEach(mk => {
    const ln = mk.parentElement;
    for (let n = 0; n < 30; n++) {
      const fs = parseFloat(getComputedStyle(ln).fontSize), w = ln.offsetWidth, h = ln.offsetHeight;
      // widest the paper allows (its 54 px padding), then just tall enough that the words' corners clear the
      // stroke's inner edge with 5 % to spare; too tall for the line pitch -> smaller words and try again
      const rx = Math.min(w / 2 + 49, Math.max(w / 2 * 1.22, w / 2 + .7 * fs)), a = (w / 2) / (rx - 4.5);
      const need = a < .95 ? .45 * fs / Math.sqrt(.95 - a * a) + 4.5 : Infinity;
      if (need <= 1.0 * fs) {   // up to the gap between lines (next ink starts 1.1 em away)
        const ry = Math.max(.62 * fs, need);
        const bw = 2 * rx + 12, bh = 2 * ry + 12, el = mk.querySelector('ellipse');
        mk.setAttribute('viewBox', `0 0 ${bw.toFixed(1)} ${bh.toFixed(1)}`);
        mk.setAttribute('preserveAspectRatio', 'xMidYMid meet');
        el.setAttribute('cx', (bw / 2).toFixed(1)); el.setAttribute('cy', (bh / 2).toFixed(1));
        el.setAttribute('rx', rx.toFixed(1)); el.setAttribute('ry', ry.toFixed(1));
        Object.assign(mk.style, {left: `${(w / 2 - bw / 2).toFixed(1)}px`, width: `${bw.toFixed(1)}px`,
                                 top: `${(h / 2 - bh / 2).toFixed(1)}px`, height: `${bh.toFixed(1)}px`});
        break;
      }
      ln.style.fontSize = (fs * .96).toFixed(1) + 'px';
    }
  });
}
window.qaTimes = function () {
  const ts = D.caps.map(c => (c.s + c.e) / 2);
  D.scenes.forEach(s => { const t = s.end - D.lead - .1; if (t > s.start + .5) ts.push(t); });
  return ts.sort((a, b) => a - b);
};
window.qa = function (t) {
  const out = [], P = panel.getBoundingClientRect();
  const box = capEl.firstChild, C = box ? box.getBoundingClientRect() : null;
  const say = (kind, el, msg) => out.push({t: +t.toFixed(2), kind, msg,
    text: (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 40)});
  if (C && C.right > RAIL_X + 2) say('caption-rail', box, `caption box reaches x ${Math.round(C.right)} (like/comment buttons)`);
  if (C && C.left < -1) say('caption-cut', box, 'caption box leaves the frame');
  [...document.getElementById('title').children].forEach(el => {
    if (room(el) < -2) say('title-cut', el, `title ${-Math.round(room(el))}px wider than the frame`);
    if (lineCount(el) > 1) say('wrapped', el, 'title line wraps'); });
  scenes.forEach((sc, i) => {
    if (getComputedStyle(sc).visibility === 'hidden' || +(sc.style.opacity || 1) < .99) return;
    // punch/push/pull zoom past the edges on purpose; 'detail' (the circled paper) must keep the paper in view -
    // 2026-10-25 it cut '사건반장 제보' off the top and the paper's left edge, and this check skipped it
    const moving = !!D.scenes[i].cam && D.scenes[i].cam !== 'detail';
    sc.querySelectorAll(TEXT_SEL).forEach(el => {
      const it = el.closest('.it');
      if (!it || (it._life ?? -1) < .6 || opacityOf(el) < .5) return;   // not landed yet
      if (room(el) < -2) say('overflow', el, `words ${-Math.round(room(el))}px wider than their box`);
      const want = el.querySelectorAll('br').length + 1, got = lineCount(el);
      if (got > want) say('wrapped', el, `${got} lines instead of ${want}`);
      const card = el.closest('.doc, .sms, .price');   // the paper/phone/tag clips what runs off it
      if (card && card !== el && bottomIn(el, card) > card.clientHeight + 2)
        say('cut', el, `runs ${Math.round(bottomIn(el, card) - card.clientHeight)}px off the bottom of its ${card.classList[1]}`);
      if (moving) return;
      const r = el.getBoundingClientRect(), cut = Math.max(P.left - r.left, r.right - P.right, P.top - r.top, r.bottom - P.bottom);
      if (cut > 10) say('cut', el, `${Math.round(cut)}px past the panel edge`);
      if (C) {
        const ox = Math.min(r.right, C.right) - Math.max(r.left, C.left), oy = Math.min(r.bottom, C.bottom) - Math.max(r.top, C.top);
        if (ox > 4 && oy > .25 * r.height) say('covered', el, 'under the caption box');
      }
    });
  });
  // stickers and reaction emoji stay inside the picture panel whatever the camera does (2026-11-22: corner items
  // rode every push-in out under the title bar - "자꾸 올라가서 보기 불편해"). Reported as a note: QA_NOTES.
  scenes.forEach((sc, i) => {
    if (getComputedStyle(sc).visibility === 'hidden' || +(sc.style.opacity || 1) < .99) return;
    D.scenes[i].items.forEach((d, j) => {
      const el = sc.children[j];
      const small = d.type === 'emoji' && Math.max(d.w, d.h) <= 330;
      if (!small || d.fx === 'stamp' || !el || (el._life ?? -1) < .6 || opacityOf(el) < .5) return;
      const r = el.getBoundingClientRect(), cut = Math.max(P.left - r.left, r.right - P.right, P.top - r.top);
      if (cut > 10) out.push({t: +t.toFixed(2), kind: 'sticker-cut', msg: `${d.type} ${Math.round(cut)}px past the panel edge`,
        text: d.type === 'emoji' ? (el.textContent || '').trim().slice(0, 4) : 'scene ' + i + ' sticker'});
    });
  });
  // the red circle: the marked words must sit inside the ellipse, the stroke must not run through them
  // (2026-10-25: '04:39 돈통 열고 나감' - the ellipse crossed '나감'), and the whole ring must stay in the panel
  scenes.forEach((sc, i) => {
    if (getComputedStyle(sc).visibility === 'hidden' || +(sc.style.opacity || 1) < .99) return;
    if (D.scenes[i].cam && D.scenes[i].cam !== 'detail') return;
    sc.querySelectorAll('.doc').forEach(doc => {   // the paper itself (the detail zoom pushed its edge out)
      const it = doc.closest('.it');
      if (!it || (it._life ?? -1) < .6) return;
      const r = doc.getBoundingClientRect(), cut = Math.max(P.left - r.left, r.right - P.right, P.top - r.top);
      if (cut > 14) say('cut', doc.querySelector('.dt') || doc, `paper ${Math.round(cut)}px past the panel edge`);
    });
    sc.querySelectorAll('.doc .mk').forEach(mk => {
      const it = mk.closest('.it');
      if (!it || (it._life ?? -1) < 1.1 || opacityOf(mk) < .5) return;   // circle drawn by life 1.0
      // measured in the paper's own (unrotated) layout: the paper leans -3 deg, so screen boxes look roomier than
      // they are. The line box shrink-wraps its words (.doc is a centred column), so its width is the words' width.
      const ln = mk.parentElement, fs = parseFloat(getComputedStyle(ln).fontSize), e = mk.getBoundingClientRect();
      const k = markK(ln, mk.offsetLeft, mk.offsetTop, mk.offsetWidth, mk.offsetHeight, fs);
      const q = document.createRange(); q.selectNodeContents(ln.firstChild);
      const r = q.getBoundingClientRect(), cy = (r.top + r.bottom) / 2, gy = .42 * fs * (r.height / ln.offsetHeight);
      if (k > 1) say('circle-cut', ln, `red circle runs through the marked words (${k.toFixed(2)})`);
      const cut = Math.max(P.left - e.left, e.right - P.right, P.top - e.top, e.bottom - P.bottom);
      if (cut > 6) say('cut', ln, `red circle ${Math.round(cut)}px past the panel edge`);
      if (C) {
        const ox = Math.min(r.right, C.right) - Math.max(r.left, C.left), oy = Math.min(cy + gy, C.bottom) - Math.max(cy - gy, C.top);
        if (ox > 4 && oy > 4) say('covered', ln, 'circled line under the caption box');
      }
    });
  });
  // a caption whose last line is one short word ('돈통이랑 정산금 싹 들고 / 나감.') reads as a stray
  if (box) {
    const ls = [...box.querySelectorAll(OUTLINED.has((D.caps.find(c => t >= c.s - .05 && t < c.e) || {}).st || 'narr') ? '.fg .ln' : '.ln')];
    const inkW = el => { const q = document.createRange(); q.selectNodeContents(el); return q.getBoundingClientRect().width; };
    if (ls.length === 2 && inkW(ls[1]) < .34 * inkW(ls[0]))
      say('orphan', ls[1], `caption's 2nd line is ${Math.round(100 * inkW(ls[1]) / inkW(ls[0]))}% of the 1st`);
  }
  return out;
};

(async () => {
  try { await Promise.all(['BH', 'CAP'].map(f => document.fonts.load(`100px ${f}`, '가나1A'))); } catch (e) {}
  await document.fonts.ready;
  fitText();
  if (!window.NOFIT) fitMarks();
  window.READY = true;
})();
"""


def _num(text: str):
    m = re.match(r"^(\D*?)(\d[\d,]*(?:\.\d+)?)(.*)$", text or "")
    if not m:
        return None
    v = float(m.group(2).replace(",", ""))
    if v == 0:
        return None
    dec = len(m.group(2).split(".")[1]) if "." in m.group(2) else 0
    return {"pre": m.group(1), "v": v, "dec": dec, "post": m.group(3)}


def _fit(path, side: int) -> tuple[int, int]:
    """Box for an illustration: the long edge is `side`, but a wide image may
    grow to 1.6x side in width so it is not shrunk to a sliver."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            bbox = im.getbbox() if im.mode in ("RGBA", "LA") else None
            w, h = (bbox[2] - bbox[0], bbox[3] - bbox[1]) if bbox else im.size
    except Exception:
        return side, side
    ar = w / max(1, h)
    if ar >= 1:
        bw = int(min(side * 1.6, side * ar))
        return bw, int(bw / ar)
    return int(side * ar), side


CAP_BOX_LINE, CAP_BOX_PAD, CAP_BOTTOM = 90 * 1.14, 8, 28   # mirrors #cap .box in CSS
ZOOM_ROOM = 30      # the camera zooms up to 1.08x around y=430 - the bottom edge drifts ~25 px
CAP_OVERLAP = 150   # pictures run on behind the caption box like the reference (it covers their feet, not words)
CAPS = {"narr", "hit", "quote", "shout", "sweet", "react"}
CAMS = {"punch", "push", "pull", "detail"}   # detail: set by build() for a circled paper, not by scripts
TRS = {"whoosh", "flash"}


def _item_floor(cues, st, en) -> float:
    """Lowest panel y an item may reach in this scene: above the tallest caption box
    shown while the scene is on screen (a one-line box starts near y=845), minus zoom drift."""
    lines = max((len(c["lines"]) for c in cues if c["s"] < en and c["e"] > st - LEAD), default=2)
    box_top = PANEL_H - CAP_BOTTOM - (CAP_BOX_LINE * max(1, lines) + CAP_BOX_PAD)
    return box_top - ZOOM_ROOM


def _unstack(data, floor) -> None:
    """Two word boxes must not cover each other (bubble ping-pong: top-left + top-right bubbles
    wider than half the panel). A later box that overlaps an earlier one drops just below it,
    or sits just above it when there is no room below. Stamps are meant to land on top - skipped."""
    placed = []
    for d in data:
        if d["type"] != "text" or d["fx"] == "stamp":
            continue
        for _ in range(len(placed)):
            hit = next((o for o in placed if abs(d["x"] - o["x"]) < (d["w"] + o["w"]) / 2 - 4
                        and abs(d["y"] - o["y"]) < (d["h"] + o["h"]) / 2 - 4), None)
            if not hit:
                break
            below = hit["y"] + hit["h"] / 2 + 12 + d["h"] / 2
            above = hit["y"] - hit["h"] / 2 - 12 - d["h"] / 2
            if below <= floor - d["h"] / 2:
                d["y"] = below
            elif above >= d["h"] / 2 + 24:
                d["y"] = above
            else:
                break
        placed.append(d)


def _beside_paper(parts, data, pics, floor) -> None:
    """The person next to a paper/price card stands in the free strip on its right. 2026-12-24: at their usual corner the
    card covered most of a slim figure (변호사 답장: an ear and an arm) and cut a face in half (한 건 값: 고개 숙인 기사)."""
    import re as _re
    card = next((d for d in data if d["type"] in ("doc", "sms", "price")), None)
    j = next((j for j in pics if data[j]["type"] == "illust"), None)
    if not card or j is None:
        return
    d, edge = data[j], card["x"] + card["w"] / 2
    right = W - 60   # the push-in (1.07) and the pan (18 px) carry the edge ~52 px outwards
    strip = right - edge
    if strip < 120:   # nowhere to stand
        return
    k = min(1.0, strip / (0.82 * d["w"]))   # at most ~a fifth goes behind the card
    if k * d["h"] < 200:   # a wide group would be a row of specks: the paper alone, in the middle
        del parts[j], data[j]
        pics.clear()   # its indexes no longer match, and a paper scene has no other picture
        card["x"] = W / 2
        return
    if k < 1:
        d["w"], d["h"] = int(d["w"] * k), int(d["h"] * k)
        parts[j] = _re.sub(r"width:\d+px;height:\d+px", f"width:{d['w']}px;height:{d['h']}px", parts[j], count=1)
    d["x"] = min(edge + d["w"] / 2 + 10, right - d["w"] / 2)
    d["y"] = floor + 0.15 * d["h"] - d["h"] / 2   # the caption box may cover the feet, not the body


def _separate(parts, data, pics, floor, pfloor=None) -> None:
    """A picture must not sit under the words above it: when text items overlap it by
    more than ~12% of their height, move the picture below all of them (shrinking an
    illustration to the free band above the caption box). Stamps are skipped - they are
    meant to land on top of the thing - and a band under ~200 px is not worth squeezing into."""
    import re as _re
    for j, pd in enumerate(data):
        if pd["type"] == "text":
            continue
        p_top, p_bot = pd["y"] - pd["h"] / 2, pd["y"] + pd["h"] / 2
        lo = 0.0
        for td in data:
            if td["type"] != "text" or td["fx"] == "stamp" or td["y"] > pd["y"]:
                continue
            if abs(pd["x"] - td["x"]) >= (pd["w"] + td["w"]) / 2:      # side by side
                continue
            t_top, t_bot = td["y"] - td["h"] / 2, td["y"] + td["h"] / 2
            if min(t_bot, p_bot) - max(t_top, p_top) > 0.12 * td["h"]:
                lo = max(lo, t_bot + 6)
        fl = pfloor if pfloor and pd["h"] >= 420 else floor   # only big pictures may run on behind the caption
        if not lo or fl - lo < 200:
            continue
        band = fl - lo
        w, h = pd["w"], pd["h"]
        if h > band:
            if j not in pics:
                continue
            w, h = _fit(pics[j][0], int(pics[j][1] * band / h))
            parts[j] = _re.sub(r"width:\d+px;height:\d+px", f"width:{w}px;height:{h}px", parts[j], count=1)
            pd["w"], pd["h"] = w, h
        pd["y"] = max(pd["y"], lo + h / 2)


_OPAQUE: dict = {}


def _opaque(path) -> bool:
    """A drawing with no transparent corners (7 % of the いらすとや cache, 2026-11-22): on footage it is a white box."""
    if not path:
        return False
    key = str(path)
    if key not in _OPAQUE:
        try:
            from PIL import Image
            with Image.open(path) as im:
                w, h = im.size
                if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
                    a = im.convert("RGBA")
                    _OPAQUE[key] = min(a.getpixel(q)[3] for q in ((1, 1), (w - 2, 1), (1, h - 2), (w - 2, h - 2))) >= 250
                else:
                    _OPAQUE[key] = True
        except Exception:
            _OPAQUE[key] = False
    return _OPAQUE[key]


def _cam_reach(cam: str, focus, kb, zmax) -> tuple[float, float, float, float]:
    """The furthest the scene camera goes (JS render): (zoom, origin x, origin y, sideways pan in px)."""
    if cam == "punch":
        return 1.3, focus[0], focus[1], 0.0
    if cam == "detail":
        return float(zmax), focus[0], focus[1], 0.0
    if cam == "push":
        return 1.16, 540, 430, 0.0
    if cam == "pull":
        return 1.2, 540, 430, 0.0
    if kb:
        return 1.07, 540, 430, 18.0   # KB_Z and half of KB_PAN
    return 1.05, 540, 430, 0.0


def _keep_in_frame(data: list, cam: str, focus, kb, zmax) -> None:
    """Small stickers and reaction emoji stay inside the picture panel whatever the camera does.
    2026-11-22 (사용자: "이모티콘 같은 애들이 위치가 이상한데 자꾸 올라가서 보기 불편해"): a corner item rides the scene's
    zoom outwards - a top-right emoji 36 px under the title bar lost 85 px of its 208 to a 1.3x punch. Its
    resting place is pulled in just far enough that its box is whole at the camera's furthest reach
    (top, left and right; the bottom is the caption box's side and has its own floor)."""
    z, ox, oy, pan = _cam_reach(cam, focus, kb, zmax)
    m = 16   # + the idle bob (6 px) and breathing (1.2 %)
    for d in data:
        small = d["type"] == "emoji" and max(d["w"], d["h"]) <= 330   # s / m reaction marks; an xl emoji is the scene's picture
        if not small:
            continue
        # a stamp lands turned 9 deg, its corners swing out (2026-12-24: 🍱 stamped over 자취하는 후배 lost its top half)
        hw, hh = (d["w"] / 2 * (1.14 if d["fx"] == "stamp" else 1), d["h"] / 2 * (1.14 if d["fx"] == "stamp" else 1))
        lo_x = ox + (m + pan - ox) / z + hw
        hi_x = ox + (W - m - pan - ox) / z - hw
        d["x"] = round((lo_x + hi_x) / 2 if lo_x > hi_x else min(max(d["x"], lo_x), hi_x), 1)
        d["y"] = round(max(d["y"], oy + (m - oy) / z + hh), 1)


def _paper_in_frame(d: dict, kb: int, floor: float) -> int:
    """A paper the camera does not zoom into (it lies on footage) stays whole while the scene pushes in and pans; returns
    the Ken Burns direction to use. 2026-12-24: '보도 내용' on a motorcycle clip lost 28 px of its top edge to the 1.07x
    push, the layout check held the whole video back as private and the 12시 slot stayed empty."""
    lean = math.sin(math.radians(3))   # papers lie at -3 deg: the corners swing out
    hw, hh = d["w"] / 2 + lean * d["h"] / 2, d["h"] / 2 + lean * d["w"] / 2
    foot = d["h"] / 2 - 100            # the empty foot may go behind the caption box, the last line may not
    for kb in ((kb, 0) if kb else (0,)):
        z, ox, oy, pan = _cam_reach("", None, kb, 1.0) if kb else (1.03, 540, 430, 0.0)   # held still, a scene still grows 3 %
        top = oy + (4 - oy) / z + hh
        low = oy + (floor + ZOOM_ROOM - oy) / z - foot
        if top <= low:
            break
    d["y"] = round(max(d["y"], min(top, low)), 1)
    lo_x, hi_x = ox + (4 + pan - ox) / z + hw, ox + (W - 4 - pan - ox) / z - hw
    d["x"] = round(min(max(d["x"], lo_x), hi_x), 1)
    return kb


def title_size(lines) -> int:
    longest = max(len(l) for l in lines)
    return max(64, min(130, int(1000 / (0.76 * max(1, longest)))))


def _hero(items: list, has_clip: bool, picker=None, place: bool = False) -> list:
    """Reference look: one big picture owns the panel. A scene's lone illustration grows to
    l/xl and moves to the centre; a picture-less scene blows its first emoji up instead of
    leaving a small icon in an empty white box. Two pictures go side by side at m or larger.
    Pictures いらすとや has no match for are dropped first, so the layout is planned on what shows."""
    if picker:
        items = [it for it in items if it.get("type") not in ("illust", "crowd") or picker.fetch(it.get("q", ""))]
    items = [dict(it) for it in items[:4]]
    # one line of words on screen, like the reference: the caption already says the sentence, so a
    # panel label/bubble/number/stamp line reads as a second subtitle. Kept: the post card and the
    # vote board (rows + its heading).
    has_rows = sum(1 for it in items if it.get("style") == "row") >= 2
    items = [it for it in items if not (it.get("type", "text") == "text" and it.get("style", "label") in CAPTION_LIKE
                                        and not (has_rows and it.get("style", "label") == "label"))]
    post = next((it for it in items if it.get("style") == "post"), None)
    if post:   # the post card is the whole scene: centred, nothing else competes with it
        post["pos"], post["dx"], post["dy"] = "center", 0, 0
        return [post] + [it for it in items if it.get("type") == "emoji"][:1]
    props = [it for it in items if it.get("type") in PROPS]
    if props and not has_clip:   # @통찰맨: the paper/phone/tag is the scene - one person may peek in from the side
        prop = props[0]
        if prop.get("type") == "warn":
            return [dict(prop, pos="center", dx=0, dy=0)]
        prop["pos"], prop["dx"], prop["dy"] = "center", 0, 0
        pics = [it for it in items if it.get("type") == "illust"][:1]
        for it in pics:
            it["size"], it["pos"], it["dx"], it["dy"] = "m", "bottom-right", 0, 0
            prop["dx"] = -110
        return [prop] + pics
    if has_clip:   # real footage or a photo is the whole picture: only the story's own paper/phone/price may cover it
        # 2026-12-22 사용자 (이삭토스트 편, 음식 영상 위의 토스트 그림과 📈): "그 그지같은 저런 무분별한 배치는 왜그러는거야?"
        # The sticker (always lower left) and the emoji (always right) went to fixed spots whatever the footage
        # showed. They stay in the script and are drawn only when the scene ends up without footage.
        return [it for it in items if it.get("type") in ("doc", "sms", "price")]
    extra =[it for it in items if it.get("type") in ("illust", "crowd")][2:]
    items = [it for it in items if not any(it is x for x in extra)]   # 3 pictures = thumbnails; keep two
    pics = [it for it in items if it.get("type") in ("illust", "crowd")]
    others = [it for it in items if it not in pics]
    rows = [it for it in items if it.get("type") == "text" and it.get("style") == "row"]
    if len(rows) > 1:   # list rows: even spacing for the bigger row font, centred in the panel
        for k, it in enumerate(rows):
            it["pos"], it["dx"], it["dy"] = "center", 0, (k - (len(rows) - 1) / 2) * 170
    if len(pics) == 1 and rows:
        pics[0]["size"], pics[0]["pos"], pics[0]["dx"], pics[0]["dy"] = "s", "bottom-right", 0, 0
    elif place and pics and all(it.get("type") == "illust" for it in pics):
        # @통찰맨: people stand in the photo, big, feet cut off by the panel's bottom edge
        for it, side in zip(pics, ("center",) if len(pics) == 1 else ("left", "right")):
            it["size"], it["pos"], it["dx"], it["dy"], it["stand"] = ("xl" if len(pics) == 1 else "l"), side, 0, 0, True
        for it in others:
            if it.get("type") == "emoji" and it.get("pos", "center") in ("center", "left", "right", "bottom"):
                it["pos"] = "top-right"
    elif len(pics) == 1 and pics[0].get("type") == "illust":
        hero = pics[0]
        hero["size"] = "xl" if len(others) <= 1 else "l"
        if hero.get("pos", "center") in ("left", "right", "top-left", "top-right", "bottom-left", "bottom-right", "bottom"):
            hero["pos"], hero["dx"], hero["dy"] = "center", 0, 0
        for it in others:   # side emoji stickers keep their corner; words go above the picture
            if it.get("type") == "text" and it.get("pos", "center") == "center" and it.get("style") not in ("stamp",):
                it["pos"] = "top"
    elif len(pics) == 2:   # two people/props side by side
        for it, side in zip(pics, ("left", "right")):   # m each: two l/xl pictures overlap in the middle
            it["size"], it["pos"], it["dx"], it["dy"] = "m", side, 0, 0
    elif not pics and not has_clip and not any(it.get("fixed") for it in items):
        emo = next((it for it in items if it.get("type") == "emoji"), None)
        if emo:
            # 2026-11-07: a late pop (at 0.3-0.5) left the panel empty for the first half of the line
            emo["size"], emo["pos"], emo["dx"], emo["dy"], emo["at"] = "xl", "center", 0, 0, 0.0
    return items


def _stars(w: int, h: int, d: dict) -> str:
    """Eight sparkle stars around an item with fx 'sparkle' (animated in JS item())."""
    if d["fx"] != "sparkle":
        return ""
    out = []
    for m in range(10):
        a = (m / 10 + d["seed"] * .037) * 2 * math.pi
        r = .42 + .1 * ((m * 37 + d["seed"]) % 5) / 4
        out.append(f'<div class="spk" style="left:{int(w / 2 + math.cos(a) * w * r)}px;top:{int(h / 2 + math.sin(a) * h * r)}px"></div>')
    return "".join(out)


def _prop(it: dict, d: dict) -> tuple[int, int, str]:
    """HTML for a story prop (@통찰맨): returns (width, height, inner html)."""
    typ = it.get("type")
    lines = [str(x) for x in (it.get("lines") or [])][:4]
    if typ == "doc":
        longest = max([len(x) for x in lines] + [1])
        # 580 not 640: the red ring needs ~50 px each side inside the paper's padding (2026-10-25)
        fs = min(76, int((580 if isinstance(it.get("mark"), int) else 640) / (0.95 * longest)))
        mark = it.get("mark")
        rows = []
        for n, x in enumerate(lines):
            ring = ('<svg class="mk" viewBox="0 0 100 100" preserveAspectRatio="none"><ellipse cx="50" cy="50" rx="48" ry="44" '
                    'pathLength="1" stroke-dasharray="1" stroke-dashoffset="1"/></svg>') if mark == n else ""
            rows.append(f'<div class="dl" style="font-size:{fs}px">{esc(x)}{ring}</div>')
        h = int(46 + 120 * 1.25 + 26 + fs * 1.55 * max(1, len(lines)) + 100)
        d["rot"] = -3
        if isinstance(mark, int) and 0 <= mark < len(lines):   # where the circled line sits, from the paper's centre
            d["mark_dy"] = round(46 + 150 + 26 + fs * 1.55 * (mark + .5) - h / 2)
        return 760, h, f'<div class="dt">{esc(it.get("title", "계약서"))}</div>{"".join(rows)}<div class="fold"></div>'
    if typ == "sms":
        bubbles = "".join(f'<div class="bb" style="font-size:{min(62, int(500 / (0.98 * max(1, len(x)))))}px">{esc(x)}</div>'
                          for x in lines[:3])
        return 640, 720, (f'<div class="scr"><div class="hd">{esc(it.get("head", "문자 메시지"))}</div>'
                          f'<div class="who">{esc(it.get("from", ""))}</div>{bubbles}</div>')
    if typ == "price":
        old = f'<div class="po">{esc(it["old"])}</div>' if it.get("old") else ""
        new = str(it.get("new", ""))
        fs = min(130, int(640 / (0.8 * max(1, len(new)))))
        return 720, (520 if old else 420), (f'<div class="pl">{esc(it.get("label", ""))}</div>{old}'
                                            f'<div class="pn" style="font-size:{fs}px">{esc(new)}</div>')
    # warn
    return 700, 640, '<div class="tri"></div><div class="tri2"></div><div class="ex" style="font-size:330px">!</div>'


def open_clip(clips: list, episode) -> bool:
    """Opening test (2026-11-21): on odd episodes the title card no longer sits on a blank panel - the first
    footage of the story (scenes 1-3) plays behind it from frame 0. Studio, 31 videos 11/9-20: the share of
    feed viewers who stay correlates 0.68 with views (hits 68-80 %, recent median 62 %), and every video,
    hit or not, opens with 2-3 s of a still white card. Even episodes keep the old opening as the control;
    render records history "open_bg" so the two can be compared."""
    try:
        odd = int(episode) % 2 == 1
    except (TypeError, ValueError):
        return False
    if not odd or not clips or clips[0]:
        return False
    for c in clips[1:4]:
        if c:
            clips[0] = c
            return True
    return False


def build(segments, visuals, times, cues, title, credit, picker, font_path, clips=None,
          episode=None) -> tuple[str, list]:
    """segments: [{sfx}], visuals: [{bg, items}], times: [(start, end)],
    clips: per scene None or {dir, n} from stock.clip_frames (background footage),
    episode: number on the post card."""
    scenes_html, scenes_data = [], []
    clips = clips or [None] * len(segments)
    last_place = None
    for i, (seg, vis, (st, en)) in enumerate(zip(segments, visuals, times)):
        items = vis.get("items") or [{"type": "emoji", "text": "🤔", "pos": "center", "size": "l", "fx": "pop"}]
        bg_key = vis.get("bg", "white")
        has_clip = bool(clips[i] if i < len(clips) else None)
        kinds = {it.get("type") for it in items}
        if bg_key not in PLACES and not has_clip and kinds & PROPS:
            # a warning sign greys out the place we were just in; papers and phones lie on a desk
            bg_key = last_place if "warn" in kinds and last_place else "desk" if "desk" in PLACES else bg_key
        place = bg_key if bg_key in PLACES and not has_clip else None
        if place and picker and any(it.get("type") in ("illust", "crowd") and _opaque(picker.fetch(it.get("q", "")))
                                    for it in items[:4]):
            place = None   # a drawing with its own white background is a white box on the photo: plain panel instead
        if has_clip and not vis.get("items"):
            items = []     # footage needs no stand-in picture
        last_place = place or last_place
        # footage alone is a complete scene (2026-11-22: the 🤔 stand-in landed on the footage when its only
        # sticker was left out); a plain panel still gets one
        items = _hero(items, has_clip, picker, bool(place)) or \
            ([] if has_clip else [{"type": "emoji", "text": "🤔", "pos": "center", "size": "xl", "fx": "pop"}])
        parts, data = [], []
        pics = {}
        floor = _item_floor(cues, st, en)                    # words stay above the caption box
        pfloor = min(PANEL_H - 10, floor + CAP_OVERLAP)      # pictures may run on behind it
        room = pfloor - 24     # usable picture height below the top margin
        for j, it in enumerate(items[:6]):
            typ = it.get("type", "text")
            cx, cy = POS.get(it.get("pos", "center"), POS["center"])
            cy += float(it.get("dy", 0))
            cx += float(it.get("dx", 0))
            at = min(0.9, max(0.0, float(it.get("at", 0.0))))
            fx = it.get("fx") or ("stamp" if it.get("style") == "stamp" else "pop")
            d = {"type": typ, "x": cx, "y": cy, "at": at, "fx": fx, "seed": (i * 7 + j) % 10}
            if typ in ("illust", "crowd"):
                path = picker.fetch(it.get("q", "")) if picker else None
                if not path:   # fallback: emoji, or the query text as a label
                    typ = d["type"] = "emoji" if it.get("emoji") else "text"
                    it = dict(it, text=it.get("emoji") or it.get("label") or "", style="label")
            if typ == "illust":
                side = SIZE.get(it.get("size", "m"), 390)
                pics[j] = (path, side)
                w, h = _fit(path, side)
                if h > room:   # taller than the space above the caption: shrink, keep the shape
                    w, h = _fit(path, int(side * room / h))
                d.update(w=w, h=h)
                parts.append(f'<div class="it{" on-place" if place else ""}" style="width:{w}px;height:{h}px;z-index:{Z[typ]}">'
                             f'<img src="{file_url(path)}">{_stars(w, h, d)}</div>')
            elif typ == "crowd":
                n = max(2, min(40, int(it.get("count", 10))))
                cols = min(n, 10 if n > 20 else 6 if n > 6 else n)
                rows = -(-n // cols)
                cell = min(int(900 / cols), int(min(560, room) / rows))
                d.update(w=cols * cell, h=rows * cell)
                kids = "".join(f'<img src="{file_url(path)}" style="width:{cell}px;height:{cell}px;object-fit:contain;'
                               f'position:absolute;left:{(k % cols) * cell}px;top:{(k // cols) * cell}px">' for k in range(n))
                parts.append(f'<div class="it" style="width:{d["w"]}px;height:{d["h"]}px;z-index:{Z["crowd"]}">{kids}</div>')
            elif typ in PROPS:
                w, h, inner = _prop(it, d)
                d.update(w=w, h=h, type=typ)
                if typ != "warn":
                    d["fx"] = it.get("fx") or ("slide-left" if typ in ("doc", "sms") else "pop")
                parts.append(f'<div class="it {typ}" style="width:{w}px;height:{h}px;z-index:2">{inner}</div>')
            elif typ == "emoji":
                side = min(int(SIZE.get(it.get("size", "m"), 400) * 0.8), int(room))
                d.update(w=side, h=side)
                parts.append(f'<div class="it emo" style="width:{side}px;height:{side}px;font-size:{int(side * .82)}px;'
                             f'z-index:{Z["emoji"]}">{esc(it.get("text", ""))}{_stars(side, side, d)}</div>')
            elif it.get("style") == "post":
                text = str(it.get("text", ""))
                longest = max((len(x) for x in text.split("\n")), default=1)
                fs = min(92, int(860 / (0.95 * max(1, longest))))
                lines = max(1, text.count("\n") + 1)
                w, h = 1000, int(fs * 1.3 * lines + 280)
                over = ""
                if has_clip:   # 2026-11-21 open_clip test: the hook's footage plays behind, the card sits low and smaller
                    fs = int(fs * 0.8)
                    w, h = 860, int(fs * 1.3 * lines + 250)
                    d["y"] = PANEL_H - h / 2 - 36
                    over = "border-radius:28px;box-shadow:0 14px 40px rgba(0,0,0,.45);"
                d.update(w=w, h=h, type="text", style="post")
                today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("%Y.%m.%d")
                # the writer is the channel cat with a running episode number: the same face every video
                # and in the like nudge, so the feed sees one recurring host instead of an anonymous post
                ep = f"<span>썰 #{int(episode)}</span>" if episode else ""
                parts.append(f'<div class="it tx post" style="width:{w}px;height:{h}px;z-index:{Z["text"]};display:flex;{over}">'
                             f'<div class="board">🔥 썰가챠 썰 게시판 ›</div><div class="ttl" style="font-size:{fs}px">{esc(text)}</div>'
                             f'<div class="meta">{cat_svg("cat ava")}<b>가챠냥</b>{ep}<span>{today}</span></div></div>')
            else:
                style = it.get("style", "label")
                text = str(it.get("text", ""))
                base = {"big": 160, "label": 96, "small": 58, "red": 130, "stamp": 160, "bubble": 80, "row": 80}.get(style, 96)
                longest = max((len(x) for x in text.split("\n")), default=1)
                fs = min(base, int(960 / (0.74 * max(1, longest))))
                lines = max(1, text.count("\n") + 1)
                w = int(min(1040, 0.74 * fs * longest + (140 if style in ("big", "stamp", "bubble", "row") else 30)))
                h = int(fs * 1.2 * lines + (60 if style in ("big", "stamp", "bubble", "row") else 10))
                d.update(w=w, h=h)
                if style in ("big", "red") and (n := _num(text)) and fx in ("pop", "zoom", "shake", "drop"):
                    d["num"] = n
                parts.append(f'<div class="it tx {style}" style="width:{w}px;height:{h}px;font-size:{fs}px;'
                             f'z-index:{Z["text"]};display:flex;align-items:center;justify-content:center">{esc(text)}</div>')
            # keep the item inside the panel: above the caption box of this scene
            # (drop starts 420 px above its resting place, so clamping the rest position is enough)
            fl = pfloor if d["type"] != "text" and d["h"] >= 420 else floor   # small stickers stay in view
            d["y"] = min(max(d["y"], d["h"] / 2 + 24), max(fl - d["h"] / 2, d["h"] / 2 + 24))
            if it.get("stand") and d["type"] == "illust":
                d["y"] = PANEL_H - d["h"] / 2 + 70   # standing in the photo: the panel edge cuts the feet
            elif d["type"] == "warn":
                d["y"] = 430
            elif d["type"] in PROPS:   # papers sit high: the caption box covers the panel's bottom
                d["y"] = max(d["h"] / 2 + 20, min(PANEL_H / 2 - 40, floor - d["h"] / 2))
            # a stamp lands rotated ~9 deg - its corners swing out; a paper/phone/tag rides the Ken Burns push and
            # pan, which carried a side-placed paper's edge 15-28 px out of frame (2026-10-25)
            margin = 60 if d["fx"] == "stamp" else 56 if d["type"] in PROPS else 10
            d["x"] = min(max(d["x"], d["w"] / 2 + margin), W - d["w"] / 2 - margin) if d["w"] < W - 2 * margin else W / 2
            data.append(d)
        _unstack(data, floor)
        _beside_paper(parts, data, pics, floor)
        if not place:   # standing people are anchored to the bottom edge on purpose
            _separate(parts, data, pics, floor, pfloor)
        clip = clips[i] if i < len(clips) else None
        if clip:   # after the items so el.children[j] still indexes them
            base = file_url(Path(clip["dir"]) / "f_")
            # stock says '자료화면'; an official photo (photo.py) carries its credit, "사진=○○소방본부 제공"
            parts.append(f'<img class="bgv" src="{base}0001.jpg">')
        elif place:   # after the items too (el.children[j] indexes them); z-index 0 keeps it underneath
            gray = " gray" if any(d["type"] == "warn" for d in data) else ""
            url = file_url(PLACES_DIR / (place + ".jpg"))
            parts.append(f'<div class="pbg{gray}" style="background-image:url(&quot;{url}&quot;)"></div>')
        scenes_html.append(f'<div class="sc">{"".join(parts)}</div>')
        # camera: a shouted line punches in on the main picture unless the script says otherwise
        cam_mode = vis.get("cam") or ("punch" if seg.get("cap") == "shout" else "")
        hero = next((d for d in data if d["type"] in ("illust", "crowd", "emoji")), None)
        focus = [round(hero["x"]), round(min(hero["y"], 600))] if hero else [540, 430]
        if clip:   # the footage is the picture: punch into its middle
            focus = [540, 430]
        elif hero and cam_mode == "punch":   # 2026-12-24: 1.3x around a big picture's middle pushed its head out of the
            top = hero["y"] - hero["h"] / 2      # panel (놀란 남자, 100 이모지) - grow it from the top edge down instead
            focus[1] = round(max(0, min(focus[1], (1.3 * top - 8) / 0.3)))
        # 2026-10-24 (사용자: "사진이 움직이는 표현 좋은데 왜 안 따라 하지?"): @군림보 moves the picture in 10-11 of
        # 11-17 scenes (zoom up to 7-12 %/s, pans), ours in 3-4 (2-3 %/s). Every scene now pushes in or pulls out
        # while it pans, by turns; the place photo slides half as far as the people (parallax); a lone picture drifts
        # across; and a paper with a circled line gets the camera once the circle is drawn (their "1927" zoom).
        post_card = any(d.get("style") == "post" for d in data)
        kb = 0 if post_card else (-1 if i % 3 == 2 else 1)
        pics = [d for d in data if d["type"] in ("illust", "crowd")]
        if kb and len(pics) == 1 and not clip and not any(d["type"] in ("doc", "sms", "price") for d in data):
            pics[0]["drift"] = 1 if i % 2 else -1
        doc = next((d for d in data if d["type"] == "doc" and "mark_dy" in d), None)
        zmax = 1.3
        # a paper/phone/tag is read, not punched into: 2026-10-25 a punch on the 충전 알림 phone cut its left side
        if cam_mode in ("punch", "push", "pull") and any(d["type"] in ("doc", "sms", "price") for d in data):
            cam_mode = ""
        if doc and not cam_mode and not clip:
            cam_mode, focus = "detail", [round(doc["x"]), round(min(doc["y"] + doc["mark_dy"], 620))]
            # 2026-10-25: a fixed 1.3x pushed '사건반장 제보' off the top and the paper's side out of frame. Zoom only
            # as far as the whole paper (leaning -3 deg: +4 % of its height sideways) stays in the panel, its
            # last line above the caption box.
            ox, oy = focus
            pad = 0.03 * doc["h"] + 8
            x0, x1 = doc["x"] - doc["w"] / 2 - pad, doc["x"] + doc["w"] / 2 + pad
            y0, y1 = doc["y"] - doc["h"] / 2 - 10, doc["y"] + doc["h"] / 2 - 100   # 100: the empty foot of the paper
            lim = [(ox - 20) / (ox - x0) if ox > x0 else 9, (W - 20 - ox) / (x1 - ox) if x1 > ox else 9,
                   (oy - 16) / (oy - y0) if oy > y0 else 9, (floor + ZOOM_ROOM - oy) / (y1 - oy) if y1 > oy else 9]
            zmax = max(1.0, min(1.3, *lim))
            if zmax < 1.06:   # no room to move: hold the paper still (the Ken Burns push/pan would cut its edge too)
                cam_mode = ""
                zmax = 1.0
                kb = 0
        paper = next((d for d in data if d["type"] == "doc"), None)   # with or without a circled line
        if paper and not cam_mode:
            kb = _paper_in_frame(paper, kb, floor)
        _keep_in_frame(data, cam_mode if cam_mode in CAMS else "", focus, kb, zmax)
        scenes_data.append({"start": st, "end": en, "items": data, "bg": BG.get(bg_key, BG["white"]),
                            "dark": bg_key in ("night", "red") or bool(place), "place": place, "shake": seg.get("sfx") in SHAKE_SFX,
                            "cam": cam_mode if cam_mode in CAMS else "", "tr": vis.get("tr") if vis.get("tr") in TRS else "",
                            "focus": focus, "kb": kb, "pan": 1 if i % 2 else -1, "zmax": round(zmax, 3),
                            "clip": {"base": base, "n": clip["n"], "tag": clip.get("tag") or "자료화면"} if clip else None})
    # 2026-10-17: while the title card is read, the card is the caption - @dolongcha shows no caption box
    # there and @군림보/@통찰맨 only the title. Ours stacked title bar + card + caption box (three texts).
    has_post = bool(segments) and any(it.get("style") == "post" for it in (visuals[0] or {}).get("items", []))
    if has_post:
        cues = [c for c in cues if c.get("seg") != 0]
    for c in cues:   # caption colour from the sentence it belongs to (old scripts: all narration)
        c["st"] = segments[c["seg"]].get("cap", "narr") if c.get("seg", -1) < len(segments) else "narr"
        c["st"] = c["st"] if c["st"] in CAPS else "narr"
    t1, t2 = title
    cap_font = Path(font_path).with_name("DoHyeon-Regular.ttf")
    css = CSS.replace("CAPFONT", file_url(cap_font if cap_font.exists() else font_path)).replace("FONT", file_url(font_path))
    payload = {"scenes": scenes_data, "caps": cues, "lead": LEAD, "fps": FPS}
    html = (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><style>{css}</style></head><body>'
            f'<div id="title" style="font-size:{title_size([t1, t2])}px"><div>{esc(t1)}</div><div class="t2">{esc(t2)}</div></div>'
            f'<div id="panel"><div id="credit">{esc(credit)}</div><div id="cam">{"".join(scenes_html)}</div><div id="tag"></div><div id="flash"></div></div>'
            f'<div id="cap"></div><script>window.DATA={json.dumps(payload, ensure_ascii=False)};</script>'
            f'<script>{JS}</script></body></html>')
    return html, [s["start"] for s in scenes_data[1:]]


def find_chrome() -> str:
    import shutil
    for p in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"):
        if os.path.exists(p):
            return p
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if (p := shutil.which(name)):
            return p
    raise RuntimeError("Chrome not found")


def capture(html_path: Path, out_mp4: Path, total: float, qa: dict | None = None) -> Path:
    """qa: filled with {"issues": [...], "frames": [(t, jpeg bytes), ...]} from window.qa at qaTimes()."""
    from playwright.sync_api import sync_playwright
    frames = int(round(total * FPS))
    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS),
         "-c:v", "mjpeg", "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
         "-pix_fmt", "yuv420p", "-r", str(FPS), str(out_mp4)], stdin=subprocess.PIPE)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=find_chrome(),
                              args=["--allow-file-access-from-files", "--disable-gpu", "--no-sandbox"])
        pg = b.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
        pg.goto(file_url(html_path))
        pg.wait_for_function("window.READY === true", timeout=30000)
        pg.evaluate("document.fonts.ready")
        pg.wait_for_timeout(300)
        checks = {}
        if qa is not None:
            qa.setdefault("issues", [])
            qa.setdefault("frames", [])
            for t in pg.evaluate("qaTimes()"):
                if 0 <= (f := int(round(t * FPS))) < frames:
                    checks.setdefault(f, t)
        for f in range(frames):
            pg.evaluate("t => render(t)", f / FPS)
            shot = pg.screenshot(type="jpeg", quality=92)
            ff.stdin.write(shot)
            if f in checks:
                found = pg.evaluate("t => qa(t)", f / FPS)
                qa["issues"] += found
                qa["frames"].append((round(f / FPS, 2), shot, bool(found)))
        b.close()
    ff.stdin.close()
    if ff.wait() != 0:
        raise RuntimeError("ffmpeg encode failed")
    return out_mp4


QA_NOTES = {"sticker-cut"}   # reported and recorded, but the video still goes out on schedule


def qa_summary(issues: list[dict]) -> list[dict]:
    """One row per (kind, text): the first time it was seen and how many checks saw it."""
    rows: dict = {}
    for x in issues:
        k = (x["kind"], x["text"])
        if k in rows:
            rows[k]["seen"] += 1
        else:
            rows[k] = dict(x, seen=1)
    return list(rows.values())


def qa_sheet(frames: list, out: Path, cols: int = 6, tw: int = 270) -> Path | None:
    """Contact sheet of the QA frames (one per caption + one before every cut); red border = a problem."""
    import io
    from PIL import Image, ImageDraw
    if not frames:
        return None
    th = tw * H // W
    rows = -(-len(frames) // cols)
    sheet = Image.new("RGB", (cols * (tw + 8) + 8, rows * (th + 8) + 8), (40, 40, 40))
    for n, (t, jpg, bad) in enumerate(frames):
        im = Image.open(io.BytesIO(jpg)).convert("RGB").resize((tw, th))
        d = ImageDraw.Draw(im)
        d.rectangle((0, 0, 58, 18), fill=(0, 0, 0))
        d.text((4, 3), f"{t:.1f}s", fill=(255, 255, 0))
        if bad:
            d.rectangle((0, 0, tw - 1, th - 1), outline=(255, 0, 0), width=6)
        sheet.paste(im, (8 + (n % cols) * (tw + 8), 8 + (n // cols) * (th + 8)))
    sheet.save(out, quality=88)
    return out
