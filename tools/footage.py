"""Candidate footage and drawings as one picture, so whoever writes the script can look before choosing.

    FOOTAGE='{"1": {"video": ["seoul apartment", "apartment complex"]}, "7": {"pic": ["smartphone food"]},
              "3": {"illust": ["弁当", "タッパー"]}}' python tools/footage.py out/

The cloud routine has no Pixabay key, so .github/workflows/footage.yml runs this and pushes the result to the
`footage` branch (one commit, overwritten every time): <key>/sheet_<n>.jpg and <key>/candidates.json. The routine
opens the sheets and writes the ids that really show the sentence into "visual": {"pick": ["pb34578"]};
pipeline/render.py uses exactly those (ROUTINE 후보 화면 보기).

2026-12-22: search words were the only thing ever checked. '청담동 아파트' went out over a roundabout in Vietnam,
'기름값' over a US pump priced per gallon, '배달앱' over a Facebook login.
2026-12-24: the drawings were just as blind - スマートフォン came back as a phone-shaped cushion, 弁当 as a shop with
a Japanese sign - and 118 of the last 319 scenes went out as a drawing. They get their own sheets (drawings_<n>.jpg),
and the chosen numbers become the item's q: "q": ["il6df64181", "ildb3b6fda"].
"""
import io
import json
import os
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import illust
import stillphoto
import stock

PER_SCENE = 8            # two rows of four
PHOTOS = 2               # of them stills, when clips fill the rest: a moving picture comes first (2026-12-30)
COLS, TW, TH = 4, 450, 400   # the panel's own shape (1080x960): what is cropped away here is cropped on air too
HEAD, FOOT, SCENES_PER_SHEET = 44, 40, 2
D_COLS, D_SIDE, D_PER_SHEET = 6, 300, 4   # drawings: one row of six a scene - a shape and its lettering read at this size


def candidates(want: dict, key: str) -> list[dict]:
    """Up to PER_SCENE usable hits for one scene, taking turns between its search words: clips first, then photos."""
    lists = {"video": [], "pic": []}
    for kind, search, ok in (
            ("video", lambda q: stock._search_pixabay(q, key, n=30),
             lambda v, q: v["duration"] >= 3 and stock._relevant(v, q)),
            ("pic", lambda q: stillphoto._pixabay(q, key),
             lambda v, q: 1.0 <= v["w"] / max(1, v["h"]) <= 2.4 and stillphoto.relevant(v, q))):
        words = want.get(kind) or []
        for q in [words] if isinstance(words, str) else words:
            try:
                hits = [h for h in search(q) if h.get("thumb") and ok(h, q)]
            except Exception as ex:
                print(f"  search failed for {q!r}: {type(ex).__name__}")   # never the URL: it carries the key
                hits = []
            print(f"  {kind} {q!r}: {len(hits)}")
            lists[kind].append([{"id": h["id"], "kind": kind, "words": q, "tags": h.get("tags") or h.get("desc", ""),
                                 "thumb": h["thumb"]} for h in hits])
    clips, stills = (_turns(lists[k], PER_SCENE) for k in ("video", "pic"))
    clips = clips[:PER_SCENE - min(PHOTOS, len(stills))]
    return clips + stills[:PER_SCENE - len(clips)]


def _turns(lists: list[list[dict]], most: int) -> list[dict]:
    """The first hit of every search, then the second of every search, ... - each candidate once."""
    out, seen = [], set()
    for rank in range(max(map(len, lists), default=0)):
        for hits in lists:
            if rank < len(hits) and hits[rank]["id"] not in seen and len(out) < most:
                seen.add(hits[rank]["id"])
                out.append(hits[rank])
    return out


def drawings(words) -> list[dict]:
    """Up to one row of いらすとや drawings for one scene, in the order the renderer would try them."""
    lists = []
    for q in [words] if isinstance(words, str) else words:
        hits = illust.matches(q.strip()) if q.strip() else []
        print(f"  illust {q!r}: {len(hits)}")
        lists.append([{"id": illust.pic_id(u), "kind": "illust", "words": q, "tags": t,
                       "thumb": re.sub(r"/s\d+(-c)?/", "/s400/", u)} for _, t, u in hits])
    return _turns(lists, D_COLS)


def _drawing(c: dict) -> Image.Image | None:
    """On light grey: white lettering and white paper disappear on white."""
    try:
        im = Image.open(io.BytesIO(illust._get(c["thumb"]))).convert("RGBA")
        im = ImageOps.contain(im.crop(im.getchannel("A").getbbox()), (D_SIDE - 20, D_SIDE - 20))
        bg = Image.new("RGB", (D_SIDE, D_SIDE), "#d9d9d9")
        bg.paste(im, ((D_SIDE - im.width) // 2, (D_SIDE - im.height) // 2), im)
        return bg
    except Exception as ex:
        print(f"  drawing {c['id']} failed: {type(ex).__name__}")
        return None


def _thumb(c: dict) -> Image.Image | None:
    try:
        req = urllib.request.Request(c["thumb"], headers={"User-Agent": "issue-shorts"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return ImageOps.fit(Image.open(io.BytesIO(r.read())).convert("RGB"), (TW, TH))
    except Exception as ex:
        print(f"  thumbnail of {c['id']} failed: {type(ex).__name__}")
        return None


def sheet(scenes: list[tuple[str, list[dict], str]], dst: Path, cols: int = COLS, tw: int = TW, th: int = TH) -> None:
    font = ImageFont.load_default(size=24)
    rows = [HEAD + -(-len(cs) // cols) * (th + FOOT) for _, cs, _ in scenes]
    im = Image.new("RGB", (cols * tw, sum(rows)), "white")
    d, y = ImageDraw.Draw(im), 0
    for (scene, cs, note), h in zip(scenes, rows):
        d.rectangle([0, y, im.width, y + HEAD], fill="black")
        d.text((12, y + 8), f"SCENE {scene}{note}", fill="yellow", font=font)
        for k, c in enumerate(cs):
            x, top = k % cols * tw, y + HEAD + k // cols * (th + FOOT)
            im.paste(c["im"], (x, top))
            words = "" if c["kind"] == "illust" else f"  ({c['words']})"   # the default font has no Japanese
            d.text((x + 8, top + th + 6), f"{c['id']}{words}"[:36], fill="black", font=font)
        y += h
    im.save(dst, quality=82)


def main() -> int:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    key = os.environ.get("PIXABAY_API_KEY", "").strip()
    want = json.loads(os.environ["FOOTAGE"])
    if not key and any(w.get("video") or w.get("pic") for w in want.values()):
        print("no PIXABAY_API_KEY")
        return 1
    clips, drawn = [], []
    for scene, words in sorted(want.items(), key=lambda kv: int(kv[0])):
        scene = str(int(scene))
        print(f"scene {scene}")
        if words.get("video") or words.get("pic"):
            clips.append((scene, candidates(words, key)))
        if words.get("illust"):
            drawn.append((scene, drawings(words["illust"])))
    for scenes, load in ((clips, _thumb), (drawn, _drawing)):
        flat = [c for _, cs in scenes for c in cs]
        with ThreadPoolExecutor(8) as pool:
            for c, im in zip(flat, pool.map(load, flat)):
                c["im"] = im
        for n, (scene, cs) in enumerate(scenes):
            seen = [c for c in cs if c["im"]]   # what could not be seen cannot be picked
            note = "" if seen else "  - pictures did not load, run again" if cs else "  - nothing found, change the words"
            scenes[n] = (scene, seen, note)
    for n in range(0, len(clips), SCENES_PER_SHEET):
        sheet(clips[n:n + SCENES_PER_SHEET], out / f"sheet_{n // SCENES_PER_SHEET + 1}.jpg")
    for n in range(0, len(drawn), D_PER_SHEET):
        sheet(drawn[n:n + D_PER_SHEET], out / f"drawings_{n // D_PER_SHEET + 1}.jpg", D_COLS, D_SIDE, D_SIDE)
    listed = {}
    for s, cs, _ in clips + drawn:
        listed.setdefault(s, []).extend({k: c[k] for k in ("id", "kind", "words", "tags")} for c in cs)
    (out / "candidates.json").write_text(json.dumps(listed, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
