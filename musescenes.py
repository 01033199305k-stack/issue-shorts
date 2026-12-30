"""Muse-generated scenes for hard-to-source moments in a script.

Claude marks a segment with ``visual.muse`` when generic stock or an
illustration would show the wrong person, place, or Korean prop.  Muse
creates and checks the replacement image/video, then delivers it through
either of two paths:

1. Branch path (used by the Muse automation, which can only push UTF-8
   text through the GitHub connector): branch ``muse-assets``, files
   ``<script-key>/start.json``, ``<script-key>/scene_XX.jpg.b64`` (or
   ``.png.b64`` / ``.mp4.b64``, base64 text), ``<script-key>/done.json``.
   Repository and branch can be overridden with ``MUSE_ASSETS_REPO`` and
   ``MUSE_ASSETS_BRANCH``.
2. Release path (used from a PC with a logged-in ``gh`` CLI): prerelease
   tagged ``muse-<script-key>`` with ``start.json``,
   ``scene_XX.jpg|png|mp4`` and ``done.json`` assets.

Whichever path shows ``start.json``/``done.json`` first drives the wait, so
a single push carrying start, scenes and done together also works.

The renderer only waits for scripts that actually contain a Muse scene.
If Muse is late, unavailable, or an asset cannot be decoded, that segment
keeps its normal Grok/photo/stock/illustration fallback, so a publishing
slot is never held hostage by this optional quality layer.

Wait limits can be tuned without a code change:
``MUSE_START_WAIT_MIN`` (default 20) and ``MUSE_DONE_WAIT_MIN`` (default 40).
``MUSE_POLL_SECONDS`` is mainly useful for tests and local previews.
"""
import base64
import binascii
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO_SLUG = os.environ.get("GITHUB_REPOSITORY") or "01033199305k-stack/issue-shorts"
PANEL = (1080, 960)
ASSET_RE = re.compile(r"^scene_(\d{2})\.(jpg|png|mp4)$")
BRANCH_ASSET_RE = re.compile(r"^scene_(\d{2})\.(jpg|png|mp4)\.b64$")
KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
MAX_ASSET_BYTES = 25 * 1024 * 1024
# Information props carry facts from the story.  Generic drawings and emoji
# are decoration, and are suppressed only when a Muse asset really renders.
KEEP_ITEM_TYPES = {"doc", "sms", "price", "warn"}


def _minutes(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


def wait_limits() -> tuple[float, float]:
    """(start wait, done wait) in seconds, with done never before start."""
    start = _minutes("MUSE_START_WAIT_MIN", 20) * 60
    done = max(start, _minutes("MUSE_DONE_WAIT_MIN", 40) * 60)
    return start, done


def _poll_seconds() -> float:
    try:
        return min(30.0, max(0.05, float(os.environ.get("MUSE_POLL_SECONDS", 30))))
    except (TypeError, ValueError):
        return 30.0


def ask(seg: dict) -> dict:
    """What a segment asks Muse for. It belongs in ``visual.muse``; three scripts (12/26 07 and 12, 12/30 18)
    had it beside ``visual``, and the six scenes Muse delivered for them were never put on screen."""
    for place in ((seg or {}).get("visual") or {}, seg or {}):
        if isinstance(place.get("muse"), dict):
            return place["muse"]
    return {}


def wanted(script: dict) -> list[int]:
    """Segment indexes Claude marked for a Muse-generated scene."""
    return [i for i, seg in enumerate(script.get("segments", [])) if str(ask(seg).get("prompt") or "").strip()]


def kinds(script: dict) -> dict[int, str]:
    out = {}
    for i in wanted(script):
        muse = ask(script["segments"][i])
        out[i] = muse.get("kind") if muse.get("kind") in ("image", "video") else "image"
    return out


def _choose(names, want, kind_by_index, pattern, strip_suffix=""):
    kind_by_index = kind_by_index or {}
    by_index: dict[int, list[str]] = {}
    for name in names or []:
        m = pattern.match(str(name))
        if not m:
            continue
        i = int(m.group(1))
        if i in want:
            by_index.setdefault(i, []).append(str(name))

    chosen = {}
    for i, candidates in by_index.items():
        preferred = ("mp4", "jpg", "png") if kind_by_index.get(i) == "video" else ("jpg", "png", "mp4")
        def ext(n):
            base = n[:-len(strip_suffix)] if strip_suffix and n.endswith(strip_suffix) else n
            return base.rsplit(".", 1)[-1]
        chosen[i] = min(candidates, key=lambda n: preferred.index(ext(n)))
    return chosen


def choose_assets(names, want: list[int], kind_by_index: dict[int, str] | None = None) -> dict[int, str]:
    """Pick at most one release asset per wanted segment.

    A matching kind wins when both an image and a video were uploaded for
    the same scene; otherwise any supported asset is accepted so a useful
    scene is not discarded over a filename/kind mismatch.
    """
    return _choose(names, want, kind_by_index, ASSET_RE)


def choose_branch_assets(names, want: list[int], kind_by_index: dict[int, str] | None = None) -> dict[int, str]:
    """Same selection for branch-path ``scene_XX.<ext>.b64`` names."""
    return _choose(names, want, kind_by_index, BRANCH_ASSET_RE, strip_suffix=".b64")


def decode_b64_asset(data: bytes, max_bytes: int | None = None) -> bytes:
    """Decode a branch-path base64 asset, rejecting junk and oversize files."""
    limit = MAX_ASSET_BYTES if max_bytes is None else max_bytes
    compact = b"".join((data or b"").split())
    # Reject before decoding so a huge text file cannot blow up memory.
    if len(compact) > (limit // 3 + 2) * 4:
        raise ValueError(f"base64 asset over {limit} byte limit")
    try:
        raw = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as ex:
        raise ValueError("invalid base64 asset") from ex
    if not raw:
        raise ValueError("empty asset")
    if len(raw) > limit:
        raise ValueError(f"decoded asset over {limit} byte limit")
    return raw


def suppress_items(items: list | None) -> list:
    """Items allowed over a rendered Muse scene: factual props only."""
    return [dict(it) for it in (items or []) if isinstance(it, dict) and it.get("type") in KEEP_ITEM_TYPES]


def _get(url: str, binary: bool = False):
    headers = {"User-Agent": "issue-shorts", "Accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    if binary:
        headers["Accept"] = "application/octet-stream"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
        return r.read() if binary else json.loads(r.read())


def _release(key: str) -> dict | None:
    try:
        return _get(f"https://api.github.com/repos/{REPO_SLUG}/releases/tags/muse-{key}")
    except urllib.error.HTTPError as ex:
        if ex.code == 404:
            return None
        raise


def _assets_repo() -> str:
    return os.environ.get("MUSE_ASSETS_REPO") or REPO_SLUG


def _assets_branch() -> str:
    return os.environ.get("MUSE_ASSETS_BRANCH") or "muse-assets"


def _branch_url(key: str, name: str) -> str:
    repo = "/".join(urllib.parse.quote(part, safe="") for part in _assets_repo().split("/"))
    branch = urllib.parse.quote(_assets_branch(), safe="/")
    return (f"https://raw.githubusercontent.com/{repo}/{branch}/"
            f"{urllib.parse.quote(key, safe='')}/{urllib.parse.quote(name, safe='')}")


def _branch_get(key: str, name: str) -> bytes:
    """Raw branch file bytes. Raises HTTPError(404) when absent."""
    if not KEY_RE.match(key or "") or ".." in key:
        raise ValueError(f"unsafe script key: {key!r}")
    headers = {"User-Agent": "issue-shorts"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    req = urllib.request.Request(_branch_url(key, name), headers=headers)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def _branch_markers(key: str) -> set[str]:
    """Which of start.json/done.json exist on the assets branch."""
    found = set()
    for name in ("start.json", "done.json"):
        try:
            _branch_get(key, name)
            found.add(name)
        except urllib.error.HTTPError as ex:
            if ex.code != 404:
                print(f"  muse: branch {name} lookup failed: {ex}")
        except Exception as ex:
            print(f"  muse: branch {name} lookup failed: {ex}")
    return found


def _fetch_branch_assets(key: str, want: list[int], kind_by_index: dict[int, str],
                         out_dir: Path) -> dict[int, Path]:
    """Download branch-path .b64 scenes; bad ones fall back per scene."""
    got = {}
    out_dir.mkdir(parents=True, exist_ok=True)
    for i in want:
        preferred = ("mp4", "jpg", "png") if kind_by_index.get(i) == "video" else ("jpg", "png", "mp4")
        for ext in preferred:
            name = f"scene_{i:02d}.{ext}.b64"
            try:
                raw = decode_b64_asset(_branch_get(key, name))
            except urllib.error.HTTPError as ex:
                if ex.code == 404:
                    continue
                print(f"  muse: branch download {name} failed: {ex}")
                continue
            except Exception as ex:
                print(f"  muse: branch asset {name} unusable: {ex}")
                continue
            dst = out_dir / f"scene_{i:02d}.{ext}"
            dst.write_bytes(raw)
            got[i] = dst
            break
    return got


def fetch(key: str, script: dict, out_dir: Path) -> dict[int, Path]:
    """Download Muse assets for this script, or {} when none arrive in time.

    Both delivery paths are polled: the ``muse-assets`` branch (.b64 text)
    and the ``muse-<key>`` release (binary).  The first start/done marker
    on either path drives the wait.  Branch assets win when both paths
    carry the same scene, since that is the automation's path.
    """
    want = wanted(script)
    if not want or not key:
        return {}

    start_wait, done_wait = wait_limits()
    t0, rel = time.monotonic(), None
    while True:
        try:
            rel = _release(key)
        except Exception as ex:
            print(f"  muse: release lookup failed: {ex}")
            rel = None
        names = {a.get("name") for a in (rel or {}).get("assets", []) if a.get("name")}
        names |= _branch_markers(key)
        waited = time.monotonic() - t0
        if "done.json" in names:
            break
        if "start.json" not in names and waited > start_wait:
            print(f"  muse: no scenes started for {key} in {start_wait / 60:g} min - scenes keep their usual pictures")
            return {}
        if waited > done_wait:
            print(f"  muse: not finished after {done_wait / 60:g} min - using the scenes there")
            break
        time.sleep(_poll_seconds())

    out_dir.mkdir(parents=True, exist_ok=True)
    got = {}
    chosen = choose_assets(
        {a.get("name") for a in (rel or {}).get("assets", [])}, want, kinds(script))
    assets = {a.get("name"): a for a in (rel or {}).get("assets", [])}
    for i, name in sorted(chosen.items()):
        dst = out_dir / name
        try:
            dst.write_bytes(_get(assets[name]["url"], binary=True))
            if dst.stat().st_size == 0:
                raise ValueError("empty asset")
            got[i] = dst
        except Exception as ex:
            dst.unlink(missing_ok=True)
            print(f"  muse: download {name} failed: {ex}")
    got.update(_fetch_branch_assets(key, want, kinds(script), out_dir))
    print(f"  muse: {len(got)}/{len(want)} scenes for {key}")
    return got


def _decodable(src: Path) -> bool:
    """One-frame decode check, so a corrupt upload falls back in well under a second
    instead of making the looped-image ffmpeg command retry bad packets."""
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-frames:v", "1",
                        "-vf", "scale=16:16", "-f", "null", "-"],
                       check=True, timeout=10, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


# 2026-12-18 사용자: "앞으로 뮤즈가 영상 줄거야 그거 편집해서 진행하자" - Muse scenes now come as
# clips (usually 5-10 s) while a line lasts 1.5-3 s, so the clip is edited to the line instead of
# always showing its first seconds: generated clips tend to open on a still frame and settle at the end.
MAX_SLOW = 1.5   # a short clip is slowed at most this much before its last frame is held


def clip_window(clip_seconds: float | None, need: float) -> tuple[float, float]:
    """(start offset, slow-down factor) for fitting a clip to a line of ``need`` seconds.

    Longer clips give their middle part; shorter ones are slowed (at most MAX_SLOW) and
    then held on the last frame by the caller.  Unknown length -> from the start, as before.
    """
    if not clip_seconds or clip_seconds <= 0:
        return 0.0, 1.0
    if clip_seconds >= need:
        return round((clip_seconds - need) / 2, 2), 1.0
    return 0.0, round(min(MAX_SLOW, need / clip_seconds), 3)


def _clip_seconds(src: Path) -> float | None:
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "default=nw=1:nk=1", str(src)],
                             capture_output=True, text=True, timeout=10).stdout.strip()
        return float(out)
    except Exception:
        return None


# 2026-12-19: the 12/18 clips came 720x1280 (the routine asked Muse for "vertical 9:16") and the panel showed
# their middle half - every head met the top edge, the hair was cut in the 12시 clip, and the 12/17 18시 still
# lost a face above the mouth. A waist-up shot keeps the face in the upper third, so a picture taller than the
# panel is cropped higher: 35% of the spare height stays above the window. Compared on the three clips at
# 50 / 35 / 25%: 35% shows the whole head and still the boxes, the pen and the car; 25% loses the hands.
# Where faces are found the window moves so that no head is cut. cv2 comes with rapidocr_onnxruntime
# (requirements.txt); without it, or without a face, the 35% rule stands alone.
TALL_BIAS = 0.35
_cascades: list | None = None


def _picture_size(src: Path) -> tuple[int, int] | None:
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=width,height", "-of", "csv=p=0:s=x", str(src)],
                             capture_output=True, text=True, timeout=10).stdout.strip().splitlines()[0]
        sw, sh = (int(x) for x in out.split("x")[:2])
        return (sw, sh) if sw > 0 and sh > 0 else None
    except Exception:
        return None


def _face_boxes(src: Path, times: list[float], width: int = 540) -> list[tuple[float, float]]:
    """Faces in a few frames as (top, height) in shares of the picture's height. OpenCV's own cascades
    (frontal and profile); no faces, no OpenCV or an unreadable frame all give []."""
    global _cascades
    try:
        import cv2
        import numpy as np
        if _cascades is None:
            _cascades = []
            for name in ("haarcascade_frontalface_default.xml", "haarcascade_profileface.xml"):
                # read through memory: OpenCV cannot open a file under a non-ASCII folder on Windows
                fs = cv2.FileStorage((Path(cv2.data.haarcascades) / name).read_text(encoding="utf-8"),
                                     cv2.FILE_STORAGE_READ | cv2.FILE_STORAGE_MEMORY)
                c = cv2.CascadeClassifier()
                if c.read(fs.getFirstTopLevelNode()) and not c.empty():
                    _cascades.append(c)
        found = []
        for t in times:
            raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.2f}", "-i", str(src),
                                  "-frames:v", "1", "-vf", f"scale={width}:-2", "-f", "image2pipe",
                                  "-vcodec", "png", "-"], capture_output=True, timeout=15).stdout
            img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_GRAYSCALE) if raw else None
            if img is None:
                continue
            ih, iw = img.shape
            for c in _cascades:
                for (_, y, _, bh) in c.detectMultiScale(img, scaleFactor=1.1, minNeighbors=5,
                                                        minSize=(int(iw * 0.06), int(iw * 0.06))):
                    found.append((y / ih, bh / ih))
        big = max((b for _, b in found), default=0.0)
        return [f for f in found if f[1] >= 0.6 * big]     # a much smaller "face" is a false hit
    except Exception:
        return []


def crop_top(size: tuple[int, int] | None, faces: list[tuple[float, float]]) -> int | None:
    """Rows to drop above the panel window once a picture is scaled to the panel's width.
    None: the picture is not taller than the panel (its sides are cropped, centred, as before)."""
    w, h = PANEL
    if not size or size[0] * h >= size[1] * w:
        return None
    full = size[1] * w / size[0]
    spare = full - h
    top = TALL_BIAS * spare
    if faces:
        # A cascade's box runs from the brow to the chin and its size wanders (the profile cascade draws the
        # same face a third larger), so the hair is taken to end one box above it. On the 12/18 clips that
        # leaves the 35% window alone or lifts it a little; it is there for a head nearer the top than usual.
        head = min(y - 1.0 * b for y, b in faces) * full - 0.04 * h
        chin = max(y + 1.4 * b for y, b in faces) * full
        top = min(top, max(0.0, head))
        if chin > top + h:                  # a face low in the picture: down, but never into a head
            top = max(top, min(chin - h, max(0.0, head)))
    return int(round(max(0.0, min(spare, top))))


def scene_frames(src: Path, seconds: float, out_dir: Path, fps: int = 30) -> dict | None:
    """A Muse image/video as panel-sized frames.

    Images are held for the whole line.  Videos are cut to the line (see clip_window):
    the middle of a longer clip, or a slightly slowed short clip held on its last frame.
    A picture taller than the panel is cropped above its middle so heads stay whole (crop_top).
    The clip's own sound is dropped - the narration and sfx carry the audio.
    """
    if not _decodable(src):
        print(f"  muse: {src.name} is not a decodable image/video - scene keeps its fallback")
        return None
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("f_*.jpg"):
        old.unlink()
    w, h = PANEL
    duration = max(0.1, seconds + 0.3)
    still = src.suffix.lower() in (".jpg", ".jpeg", ".png")
    start, slow = (0.0, 1.0) if still else clip_window(_clip_seconds(src), duration)
    size = _picture_size(src)
    tall = bool(size) and size[0] * h < size[1] * w
    used = duration / slow
    top = crop_top(size, _face_boxes(src, [0.0] if still else [start + used * f for f in (0.15, 0.5, 0.85)])
                   if tall else [])
    crop = f"crop={w}:{h}" if top is None else f"crop={w}:{h}:(iw-{w})/2:{top}"
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase,{crop},fps={fps}")
    if still:
        # -t belongs to the looped input as well as the output: a corrupt image
        # otherwise makes ffmpeg retry the same packet forever.
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-framerate", str(fps),
               "-t", f"{duration:.2f}", "-i", str(src), "-vf", vf,
               "-q:v", "4", str(out_dir / "f_%04d.jpg")]
    else:
        speed = f"setpts={slow:.3f}*PTS," if slow > 1.0 else ""
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start:.2f}", "-i", str(src), "-an",
               "-vf", speed + vf + f",tpad=stop_mode=clone:stop_duration={duration:.2f}",
               "-t", f"{duration:.2f}", "-q:v", "4", str(out_dir / "f_%04d.jpg")]
    try:
        subprocess.run(cmd, check=True, timeout=30, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as ex:
        print(f"  muse: frames failed for {src.name}: {ex}")
        return None
    n = len(list(out_dir.glob("f_*.jpg")))
    # '재연': generated re-enactment, not footage of the real event.
    return {"dir": str(out_dir), "n": n, "id": f"muse-{src.stem}", "url": "", "by": "",
            "tag": "재연", "source": "muse"} if n else None
