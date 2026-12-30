"""Script format shared by every writer (the cloud routine, editor.py) and the
renderer: allowed values, the JSON schema, and the checks a script must pass.

    python rules.py scripts/2026-10-04-1900.json   # prints problems, exit 1 if any

No third-party imports, so the cloud routine can run it as-is.
"""
import json
import re
from pathlib import Path
import sys

import illust   # standard library only, like this file
import musescenes   # the same
import reader

SFX = ["none", "whoosh", "dudung", "punch", "exclaim", "stamp", "question", "absurd"]
KINDS = ["scene", "number", "quote", "stamp", "list"]
THEMES = ["night", "alert", "money", "cold", "warm"]
CARD_FIELDS = ["kind", "theme", "emoji", "label", "sub", "value", "lines", "who", "word", "head", "items"]
NEEDS = {"scene": ["emoji"], "number": ["value"], "quote": ["lines"], "stamp": ["word"], "list": ["head", "items"]}

# v2 visual (motion.py): いらすとや scenes built up item by item
V_TYPES = ["illust", "text", "emoji", "crowd", "doc", "sms", "price", "warn"]
# 2026-10-12 @통찰맨 look: story props drawn by the renderer (motion._prop) and place photos behind the people
PROPS = ["doc", "sms", "price", "warn"]
PLACES = sorted(x.stem for x in (Path(__file__).resolve().parent / "assets" / "places").glob("*.jpg"))
# photos that look Korean (Seoul crosswalk, apartment blocks, a covered market) - wrong behind a story abroad
KOREAN_PLACES = ["street", "apartment", "market"]
ABROAD = re.compile(r"미국|일본|중국|영국|호주|캐나다|독일|프랑스|이탈리아|스페인|러시아|인도|태국|베트남|대만|필리핀|브라질|멕시코|뉴질랜드")
# いらすとや draws these as Japan-specific pictures - fine for a story set in Japan,
# wrong for a Korean story (2026-10-12: a Seoul->Jeonju story showed a map of Japan)
JP_ONLY_WORDS = ["日本", "地図", "日の丸", "国旗", "都道府県", "東京", "富士山", "神社", "鳥居", "着物", "和服", "新幹線", "円"]
V_STYLES = ["big", "label", "small", "red", "stamp", "bubble", "row", "post"]
V_POS = ["center", "left", "right", "top", "bottom", "top-left", "top-right", "bottom-left", "bottom-right"]
V_FX = ["pop", "drop", "slide-left", "slide-right", "zoom", "fade", "shake", "stamp", "run-left", "run-right", "sparkle"]
# 2026-10-08 @dolongcha-style editing: caption colour per sentence, camera moves and cut transitions
CAPS = ["narr", "hit", "quote", "shout", "sweet", "react"]
V_CAM = ["punch", "push", "pull"]
V_TR = ["whoosh", "flash"]
V_BG = ["white", "sky", "beach", "room", "city", "paper", "night", "red"] + [x for x in PLACES if x != "beach"]
V_SIZE = ["s", "m", "l", "xl"]


# 2026-12-14: generated scenes are photoreal fictional re-enactments. Photoreal wording
# (photorealistic / realistic / live-action / cinematic photo) is allowed, but only for an
# invented person: never a real person's likeness or name, a brand, or readable words a
# viewer might read as evidence. Footage-of-record wording (news/CCTV/dashcam) stays banned
# because it claims the clip is the actual event. When a generated scene actually renders,
# run.py sets YouTube's containsSyntheticMedia disclosure on upload.
GENERATED_BAD = re.compile(
    r"documentary|news footage|"
    r"cctv|bodycam|dashcam|celebrity|famous|public figure|real person|actual person|influencer|"
    r"likeness of|lookalike|look-alike|resembling|"
    r"politician|logo|brand|trademark|watermark|readable (?:text|words?|letters?)|"
    r"\b(?:text|lettering)\s+(?:on|in|across)\b|\b(?:words?|letters?)\s+(?:on|across)\b|"
    r"\b(?:typography|signage|subtitles?|captions?)\b|"
    r"blood|gore|corpse|dead body|weapon|gun|knife", re.I)
GROK_BAD = GENERATED_BAD
# "no text / no logo" is an instruction to leave those things out, not a request for them.
GENERATED_NEGATED = re.compile(
    r"\b(?:no|without|avoid|free of)\s+(?:readable\s+)?"
    r"(?:text|words?|letters?|typography|signage|subtitles?|captions?|logos?|brands?|trademarks?|watermarks?)\b",
    re.I)


def _generated_bad(text: str):
    return GENERATED_BAD.search(GENERATED_NEGATED.sub("", text or ""))


def _check_visual(i: int, v: dict) -> list[str]:
    p = []
    if v.get("bg", "white") not in V_BG:
        p.append(f"segment {i}: bg {v.get('bg')!r} not in {V_BG}")
    if v.get("cam") is not None and v.get("cam") not in V_CAM:
        p.append(f"segment {i}: cam {v.get('cam')!r} not in {V_CAM}")
    if v.get("tr") is not None and v.get("tr") not in V_TR:
        p.append(f"segment {i}: tr {v.get('tr')!r} not in {V_TR}")
    vq = v.get("video")
    vqs = [vq] if isinstance(vq, str) else vq
    if vq is not None and not (isinstance(vqs, list) and 1 <= len(vqs) <= 3 and all(
            isinstance(q, str) and re.fullmatch(r"[A-Za-z0-9 ,'-]{2,40}", q) for q in vqs)):
        p.append(f"segment {i}: video must be 2-40 chars of English search words (or a list of 1-3 such candidates), got {vq!r}")
    pq = v.get("pic")   # stillphoto.py: free stock stills of the place/object (2026-10-25)
    pqs = [pq] if isinstance(pq, str) else pq
    if pq is not None and not (isinstance(pqs, list) and 1 <= len(pqs) <= 3 and all(
            isinstance(q, str) and re.fullmatch(r"[A-Za-z0-9 ,'-]{2,40}", q) for q in pqs)):
        p.append(f"segment {i}: pic must be 2-40 chars of English search words (or a list of 1-3 such candidates), got {pq!r}")
    pk = v.get("pick")   # tools/footage.py: the candidates the writer looked at and chose (2026-12-22)
    if pk is not None:
        if not (isinstance(pk, list) and len(pk) <= 3 and all(isinstance(x, str) and re.fullmatch(r"pbi?\d+", x) for x in pk)):
            p.append(f"segment {i}: pick must be a list of 0-3 ids from the candidate sheet like \"pb34578\" (video) or "
                     f"\"pbi763731\" (photo), got {pk!r}")
        elif not (vq or pq):
            p.append(f"segment {i}: pick goes with the `video` or `pic` words it was found by")
    cq = v.get("cc")   # ccvideo.py: CC BY YouTube footage, credited on screen (2026-10-25)
    cqs = [cq] if isinstance(cq, str) else cq
    # an official Korean channel titles its videos in Korean, so with cc_from the words may be Korean (2026-11-17)
    cc_chars = r"[A-Za-z0-9가-힣 ,'_-]{2,40}" if v.get("cc_from") else r"[A-Za-z0-9 ,'-]{2,40}"
    if cq is not None and not (isinstance(cqs, list) and 1 <= len(cqs) <= 3 and all(
            isinstance(q, str) and re.fullmatch(cc_chars, q) for q in cqs)):
        p.append(f"segment {i}: cc must be 2-40 chars of English search words (Korean too with cc_from; or a list of "
                 f"1-3 such candidates), got {cq!r}")
    if cq is not None and not vq:
        p.append(f"segment {i}: cc needs a `video` list too - it is the fallback when no CC BY clip passes")
    cf = v.get("cc_from")   # ccvideo.py: only from the story subject's own verified channel (2026-11-17)
    cfs = [cf] if isinstance(cf, str) else cf
    if cf is not None:
        if cq is None:
            p.append(f"segment {i}: cc_from goes with a `cc` search - it names whose channel that clip must come from")
        if not (isinstance(cfs, list) and 1 <= len(cfs) <= 3 and all(
                isinstance(o, str) and 2 <= len(o.strip()) <= 30 for o in cfs)):
            p.append(f"segment {i}: cc_from must be 1-3 channel names (2-30 chars), got {cf!r}")
        elif any(re.search(r"(?i)\b(kbs|mbc|sbs|jtbc|ytn|mbn|news|뉴스|cnn|bbc)\b", o) for o in cfs):
            p.append(f"segment {i}: cc_from {cf!r} is a broadcaster - broadcast footage is never taken from cc")
    gk = v.get("grok")   # grokclips.py: a 6 s Grok Imagine clip made on the PC (2026-11-10)
    if gk is not None:
        gp = gk.get("prompt") if isinstance(gk, dict) else None
        if not (isinstance(gp, str) and 15 <= len(gp.split()) <= 90 and re.fullmatch(r"[ -~]+", gp)):
            p.append(f"segment {i}: grok must be {{\"prompt\": \"<15-90 English words>\"}}, got {gk!r}")
        elif _generated_bad(gp):
            p.append(f"segment {i}: grok prompt asks for {_generated_bad(gp).group(0)!r} - photoreal fictional "
                     "re-enactment only, no real person's likeness, brands or readable text")
    ms = v.get("muse")   # musescenes.py: a checked Muse image/video for a hard-to-source scene
    if ms is not None:
        if not isinstance(ms, dict) or set(ms) - {"prompt", "kind", "character"}:
            p.append(f"segment {i}: muse must be {{\"prompt\": \"<15-90 English words>\", "
                     f"\"kind\": \"image|video\", \"character\": \"<optional continuity>\"}}, got {ms!r}")
        else:
            mp = ms.get("prompt")
            if not (isinstance(mp, str) and 15 <= len(mp.split()) <= 90 and re.fullmatch(r"[ -~]+", mp)):
                p.append(f"segment {i}: muse prompt must be 15-90 English words, got {mp!r}")
            elif _generated_bad(mp):
                p.append(f"segment {i}: muse prompt asks for {_generated_bad(mp).group(0)!r} - photoreal fictional "
                         "re-enactment only, no real person's likeness/brands/readable text "
                         "(facts belong in doc/sms/price props)")
            if ms.get("kind", "image") not in ("image", "video"):
                p.append(f"segment {i}: muse kind must be image or video, got {ms.get('kind')!r}")
            ch = ms.get("character")
            if ch is not None and not (isinstance(ch, str) and 3 <= len(ch.split()) <= 30
                                       and re.fullmatch(r"[ -~]+", ch)):
                p.append(f"segment {i}: muse character must be 3-30 English words describing the same fictional "
                         f"person (age, hair, clothes), got {ch!r}")
            elif isinstance(ch, str) and _generated_bad(ch):
                p.append(f"segment {i}: muse character asks for {_generated_bad(ch).group(0)!r} - use a fictional "
                         "person, never a real person's likeness or a brand")
    ph = v.get("photo")
    if ph is not None and not (isinstance(ph, dict) and isinstance(ph.get("who"), str) and 2 <= len(ph["who"]) <= 20
                               and (ph.get("src") is None or re.match(r"https?://", str(ph["src"])))):
        p.append(f"segment {i}: photo must be {{\"who\": \"<agency, e.g. 강원소방본부>\", \"src\": \"<article URL, optional>\"}}")
    items = v.get("items") or []
    if not 1 <= len(items) <= 6:
        p.append(f"segment {i}: visual needs 1-6 items (has {len(items)})")
    for j, it in enumerate(items):
        tag = f"segment {i} item {j}"
        typ = it.get("type")
        if typ not in V_TYPES:
            p.append(f"{tag}: type {typ!r} not in {V_TYPES}")
            continue
        q = it.get("q", "")
        if typ in ("illust", "crowd") and not (any(str(x).strip() for x in q) if isinstance(q, list) else str(q).strip()):
            p.append(f"{tag}: {typ} needs q (numbers from the drawings_*.jpg sheet)")
        qs = q if isinstance(q, list) else [q]
        # a sheet number hides the word: look at the drawing's title
        names = [(illust.matches(str(x)) or [(0, "", "")])[0][1] if illust.PIC_ID.fullmatch(str(x)) else str(x) for x in qs]
        bad = [w for w in JP_ONLY_WORDS for x in names if w in x]
        if typ in ("illust", "crowd") and bad:
            p.append(f"{tag}: q has {sorted(set(bad))} - いらすとや draws these as Japan; this story is not set in Japan, so show the place with text/emoji instead")
        if typ in PROPS:
            p += _check_prop(tag, it)
            continue
        if typ in ("text", "emoji") and not str(it.get("text", "")).strip():
            p.append(f"{tag}: {typ} needs text")
        if typ == "text" and it.get("style", "label") not in V_STYLES:
            p.append(f"{tag}: style {it.get('style')!r} not in {V_STYLES}")
        if typ == "text" and it.get("style") == "post":
            if i != 0:
                p.append(f"{tag}: post card only opens the video (segment 0)")
            if len(str(it.get("text", ""))) > 24 or str(it.get("text", "")).count("\n") > 1:
                p.append(f"{tag}: post title max 24 chars in at most 2 lines: {it.get('text')!r}")
        elif typ == "text" and len(str(it.get("text", ""))) > 16:
            p.append(f"{tag}: text too long for the panel (max 16): {it.get('text')!r}")
        if it.get("pos", "center") not in V_POS:
            p.append(f"{tag}: pos {it.get('pos')!r} not in {V_POS}")
        if it.get("fx", "pop") not in V_FX:
            p.append(f"{tag}: fx {it.get('fx')!r} not in {V_FX}")
        if it.get("size", "m") not in V_SIZE:
            p.append(f"{tag}: size {it.get('size')!r} not in {V_SIZE}")
        try:
            if not 0 <= float(it.get("at", 0)) <= 0.9:
                p.append(f"{tag}: at must be 0-0.9 (fraction of the sentence)")
        except (TypeError, ValueError):
            p.append(f"{tag}: at must be a number")
    return p

def _check_prop(tag: str, it: dict) -> list[str]:
    """Words on a prop are read off the screen: few and short, like the reference's 계약서 / 문자."""
    p, typ = [], it.get("type")
    lines = it.get("lines") or []
    if typ == "doc":
        if not 1 <= len(str(it.get("title", ""))) <= 8:
            p.append(f"{tag}: doc needs a title of 1-8 chars (계약서, 청구서, 영수증, 판결문): {it.get('title')!r}")
        if not (isinstance(lines, list) and 1 <= len(lines) <= 4 and all(1 <= len(str(x)) <= 14 for x in lines)):
            p.append(f"{tag}: doc needs 1-4 lines of max 14 chars: {lines!r}")
        if it.get("mark") is not None and not (isinstance(it["mark"], int) and 0 <= it["mark"] < len(lines)):
            p.append(f"{tag}: mark must be the index of one of its lines")
    elif typ == "sms":
        if not 1 <= len(str(it.get("from", ""))) <= 10:
            p.append(f"{tag}: sms needs from (sender, max 10 chars)")
        if not (isinstance(lines, list) and 1 <= len(lines) <= 3 and all(1 <= len(str(x)) <= 12 for x in lines)):
            p.append(f"{tag}: sms needs 1-3 bubbles of max 12 chars: {lines!r}")
    elif typ == "price":
        if not 1 <= len(str(it.get("new", ""))) <= 8 or len(str(it.get("label", ""))) > 10 or len(str(it.get("old", ""))) > 10:
            p.append(f"{tag}: price needs new (max 8 chars), label/old max 10: {it!r}")
    return p


CARD_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "kind": {"type": "string", "enum": KINDS},
        "theme": {"type": "string", "enum": THEMES},
        "emoji": {"type": "string"}, "label": {"type": "string"}, "sub": {"type": "string"},
        "value": {"type": "string"}, "lines": {"type": "array", "items": {"type": "string"}},
        "who": {"type": "string"}, "word": {"type": "string"}, "head": {"type": "string"},
        "items": {"type": "array", "items": {"type": "string"}},
    },
    "required": CARD_FIELDS,
}

SCRIPT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "skip": {"type": "boolean"}, "skip_reason": {"type": "string"},
        "slug": {"type": "string"},
        "title_lines": {"type": "array", "items": {"type": "string"}},
        "credit": {"type": "string"},
        "segments": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {"text": {"type": "string"}, "say": {"type": "string"},
                           "sfx": {"type": "string", "enum": SFX}, "card": CARD_SCHEMA},
            "required": ["text", "say", "sfx", "card"]}},
        "youtube": {"type": "object", "additionalProperties": False,
                    "properties": {"title": {"type": "string"}, "description": {"type": "string"},
                                   "tags": {"type": "array", "items": {"type": "string"}}},
                    "required": ["title", "description", "tags"]},
        "source_post": {"type": "string"},
        "facts_used": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["skip", "skip_reason", "slug", "title_lines", "credit", "segments",
                 "youtube", "source_post", "facts_used"],
}


def validate(script: dict) -> list[str]:
    """Problems that would break the render or the format; empty = fine."""
    p = []
    for k in SCRIPT_SCHEMA["required"]:
        if k not in script:
            p.append(f"missing field: {k}")
    if p:
        return p
    if script["skip"]:
        return [] if script["skip_reason"].strip() else ["skip=true needs skip_reason"]
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+){1,6}", script["slug"]):
        p.append(f"slug must be lowercase kebab-case ascii: {script['slug']!r}")
    in_japan = "일본" in " ".join(str(x.get("text", "")) for x in script["segments"])
    tl = script["title_lines"]
    if len(tl) != 2:
        p.append("title_lines must have exactly 2 lines")
    else:
        for i, line in enumerate(tl):
            if not 2 <= len(line) <= 13:
                p.append(f"title line {i + 1} is {len(line)} chars (max 11, hard limit 13): {line!r}")
    if len(script["credit"]) > 44:
        p.append(f"credit is {len(script['credit'])} chars (max 40)")
    segs = script["segments"]
    if not 6 <= len(segs) <= 30:   # hard limit; the 15-27 house target is in lint() so older scripts still render
        p.append(f"{len(segs)} segments (want the title + 14-26 screens)")
    total = sum(len(s.get("say") or s.get("text", "")) for s in segs)
    if not 130 <= total <= 480:
        p.append(f"narration {total} chars (want 170-230, about 25-30 s - cut sentences that repeat or explain too much)")
    queries = {json.dumps(it.get("q"), ensure_ascii=False) for s in segs for it in (s.get("visual") or {}).get("items", [])
               if it.get("type") in ("illust", "crowd") and it.get("q")}
    n_video = sum(1 for s in segs if (s.get("visual") or {}).get("video"))
    if n_video > 12:   # hard limit (render refuses); the house range of 5-10 is in lint()
        p.append(f"{n_video} scenes with stock video words (max 12) - drop them from a drawing scene")
    if len(queries) > 20:
        p.append(f"{len(queries)} different illustrations - いらすとや licence allows 20 per video")
    for i, s in enumerate(segs):
        for k in ("text", "say", "sfx"):
            if k not in s:
                p.append(f"segment {i}: missing {k}")
        if "visual" not in s and "card" not in s:
            p.append(f"segment {i}: missing visual")
        if any(k not in s for k in ("text", "say", "sfx")) or ("visual" not in s and "card" not in s):
            continue
        if s["sfx"] not in SFX:
            p.append(f"segment {i}: sfx {s['sfx']!r} not in {SFX}")
        if not s["text"].strip() or not s["say"].strip():
            p.append(f"segment {i}: empty text/say")
        if len(s["say"].split()) < max(1, len(s["text"].split()) // 2):
            p.append(f"segment {i}: say/text word counts diverge (same content, same order)")
        if re.search(r"[0-9A-Za-z]", s["say"]) and not re.search(r"[0-9A-Za-z]", s["text"]):
            p.append(f"segment {i}: say has digits/latin that text lacks")
        if len(re.sub(r"[^0-9A-Za-z가-힣]", "", s["say"])) < 6:
            p.append(f"segment {i}: say too short to check against the transcript - put a reaction (헐, 와) in front of a real sentence, not alone")
        if re.search(r"[ㄱ-ㅎㅏ-ㅣ]", s["say"]):
            p.append(f"segment {i}: say has bare jamo (ㅋㅋ, ㄹㅇ ...) the voice cannot read")
        if s.get("cap") is not None and s.get("cap") not in CAPS:
            p.append(f"segment {i}: cap {s.get('cap')!r} not in {CAPS}")
        if s.get("like") is not None and not isinstance(s.get("like"), bool):
            p.append(f"segment {i}: like must be true/false (true on the one sentence the like nudge plays over)")
        tone = s.get("tone")
        if tone is not None and not (isinstance(tone, str) and len(tone.strip()) <= 40):
            p.append(f"segment {i}: tone must be a short delivery note for the voice (max 40 chars)")
        if s.get("join") is not None and (not isinstance(s["join"], bool) or (s["join"] and not 0 < i < len(segs) - 1)):
            p.append(f"segment {i}: join must be true/false, and only on a body sentence that runs on into the next "
                     "(not the title card or the last sentence)")
        if "visual" in s:
            vp = _check_visual(i, s["visual"])
            if in_japan:
                vp = [x for x in vp if "draws these as Japan" not in x]
            p += vp
            continue
        c = s["card"]
        missing = [f for f in CARD_FIELDS if f not in c]
        if missing:
            p.append(f"segment {i}: card missing fields {missing} (use \"\" or [])")
            continue
        if c["kind"] not in KINDS or c["theme"] not in THEMES:
            p.append(f"segment {i}: bad kind/theme {c['kind']!r}/{c['theme']!r}")
            continue
        if any(not c[f] for f in NEEDS[c["kind"]]):
            p.append(f"segment {i}: {c['kind']} card needs {NEEDS[c['kind']]}")
        if c["kind"] == "number" and len(c["value"]) > 8:
            p.append(f"segment {i}: number value too long ({len(c['value'])} > 7): {c['value']!r}")
        if c["kind"] == "stamp" and len(c["word"]) > 5:
            p.append(f"segment {i}: stamp word too long: {c['word']!r}")
    yt = script["youtube"]
    if not yt.get("title") or len(yt["title"]) > 100:
        p.append("youtube.title empty or over 100 chars")
    if not script["source_post"].startswith("http"):
        p.append("source_post must be the community post URL")
    return p


HANJA = re.compile(r"[㐀-䶿一-鿿豈-﫿]")


def _shown_strings(script: dict):
    """Every string a viewer reads: title, captions, panel text, YouTube title/description/tags."""
    yield "title", " ".join(script.get("title_lines", []))
    for i, s in enumerate(script.get("segments", [])):
        yield f"segment {i} text", s.get("text", "")
        yield f"segment {i} say", s.get("say", "")
        for it in (s.get("visual") or {}).get("items", []):
            if it.get("type") in ("text", "emoji"):
                yield f"segment {i} panel text", str(it.get("text", ""))
            if it.get("type") in PROPS:
                yield f"segment {i} {it['type']}", " ".join(str(it.get(k, "")) for k in ("title", "from", "label", "old", "new")) \
                    + " " + " ".join(str(x) for x in it.get("lines") or [])
        for k, v in (s.get("card") or {}).items():
            if isinstance(v, str):
                yield f"segment {i} card.{k}", v
    yt = script.get("youtube", {})
    yield "youtube.title", yt.get("title", "")
    yield "youtube.description", yt.get("description", "")
    yield "youtube.tags", " ".join(yt.get("tags", []))


# Emergency / service numbers are read digit by digit: 112 = 일일이, 119 = 일일구, 1330 = 일삼삼공
# (2026-10-17 사용자: "112면 백십이가 아니라 일일이"). A counter after the number makes it a quantity
# ("119명" = 백십구 명), so only bare numbers count.
SERVICE_NUM = re.compile(r"(?<![\d,.])(112|119|114|120|182|117|110|1330|1345|1366|1388|1577|1588|1644|1661|1899|911|999)(?![\d,.])"
                         r"(?!\s?(명|m|미터|원|개|년|kg|킬로|살|층|대|곳|건|%|퍼센트|일|시|분|초|마리|장|배|km|cm|만|억|천|번째|호|위))")
DIGIT_KO = dict(zip("0123456789", ["공", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구"]))


def service_number_problems(script: dict) -> list[str]:
    p = []
    for i, s in enumerate(script.get("segments", [])):
        for m in SERVICE_NUM.finditer(s.get("text", "")):
            spoken = "".join(DIGIT_KO[c] for c in m.group(1))
            if spoken not in re.sub(r"\s", "", s.get("say", "")):
                p.append(f"segment {i}: {m.group(1)} is a service number - say it digit by digit {spoken!r} "
                         f"(not 백십이 style), e.g. say \"{spoken}에 신고함\"")
    return p


# YouTube's topic like animations: dog/cat/car checked on Shorts by the user (2026-10-17); the rest as reported for
# long videos (2025-10) and used on Shorts too (사용자 2026-10-17: "보도 기준으로 적용"). A topic that turns
# out not to change on our videos comes out of here and config like_cta.eggs.
EGG_WORDS = {"dog": r"강아지|반려견|댕댕|애견|견주|유기견|진돗개|푸들|리트리버|시바견|(?<![가-힣])개(가|를|는|한테|에게|의|랑|와) ",
             "cat": r"고양이|냥이|길냥|반려묘|유기묘",
             "food": r"음식|요리|식당|맛집|메뉴|셰프|짜장면|짬뽕|치킨|피자|햄버거|라면|김밥|떡볶이|도시락|빵|케이크|반찬|국밥|삼겹살|초밥",
             "car": r"자동차|차량|운전|주차|타이어|교통사고|블랙박스|고속도로|외제차|벤츠|BMW|테슬라|택시",
             "learning": r"공부|시험|수능|학원|논술|과학|교육|수업|숙제|대학|입시",
             "music": r"노래|가수|음악|콘서트|공연|피아노|기타|밴드|아이돌|작곡|버스킹",
             "travel": r"여행|비행기|공항|항공|관광|호텔|기내|해외",
             "comedy": r"코미디|개그|몰카|예능|웃음",
             "horror": r"공포|귀신|괴담|흉가|폐가|심령|무당",
             "soccer": r"축구|월드컵|K리그|프리미어리그|손흥민",
             "baseball": r"야구|KBO|투수|타자|홈런|메이저리그",
             "basketball": r"농구|NBA|KBL|덩크"}
EGGS_OFF = {"food"}   # 2026-10-22 사용자: 떡볶이·케이크·미역국 편에서 눌러도 포크·숟가락으로 안 변함
EGGS_ON = set(EGG_WORDS) - EGGS_OFF

NEWSY = re.compile(r"논란|발언|입장|제동|의혹|촉구|비판|공방|파문|일파만파")
POLITICS = re.compile(r"대통령|국회|의원|장관|여당|야당|민주당|국민의힘|대법원장|헌재소장|총리|선거|탄핵|대선|총선|국감|국정감사")


_pure_quote = reader.pure_quote      # cap 'quote' and the whole line inside one pair of quotation marks


def _may_draw(v: dict) -> bool:
    """Can this scene's drawing reach the screen? Not over footage, and a sign or the post card stands alone.
    muse, photo and cc scenes count: they fall back to the drawing when nothing arrives."""
    if any(it.get("type") == "warn" or it.get("style") == "post" for it in v.get("items", [])):
        return False
    return not v.get("pick") and not ((v.get("video") or v.get("pic")) and v.get("pick") is None)


VISUAL_KEYS = ("bg", "items", "cam", "tr", "video", "pic", "pick", "cc", "cc_from", "photo", "grok", "muse")
MAX_DRAWN = 2          # scenes that go out as a drawing or an emoji alone
KEEP_DRAWN_CHARS = 30
# the line itself, not a sentence that only mentions it; the reason ends where the next " / " part begins
KEEP_DRAWN = re.compile(r"그림 ?유지[ \t*`]*(?:\([^)\n]*\))?[ \t*`]*[:：][ \t*`]*(?!없음|해당|불필요)((?:(?! / )[^\n])+)")
# children on screen are drawings only (ROUTINE 아이 레인 2026-10-30); prompts up to 12/15 still asked for them.
# Words for people, not places: a grown man sat an exam in a middle school classroom (12/23 18시)
_AGE = r"(\d|1[0-7]|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|(thir|four|fif|six|seven)teen)"
MINOR = re.compile(r"(?i)\b(child(ren)?|kids?|toddlers?|bab(y|ies)|infants?|newborns?|boys?|girls?|school ?(boy|girl|kid|child)(s|ren)?|"
                   r"(pre-?)?teen(age)?(r|rs)?|tweens?|adolescents?|youngsters?|minors|underage|pupils?|preschoolers?|kindergart(e)?ners?|"
                   r"grand(child(ren)?|sons?|daughters?)|(elementary|middle|high)[ -]?school(ers?| students?)|(elementary|junior high) students?|"
                   r"(first|second|third|fourth|fifth|sixth)[ -]grade(rs?| students?)|school uniforms?|"
                   + _AGE + r"([ -]years?[ -]old| ?yo| yrs? old)|aged? " + _AGE + r")\b")
# the same words about things, and about nobody being there
NO_MINOR = re.compile(r"(?i)\b((no|without)( any| young| small| school)* (child(ren)?|kids?|bab(y|ies)|minors?)( or (child(ren)?|kids?|bab(y|ies)))?|"
                      r"baby (blue|pink|boomers?|carrots?)|baby's breath|child (car )?seats?|kid-sized|"
                      + _AGE + r"[ -]years?[ -]old (car|truck|pickup|building|apartment|contract|document|dog|cat|puppy)s?)\b")


def asks_for_a_child(s: dict) -> str:
    """The word in a Muse/Grok request that puts a child on screen, or ''."""
    for ask in (musescenes.ask(s), (s.get("visual") or {}).get("grok") or {}):
        text = " | ".join(str(ask.get(k) or "") for k in ("prompt", "character")) if isinstance(ask, dict) else ""
        if (m := MINOR.search(NO_MINOR.sub("", text))):
            return m[0]
    return ""


def drawing_only(s: dict) -> bool:
    """Nobody and nothing real on screen in this scene: no Muse/Grok/agency picture asked for, no footage chosen,
    no paper/message/price that is the evidence itself."""
    v = s.get("visual") or {}
    if musescenes.ask(s) or any(v.get(k) for k in ("grok", "photo", "cc_from")):
        return False
    if (v.get("video") or v.get("pic")) and v.get("pick") != []:
        return False
    return not any(it.get("type") in PROPS or it.get("style") in ("post", "row") for it in v.get("items", []))


def lint(script: dict) -> list[str]:
    """House style the routine must satisfy (run.py only warns - a script that is already
    written still renders): no hanja anywhere a viewer reads, and a varied set of pictures."""
    if script.get("skip"):
        return []
    p = service_number_problems(script)
    for where, text in _shown_strings(script):
        if (m := HANJA.search(text)):
            p.append(f"{where}: hanja {m.group(0)!r} - write it in hangul (李 -> 이재명 대통령/이 대통령, 美 -> 미국)")
    uses = {}
    for s in script.get("segments", []):
        for it in (s.get("visual") or {}).get("items", []):
            q = it.get("q")
            if it.get("type") in ("illust", "crowd") and q:
                key = (q[0] if isinstance(q, list) else q).strip()
                uses[key] = uses.get(key, 0) + 1
    for q, n in uses.items():
        if n > 2:
            p.append(f"illustration {q!r} appears {n} times - max 2; pick a different prop/person/pose for the other scenes")
    n_scenes = sum(1 for s in script.get("segments", []) if any(
        it.get("type") in ("illust", "crowd") for it in (s.get("visual") or {}).get("items", [])))
    if len(uses) < min(8, n_scenes):
        p.append(f"only {len(uses)} different illustrations - use at least 8 (the licence allows 20), a new picture for each scene")
    for i, s in enumerate(script.get("segments", [])):
        v = s.get("visual") or {}
        its = v.get("items", [])
        if len(its) > 4:
            p.append(f"segment {i}: {len(its)} items - max 4 (one big picture + a word or two reads better than a busy slide)")
        is_list = sum(1 for it in its if it.get("style") == "row") >= 2   # ①②③ list / final vote board
        is_post = any(it.get("style") == "post" for it in its)          # opening community-post card
        if its and not is_list and not is_post and not any(it.get("type") in ["illust", "crowd", "emoji"] + PROPS for it in its):
            p.append(f"segment {i}: words only - add the picture that shows the sentence (stock video often finds nothing; the renderer makes a lone picture big)")
        if sum(1 for it in its if it.get("type") in ("illust", "crowd")) > 2:
            p.append(f"segment {i}: more than 2 pictures - one big picture (or two side by side) per scene")
    vids = [bool((s.get("visual") or {}).get("video")) for s in script.get("segments", [])]
    # 2026-10-27 사용자 "영상 좀 많이 넣기로 했는데 왜 조금만 들어가": the routine always wrote the minimum (2)
    # 2026-11-17: 25-30 s videos have 9-16 screens, so 3-6 clips (was 5-10 for 15-27 screens)
    # 2026-12-30 사용자 "정 쓸 데가 없으면 픽사에서 가져와서", "사진 말고 영상": every muse and pic scene now carries video
    # words too, so 5+ is the usual case; the hard limit of 12 is in validate()
    if sum(vids) < 5:   # 2026-10-06~07: six videos in a row went out with no footage at all
        p.append(f"only {sum(vids)} scenes with stock video words - look for a real clip of the place/thing in 5+ scenes "
                 "(ROUTINE video: a list of 2-3 English candidates per scene; none fits: \"pick\": [])")
    if vids and vids[0] and any(it.get("style") == "post" for it in (script["segments"][0].get("visual") or {}).get("items", [])):
        p.append("segment 0: the opening post card takes no stock video")
    # 2026-10-25 (사용자: "실사 사진이 짧주처럼 들어가면 좋을 것 같은데"): 2-3 real photos of the place/object per video
    segs_ = script.get("segments", [])
    pics = [bool((s.get("visual") or {}).get("pic")) for s in segs_]
    n_grok = sum(1 for s in segs_ if (s.get("visual") or {}).get("grok"))
    if n_grok > 2:   # 25-30 s since 2026-11-17 (was 4 for 40-60 s)
        p.append(f"{n_grok} grok scenes - max 2 (the ones a single picture can't tell: someone doing something)")
    # 2026-12-30: six scenes Muse had delivered were dropped without a word, their "muse" stood beside "visual"
    for i, s in enumerate(segs_):
        if (out := [k for k in VISUAL_KEYS if k in s]):
            p.append(f"segment {i}: {out} stands beside \"visual\" - move it inside, nothing reads it there")
        if (word := asks_for_a_child(s)):
            p.append(f"segment {i}: the generated scene asks for {word!r} - a child is only ever a drawing: show the grown-up, the "
                     "place or the thing instead, or leave the scene its drawing (ROUTINE 2026-12-30 화면 순서)")
    muse_at = [i for i, s in enumerate(segs_) if musescenes.ask(s)]
    if len(muse_at) > 6:   # 2026-12-30 사용자 "muse 장면을 더 추가해야 좋을거같은데" (was 4)
        p.append(f"{len(muse_at)} muse scenes - max 6")
    if n_grok + len(muse_at) > 6:
        p.append(f"{n_grok + len(muse_at)} generated scenes (grok + muse) - max 6 in a 25-30 s video")
    if (bare_muse := [i for i in muse_at if not vids[i]]):
        p.append(f"segments {bare_muse}: muse without `video` words - Muse may send nothing, then a Pixabay clip steps in: "
                 "give 2-3 English words and look at the candidates (\"pick\": [] when none fits)")
    drawn_only = [i for i, s in enumerate(segs_) if i and drawing_only(s)]
    kept = KEEP_DRAWN.search(str(script.get("brief", "")))
    if len(drawn_only) > MAX_DRAWN and not (kept and len(kept[1].strip()) >= KEEP_DRAWN_CHARS):
        p.append(f"segments {drawn_only}: a drawing alone - at most {MAX_DRAWN} a video. Ask Muse for the ones where someone does "
                 "something or a Korean place is meant (a real person's story: the place, the thing, a made-up passer-by - never that "
                 "person; a child: never), a Pixabay clip for the others; or '그림유지: <scene numbers and why neither works>' on one line in "
                 f"brief, {KEEP_DRAWN_CHARS}+ characters (ROUTINE 2026-12-30 화면 순서)")
    if muse_at and muse_at[0] == 0:
        p.append("segment 0: the opening post card takes no muse scene - keep the measured title format unchanged")
    # "pick": [] - nothing fitted, the scene goes out as its illustration, so it is no footage scene
    # (a muse scene's words are its stand-in, counted as the muse scene it is meant to be)
    media = [not musescenes.ask(s) and (((a or b) and (v.get("pick") != [] or bool(v.get("cc_from")))) or bool(v.get("photo")))
             for a, b, s, v in zip(vids, pics, segs_, [s.get("visual") or {} for s in segs_])]
    # 2026-12-30: photos were a must (1-3) since 10/25; now they are what is left when no clip fits
    if (still := [i for i, (a, b) in enumerate(zip(vids, pics)) if b and not a]):
        p.append(f"segments {still}: pic without `video` words - look for a moving picture first, the photo is for when none "
                 "fits (ROUTINE 2026-12-30 화면 순서)")
    if sum(pics) > 2:
        p.append(f"{sum(pics)} pic scenes - max 2")
    if sum(media) > 10:
        p.append(f"{sum(media)} scenes on footage/photos - max 10")
    if any(all(media[i:i + 6]) for i in range(len(media) - 5)):
        p.append("six footage/photo scenes in a row - put an illustrated scene between them")
    if pics and pics[0]:
        p.append("segment 0: the opening post card takes no pic")
    # 2026-12-22: a script called its footage "문장 그대로" from the search words alone, and the video showed a
    # Vietnamese roundabout for 청담동 and a US petrol pump for 기름값. Someone has to look (tools/footage.py).
    unseen = [i for i, s in enumerate(segs_) if ((v := s.get("visual") or {}).get("video") or v.get("pic")) and v.get("pick") is None]
    if unseen and "화면후보: 못 봄" not in str(script.get("brief", "")):
        p.append(f"segments {unseen}: footage nobody looked at - run the footage workflow, open its sheet and write the ids that "
                 "show the sentence in \"pick\" ([] when none does) (ROUTINE 후보 화면 보기)")
    # 2026-12-24: the same for the drawings - スマートフォン came back as a cushion, 弁当 as a shop with a Japanese sign.
    # Every entry of q is a number: when a drawing is refused (lettering) the renderer takes the next entry, and a word
    # there brings back a drawing nobody saw.
    drawn = [(i, str(q).strip()) for i, s in enumerate(segs_) if _may_draw(s.get("visual") or {})
             for it in (s.get("visual") or {}).get("items", []) if it.get("type") in ("illust", "crowd") and it.get("q")
             for q in (it["q"] if isinstance(it["q"], list) else [it["q"]])]
    blind = sorted({i for i, q in drawn if not illust.PIC_ID.fullmatch(q)})
    if blind and "그림후보: 못 봄" not in str(script.get("brief", "")):
        p.append(f"segments {blind}: drawings nobody looked at - send their words as \"illust\" to the footage workflow, open "
                 "drawings_*.jpg and write the numbers that show the sentence as q, no words ([\"il6df64181\", \"ildb3b6fda\"]); none fits: "
                 "new words once, then an emoji instead (ROUTINE 후보 화면 보기)")
    if (lost := [q for _, q in drawn if illust.PIC_ID.fullmatch(q) and not illust.matches(q)]):
        p.append(f"no drawing is numbered {lost} - copy the number from drawings_*.jpg / candidates.json")
    picked = [x for s in segs_ for x in (s.get("visual") or {}).get("pick") or []]
    if len(picked) != len(set(picked)):
        p.append("the same clip is picked for two scenes - each clip is shown once a video")
    bgs = [(s.get("visual") or {}).get("bg", "white") for s in segs_]
    kinds = [it.get("type") for s in segs_ for it in (s.get("visual") or {}).get("items", [])]
    n_place = sum(1 for b, v in zip(bgs, media) if b in PLACES and not v)
    if n_place < (2 if sum(pics) >= 2 else 3):   # 2026-10-12: @통찰맨 puts every person in a real room/street
        p.append(f"only {n_place} scenes on a place photo - put the people in 3+ scenes where the story happens "
                 f"(bg one of {PLACES}, ROUTINE 장소 사진)")
    if sum(kinds.count(k) for k in ("doc", "sms", "price")) > 6 or kinds.count("warn") > 1:
        p.append("max 6 props (doc/sms/price) and 1 warn per video - they are the key evidence, not decoration")
    story = " ".join(s.get("text", "") for s in segs_)
    if ABROAD.search(story) and not re.search(r"한국|국내|서울", story):
        bad = sorted({b for b in bgs if b in KOREAN_PLACES})
        if bad:
            p.append(f"bg {bad} are Korean-looking photos but this story is set abroad - use office/store/road/... instead")
    titles = " ".join(script.get("title_lines", [])) + " " + (script.get("youtube") or {}).get("title", "")
    if (m := NEWSY.search(titles)):
        p.append(f"title uses news word {m.group(0)!r} - write a curiosity title (\"~하는 ○○\", \"○○가 ~한 이유\"), not a headline")
    if (m := POLITICS.search(titles)):
        p.append(f"title names politics ({m.group(0)!r}) - politicians/parties/elections are off-topic for this channel (ROUTINE 2)")
    segs = script.get("segments", [])
    for i, s in enumerate(segs):
        its = (s.get("visual") or {}).get("items", [])
        rows = sum(1 for it in its if it.get("style") == "row") >= 2
        for it in its:
            st = it.get("style", "label")
            if it.get("type") == "text" and st in ("label", "small", "bubble", "red", "big", "stamp") and not (rows and st == "label"):
                p.append(f"segment {i}: text style {st!r} repeats the caption (two subtitles on screen) - "
                         "use a picture/emoji; panel words only as the post card or the vote board")
    total = sum(len(s.get("say") or s.get("text", "")) for s in segs)
    # 2026-11-17 back to 25-30 s: our own 83 videos of 10/05-11/01 - <=30 s median 2,500 views vs >30 s 1,500; all
    # 10 videos over 4,000 were 22-29 s. The 11/02 switch to 40-60 s (one @쓱삭숏 comparison) was followed by
    # medians of 1.6천 then 1.1천 and no video over 4,000.
    # 2026-11-23 comment battle: @쓱삭숏's hits (3만~60만) are a viral post + 5-6 real replies read in other voices,
    # 45-55 s; their own five videos without replies got 112-2,940 views. A script that quotes four or more
    # replies gets room for them (about 35-40 s); everything else stays 25-30 s.
    # 2026-12-08: the 35-40 s comment battle is gone. 11/23-12/6: 32 s+ 17 videos median 1,180 vs under 32 s
    # 21 videos 1,642; the channel's best ever (12/5 캐디피 29.6천, stay 77 %) was 22 s with no quote screen.
    n_quote = sum(1 for s in segs if _pure_quote(s))
    if len(segs) > 17 or total > 240:
        p.append(f"{len(segs)} screens / {total} chars - write the title + 8-15 screens, 170-230 chars (25-30 s): "
                 "hook, one reveal, one punch - cut background and the in-between stages (real replies: 2 at most)")
    if n_quote > 2:
        p.append(f"{n_quote} quote screens - at most 2 real replies in a 25-30 s video (2026-12-08, ROUTINE 맨 위)")
    if len(segs) < 8:   # the 1.7만 112-짜장면 video had 8
        p.append(f"only {len(segs)} screens - one short line per screen (a new picture every ~2 s), 8-16 screens")
    if total < 160:
        p.append(f"only {total} chars - target 170-230 chars; if the story has too few facts pick another one, never pad")
    title = str(segs[0].get("text", "")).strip() if segs else ""
    if len(title) > 24:   # validate() says it about the card, but the stranger reads the words before there is a card
        p.append(f"segment 0: the title is {len(title)} chars (max 24, it has to fit the post card): {title!r}")
    post = next((it for it in ((segs[0].get("visual") or {}).get("items", []) if segs else [])
                 if it.get("style") == "post"), None)
    if post:   # 2026-10-07: @dolongcha/@군림보 read the title aloud first; ours jumped straight into the story
        squash = lambda t: re.sub(r"[^0-9A-Za-z가-힣]", "", str(t))
        if squash(segs[0].get("text", "")) != squash(post.get("text", "")):
            p.append(f"segment 0: read the post card title aloud - text must be the card words "
                     f"{post.get('text', '')!r} (line break -> space), the hook goes to segment 1")
    # caption colours and cuts are accents: used everywhere they stop meaning anything (ROUTINE 자막 색)
    caps = [s.get("cap", "narr") for s in segs]
    for i, s in enumerate(segs):   # the renderer reads a quote screen in another voice: it must be only the quoted words
        if s.get("cap") == "quote" and not _pure_quote(s):
            p.append(f"segment {i}: cap 'quote' is for a line that is only somebody's words inside quotation marks "
                     f"(“...”); put '~라고 함/~라는 댓글이 달림' on its own narration screen - got {s.get('text', '')!r}")
    for name, most in (("hit", 3), ("quote", 8), ("shout", 2), ("sweet", 2), ("react", 1)):
        if caps.count(name) > most:
            p.append(f"cap {name!r} on {caps.count(name)} sentences - max {most} per video")
    if caps and caps[0] != "narr":
        p.append("segment 0: the post-card title is read as plain narration - no cap")
    if any(c == "react" for c in caps[:-2]):
        p.append("cap 'react' is the closing reaction - only in the last two sentences")
    for i, s in enumerate(segs):   # shout/react are drawn huge: a long sentence turns into a stream of bursts
        if s.get("cap") in ("shout", "react") and len(s.get("text", "")) > 18:
            p.append(f"segment {i}: cap {s['cap']!r} wants a short line (max 18 chars, like \"너 한 번만 더 울어!\"), "
                     f"got {len(s['text'])} - split the narration off into its own sentence")
    trs = [(s.get("visual") or {}).get("tr") for s in segs]
    if trs.count("whoosh") > 5 or trs.count("flash") > 1:
        p.append(f"{trs.count('whoosh')} whoosh / {trs.count('flash')} flash cuts - max 5 whoosh and 1 flash (a reveal) per video")
    if trs and trs[0]:
        p.append("segment 0: the video opens on the post card - no transition")
    # 2026-10-17 ending (사용자: "마지막에 댓글 유도형 질문은 별로"): no question to the viewer - the video ends
    # on the payoff and loops; the like nudge (renderer) plays over the reveal teaser instead
    if segs:
        last = segs[-1]
        if re.search(r"\?\s*$|님들|여러분", last.get("text", "")):
            p.append("last sentence asks the viewer something - end on the payoff instead (the answer / one-line "
                     "reaction, cap hit/react), no question, no 님들 (ROUTINE 마지막)")
        if sum(1 for it in (last.get("visual") or {}).get("items", []) if it.get("style") == "row") >= 2:
            p.append("last scene is a vote board - the ending is the payoff picture, not a poll")
        if not any(s.get("cap") in ("hit", "react") for s in segs[-2:]):
            p.append("the payoff is not marked - give one of the last two sentences cap 'hit' (the answer) or 'react'")
    # 2026-10-17 retention curves (28 shorts, 10/7-10/15): the hook sentence right after the title loses
    # 4.1 %/s on average vs 1.6 %/s for story sentences. Worst hooks opened on a time/place setting
    # ("새벽 2시, 35주 산모가..." 6.5 %/s, "한일 결승 당일, ..." 5.3) or were an empty tease ("근데 데려간
    # 이유가 더 의외임." 5.4); the best added a concrete new picture ("전화 받은 공무원이 자기 컵라면 들고
    # 뛰쳐나감." 2.8, "카메라 달린 AI 안경이 걸렸음." 2.4).
    if len(segs) > 1:
        hook = segs[1].get("text", "")
        if re.match(r"^[^,.]{1,14}(새벽|아침|저녁|밤|낮|오후|오전|당일|날|길|중|때|\d+시|지난|최근)[^,.]{0,4},\s", hook) or                 re.match(r"^(새벽|아침|저녁|밤|지난|최근|당일)[^,.]{0,12},\s", hook):
            p.append(f"segment 1 (hook) opens on a time/place setting {hook[:20]!r} - viewers leave here fastest; "
                     "open on the strangest concrete thing that happened, put the setting later")
        if re.search(r"따로 있|더 (의외|어이없|황당|놀라)|이유가 (더|따로)|아니었음|공개됨|반전", hook):
            p.append(f"segment 1 (hook) is a tease {hook[:24]!r} - right after the title it must show something new "
                     "(who did what, the number); the tease belongs in segment 2 or later")
    # like easter egg (2026-10-17~10-26): dropped - the button often stayed a heart and the promise read as a lie
    egg = script.get("like_egg")
    if egg is not None:   # 2026-10-26 사용자: "안 바뀌니까 거슬려" - the line is gone for good
        p.append("like_egg is off (2026-10-26: the button often doesn't change and viewers notice) - remove it")
    # 2026-10-25 @짧은주녑 (432 shorts): one sentence of ~17 chars, the same words on screen and in the feed
    yt_title = (script.get("youtube") or {}).get("title", "")
    core = re.sub(r"\s*#shorts\s*$", "", yt_title).strip()
    norm = lambda x: re.sub(r"[^0-9A-Za-z가-힣%]", "", x)
    if norm(core) != norm("".join(script.get("title_lines", []))):
        p.append(f"youtube.title {core!r} is not the two title_lines {script.get('title_lines')} - write one sentence and "
                 "split it into the two lines (ROUTINE 제목: the feed title and the screen title are the same words)")
    n_core = len(re.sub(r"\s", "", core))
    if n_core > 26:
        p.append(f"youtube.title is {n_core} chars without spaces (max 26, @짧은주녑 median 17)")
    if "," in core:
        p.append("youtube.title joins two sentences with a comma - one sentence (ROUTINE 제목)")
    if re.search(r"(것|거)$", core):
        p.append("youtube.title ends on '~것/거' (@짧은주녑: 0.47x the median) - end on the thing itself, '~한 이유' or '~의 진실'")
    brief = str(script.get("brief", ""))
    if "구조:" not in brief:   # 2026-11-02: every video is told in stages (ROUTINE 구성)
        p.append("brief has no 구조: line - write 구조: 시작 / 커짐 / 뒤집힘 / 정체 / 그 뒤 "
                 "(우리 얘기 레인: 구조: 발단 / 반응 / 이유 / 갈림 / 한 방)")
    if "화제:" not in brief:   # 2026-11-21 사용자: "화제성이 있는 거를 걸러 버리면 조회수가 안 나오겠지?" (ROUTINE 맨 위)
        p.append("brief has no '화제:' line - name the hot topic this rides and why it is hot (trend list / inbox rank / comments), "
                 "or '화제: 없음 — <why none of the 5 hottest could be used at any angle>'")
    if "댓글:" not in brief:   # 2026-11-23 comment battle (ROUTINE 맨 위): how many real replies were found, and where
        p.append("brief has no '댓글:' line - write '댓글: <n>개 (<the articles/post they are quoted from>)'; with 4 or more "
                 "or '댓글: 0개 (<where you looked>)' - quote at most 2 of them")
    if "레인:" not in brief:   # 2026-11-13 네 번째 전환: 12·18시는 우리 얘기, 07시는 사건 (ROUTINE 맨 위) - 레인별 조회수 비교용
        p.append("brief has no '레인:' line - write '레인: 우리얘기' or '레인: 사건' (ROUTINE 2026-11-13: 12시·18시 = 우리 얘기)")
    elif "레인: 우리얘기" in brief and "댓글거리:" not in brief:
        p.append("우리 얘기 레인 brief has no '댓글거리:' line - what would a viewer add from their own life?")
    # 2026-12-22: 12/09-12/20, 8 videos whose answer was a state rule (tax, pension, fine) - median 1,822 vs 4,619 for the other 27
    if not topic_kind(script):
        p.append("brief has no '소재형:' line - write '소재형: 이야기 (답: ...)' or '소재형: 제도설명 (답: ...)' by what the ending "
                 "reveals (ROUTINE 2026-12-22)")
    # 2026-12-30: 236 videos 10/05-12/29, titles sorted without seeing the views - object endings x1.26, amounts/numbers x0.80
    end, word = title_end(script), title_end_word(script)
    if not end or not word:
        p.append(f"brief's '제목끝:' line is missing or in another shape - write '제목끝: <{'|'.join(TITLE_ENDS)}> (<the title's last "
                 "word>)' (ROUTINE 2026-12-30)")
    elif not bare(plain_title(script)).endswith(bare(word)):
        p.append(f"'제목끝:' names {word!r} but the title is {plain_title(script)!r} - brackets hold only the title's last word")
    elif end != "돈" and MONEY_END.search(plain_title(script)):
        p.append(f"title {plain_title(script)!r} ends on an amount - end it on the object from the reports, or write '제목끝: 돈'")
    if kid_story(script) is None:
        p.append("brief's '아이:' line is missing or in another shape - write '아이: 예 (<what the child did>)' or '아이: 아니오' "
                 "(ROUTINE 2026-12-30)")
    if "이해검사:" not in brief:
        p.append("brief has no '이해검사:' line - the answer key for the stranger: who / what / how it ended in one sentence")
    # 2026-12-20 사용자: "자꾸 뭔 내용인지 모르겠다는 댓글이 달리는데 대본 점검은 잘 하고 있는 거야?" - the line above was
    # written by the writer, who fills the gaps from the research; now somebody who doesn't know the story has to follow it
    p += reader.problems(script)
    if "유행:" not in brief:   # 2026-10-27 사용자: "유행에 민감하게 반응은 해야지" - ROUTINE 유행 레인
        p.append("brief has no '유행:' line - name the trending word this story rides (inbox trends), or '유행: 없음 (<words you checked>)'")
    if not any(k in kinds for k in ("doc", "sms", "price")) and "증거없음:" not in brief:
        p.append("no evidence prop - show the story's real paper/text/price (doc/sms/price from the reports) in one scene, "
                 "or write '증거없음: <why>' in brief (viewer comment, 레이디 가가 편: \"사실이면 영상이라도 올리던가\")")
    # 2026-12-16 사용자: "최소 두 개가 중요한 게 아니라 해당 장면에 알맞는 좋은 장면을 생성하는 게 내 목적" -
    # no count target; but 9 scripts in a row marked none without saying why, so a script with no muse scene
    # must show it checked every scene's fallback picture against its sentence (ROUTINE muse 화면 점검)
    if not any(musescenes.ask(s) for s in segs) and "화면점검:" not in brief:
        p.append("no muse scene and no '화면점검:' line - check each scene's fallback (stock words / illustration) against its "
                 "sentence (who/where/doing what); mark the mismatched ones muse, or write '화면점검: <why every scene already fits>'")
    sfx = [s.get("sfx") for s in segs]
    if len(sfx) > 1 and sfx[0] == "dudung" and sfx[1] == "question":
        p.append("opening sfx dudung -> question is the pattern every video used - open by the hook's mood (see ROUTINE sfx)")
    return p


RULE_TOPIC_GAP = 8   # 3 videos a day: at most one rule-explainer in three days (ROUTINE 2026-12-22)


def topic_kind(script: dict) -> str:
    """'이야기' or '제도설명' from the brief's 소재형 line, '' when it is missing."""
    m = re.search(r"소재형:[ *`]*(이야기|제도설명) *\(답: *[^)\s]", str(script.get("brief", "")))
    return m[1] if m else ""


TITLE_ENDS = ("물건", "말", "이유", "사람", "가게", "돈", "사건", "기타")
MONEY_TITLE_GAP = 5  # at most one title in six ends on an amount (ROUTINE 2026-12-30)
KID_GAP = 5          # at least one child story in six - two days; the goal is one a day (ROUTINE 2026-12-30)
NO_KID_CHARS = 30    # '아이없음:' has to name two candidates and why - "없음" alone buried the 10/30 rule once already
MONEY_END = re.compile(r"(\d[\d,.]*\s*(억|만|천|백)*\s*(원|달러|엔|점|%|퍼센트|배)|\d\s*(억|만|천)|[수몇십백천만억]*[십백천만억]\s*원|"
                       r"(?<!나잇)(?<!꼴)(?<!이름)값|(?:용|(?<![가-힣]))돈|가격|연봉|월급|성과급|보너스|벌금|과태료|범칙금|합의금|위약금|포상금|상금|축의금|부의금|"
                       r"퇴직금|보증금|지원금|보험금|당첨금|세율|세금|연금|보험료|배달료|수수료|관리비|치료비|수리비|택시비|캐디피|입찰가|환율|이자|"
                       r"대출|요금|형량)$")


def plain_title(script: dict) -> str:
    return re.sub(r"\s*#shorts\s*$", "", str((script.get("youtube") or {}).get("title", ""))).strip().rstrip(".!?…\"'”’")


def bare(text: str) -> str:
    return re.sub(r"[\W_]+", "", text)


_END_LINE = re.compile(rf"제목끝[*`]* *:[ *`]*({'|'.join(TITLE_ENDS)})(?![가-힣])[ *`]*(?:\(([^)\n]*)\))?")


def title_end(script: dict) -> str:
    """What the title ends on, from the brief's 제목끝 line, '' when it is missing."""
    m = _END_LINE.search(str(script.get("brief", "")))
    return m[1] if m else ""


def title_end_word(script: dict) -> str:
    m = _END_LINE.search(str(script.get("brief", "")))
    return (m[2] or "").strip() if m else ""


def kid_story(script: dict) -> bool | None:
    """Is a child at the centre, from the brief's 아이 line. None when it is missing ('예' has to say what the child did)."""
    m = re.search(r"(?m)^[\W\d]*아이[*`]* *:[ *`]*(?:(예)[ *`]*[(\-–—] *[^)\s]|(아니[오요]))", str(script.get("brief", "")))
    return None if not m else bool(m[1])


def no_kid_reason(script: dict) -> str:
    m = re.search(r"아이없음[*`]* *:[ *`]*([^\n]*)", str(script.get("brief", "")))
    return m[1].strip() if m else ""


def series_problems(path: Path, script: dict) -> list[str]:
    """Checks against the scripts just before this one (2026-10-25 사용자: "패턴이 너무 동일해서 재미가 없어"):
    no ⚠ warn two videos running, not the same title opener three times in a row, one rule-explainer in nine,
    one amount title in six, a child story at least every sixth video."""
    if script.get("skip") or not path.parent.is_dir():
        return []
    prev = []
    for f in sorted(path.parent.glob("*.json")):
        if f.name >= path.name:
            break
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not d.get("skip"):
            prev.append(d)
    p = []
    if topic_kind(script) == "제도설명" and any(topic_kind(d) == "제도설명" for d in prev[-RULE_TOPIC_GAP:]):
        p.append(f"one of the last {RULE_TOPIC_GAP} videos already explained a rule (tax/pension/fine ...) - find the person, object or "
                 "price story inside this topic, or take the next hot one (ROUTINE 2026-12-22)")
    # scripts written before the 제목끝 line are judged by their last word
    on_money = lambda d: title_end(d) == "돈" or bool(MONEY_END.search(plain_title(d)))
    if on_money(script) and any(on_money(d) for d in prev[-MONEY_TITLE_GAP:]):
        p.append(f"one of the last {MONEY_TITLE_GAP} titles already ended on an amount - end this one on the object from the reports "
                 "(receipt, bid sheet, photo ...), the person or the shop; the money story itself is fine (ROUTINE 2026-12-30)")
    # an urgent script (-u0930) covers what just happened and a words-only draft has no brief yet: neither is asked for a child story
    urgent = re.search(r"-u\d{4}$", path.stem)
    if len(prev) >= KID_GAP and script.get("brief") and not urgent and not kid_story(script) \
            and not any(kid_story(d) for d in prev[-KID_GAP:]) and len(no_kid_reason(script)) < NO_KID_CHARS:
        p.append(f"no child story in the last {KID_GAP} videos - write one now, or '아이없음: <the two you found and why each was dropped>' "
                 f"on one line in brief, {NO_KID_CHARS}+ characters (ROUTINE 2026-12-30)")
    prev = prev[-2:]
    kinds = lambda d: [it.get("type") for s in d.get("segments", []) for it in (s.get("visual") or {}).get("items", [])]
    if prev and "warn" in kinds(prev[-1]) and "warn" in kinds(script):
        p.append("the previous video already used the ⚠ warn sign - turn this one with cam punch + 💥 or a photo scene")
    opener = lambda d: (re.match(r"(결국|현재|진짜|지금|드디어|알고 보니)", (d.get("youtube") or {}).get("title", "")) or [None])[0]
    if len(prev) == 2 and opener(script) and opener(prev[0]) == opener(prev[1]) == opener(script):
        p.append(f"title opener {opener(script)!r} three videos running - pick another (ROUTINE 제목)")
    return p


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    path = Path(sys.argv[1])
    script = json.loads(path.read_text(encoding="utf-8"))
    reader.attach(path, script)
    problems = validate(script) + lint(script) + series_problems(path.resolve(), script)
    for x in problems:
        print("PROBLEM:", x)
    print("OK" if not problems else f"{len(problems)} problem(s)")
    sys.exit(1 if problems else 0)
