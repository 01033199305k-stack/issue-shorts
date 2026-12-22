"""Candidate footage as one picture, so whoever writes the script can look before choosing.

    FOOTAGE='{"1": {"video": ["seoul apartment", "apartment complex"]}, "7": {"pic": ["smartphone food"]}}' \
        python tools/footage.py out/

The cloud routine has no Pixabay key, so .github/workflows/footage.yml runs this and pushes the result to the
`footage` branch (one commit, overwritten every time): <key>/sheet_<n>.jpg and <key>/candidates.json. The routine
opens the sheets and writes the ids that really show the sentence into "visual": {"pick": ["pb34578"]};
pipeline/render.py uses exactly those (ROUTINE 후보 화면 보기).

2026-12-22: search words were the only thing ever checked. '청담동 아파트' went out over a roundabout in Vietnam,
'기름값' over a US pump priced per gallon, '배달앱' over a Facebook login.
"""
import io
import json
import os
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import stillphoto
import stock

PER_SCENE = 8            # two rows of four
COLS, TW, TH = 4, 450, 400   # the panel's own shape (1080x960): what is cropped away here is cropped on air too
HEAD, FOOT, SCENES_PER_SHEET = 44, 40, 2


def candidates(want: dict, key: str) -> list[dict]:
    """Up to PER_SCENE usable hits for one scene, taking turns between its search words."""
    lists = []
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
            lists.append([{"id": h["id"], "kind": kind, "words": q, "tags": h.get("tags") or h.get("desc", ""),
                           "thumb": h["thumb"]} for h in hits])
    out, seen = [], set()
    for rank in range(max(map(len, lists), default=0)):
        for hits in lists:
            if rank < len(hits) and hits[rank]["id"] not in seen and len(out) < PER_SCENE:
                seen.add(hits[rank]["id"])
                out.append(hits[rank])
    return out


def _thumb(c: dict) -> Image.Image | None:
    try:
        req = urllib.request.Request(c["thumb"], headers={"User-Agent": "issue-shorts"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return ImageOps.fit(Image.open(io.BytesIO(r.read())).convert("RGB"), (TW, TH))
    except Exception as ex:
        print(f"  thumbnail of {c['id']} failed: {type(ex).__name__}")
        return None


def sheet(scenes: list[tuple[str, list[dict]]], dst: Path) -> None:
    font = ImageFont.load_default(size=24)
    rows = [HEAD + -(-max(1, len(cs)) // COLS) * (TH + FOOT) for _, cs in scenes]
    im = Image.new("RGB", (COLS * TW, sum(rows)), "white")
    d, y = ImageDraw.Draw(im), 0
    for (scene, cs), h in zip(scenes, rows):
        d.rectangle([0, y, im.width, y + HEAD], fill="black")
        d.text((12, y + 8), f"SCENE {scene}" + ("" if cs else "  - nothing found"), fill="yellow", font=font)
        for k, c in enumerate(cs):
            x, top = k % COLS * TW, y + HEAD + k // COLS * (TH + FOOT)
            im.paste(c["im"], (x, top))
            d.text((x + 8, top + TH + 6), f"{c['id']}  ({c['words']})"[:36], fill="black", font=font)
        y += h
    im.save(dst, quality=82)


def main() -> int:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if not key:
        print("no PIXABAY_API_KEY")
        return 1
    want = json.loads(os.environ["FOOTAGE"])
    scenes = []
    for scene, words in sorted(want.items(), key=lambda kv: int(kv[0])):
        print(f"scene {int(scene)}")
        scenes.append((str(int(scene)), candidates(words, key)))
    with ThreadPoolExecutor(8) as pool:
        for c, im in zip(flat := [c for _, cs in scenes for c in cs], pool.map(_thumb, flat)):
            c["im"] = im
    scenes = [(s, [c for c in cs if c["im"]]) for s, cs in scenes]   # what could not be seen cannot be picked
    for n in range(0, len(scenes), SCENES_PER_SHEET):
        sheet(scenes[n:n + SCENES_PER_SHEET], out / f"sheet_{n // SCENES_PER_SHEET + 1}.jpg")
    (out / "candidates.json").write_text(json.dumps(
        {s: [{k: c[k] for k in ("id", "kind", "words", "tags")} for c in cs] for s, cs in scenes},
        ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
