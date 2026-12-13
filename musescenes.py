"""Muse-generated scenes for hard-to-source moments in a script.

Claude marks a segment with ``visual.muse`` when generic stock or an
illustration would show the wrong person, place, or Korean prop.  Muse
creates and checks the replacement image/video, then uploads it to a
prerelease tagged ``muse-<script-key>``:

    start.json                  uploaded as soon as work starts
    scene_XX.jpg|png|mp4        one asset per marked segment
    done.json                   uploaded last

The renderer only waits for scripts that actually contain a Muse scene.
If Muse is late, unavailable, or an asset cannot be decoded, that segment
keeps its normal Grok/photo/stock/illustration fallback, so a publishing
slot is never held hostage by this optional quality layer.

Wait limits can be tuned without a code change:
``MUSE_START_WAIT_MIN`` (default 20) and ``MUSE_DONE_WAIT_MIN`` (default 40).
``MUSE_POLL_SECONDS`` is mainly useful for tests and local previews.
"""
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_SLUG = os.environ.get("GITHUB_REPOSITORY") or "01033199305k-stack/issue-shorts"
PANEL = (1080, 960)
ASSET_RE = re.compile(r"^scene_(\d{2})\.(jpg|png|mp4)$")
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


def wanted(script: dict) -> list[int]:
    """Segment indexes Claude marked for a Muse-generated scene."""
    out = []
    for i, seg in enumerate(script.get("segments", [])):
        muse = ((seg.get("visual") or {}).get("muse") or {})
        if isinstance(muse, dict) and str(muse.get("prompt") or "").strip():
            out.append(i)
    return out


def kinds(script: dict) -> dict[int, str]:
    out = {}
    for i in wanted(script):
        muse = script["segments"][i]["visual"]["muse"]
        out[i] = muse.get("kind") if muse.get("kind") in ("image", "video") else "image"
    return out


def choose_assets(names, want: list[int], kind_by_index: dict[int, str] | None = None) -> dict[int, str]:
    """Pick at most one release asset per wanted segment.

    A matching kind wins when both an image and a video were uploaded for
    the same scene; otherwise any supported asset is accepted so a useful
    scene is not discarded over a filename/kind mismatch.
    """
    kind_by_index = kind_by_index or {}
    by_index: dict[int, list[str]] = {}
    for name in names or []:
        m = ASSET_RE.match(str(name))
        if not m:
            continue
        i = int(m.group(1))
        if i in want:
            by_index.setdefault(i, []).append(str(name))

    chosen = {}
    for i, candidates in by_index.items():
        preferred = ("mp4", "jpg", "png") if kind_by_index.get(i) == "video" else ("jpg", "png", "mp4")
        chosen[i] = min(candidates, key=lambda n: preferred.index(n.rsplit(".", 1)[-1]))
    return chosen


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


def fetch(key: str, script: dict, out_dir: Path) -> dict[int, Path]:
    """Download Muse assets for this script, or {} when none arrive in time."""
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
        waited = time.monotonic() - t0
        if "done.json" in names:
            break
        if "start.json" not in names and waited > start_wait:
            print(f"  muse: no scenes started for {key} in {start_wait / 60:g} min - scenes keep their usual pictures")
            return {}
        if waited > done_wait:
            ready = choose_assets(names, want, kinds(script))
            print(f"  muse: not finished after {done_wait / 60:g} min - using the {len(ready)} scenes there")
            break
        time.sleep(_poll_seconds())

    chosen = choose_assets(
        {a.get("name") for a in (rel or {}).get("assets", [])}, want, kinds(script))
    assets = {a.get("name"): a for a in (rel or {}).get("assets", [])}
    out_dir.mkdir(parents=True, exist_ok=True)
    got = {}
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


def scene_frames(src: Path, seconds: float, out_dir: Path, fps: int = 30) -> dict | None:
    """A Muse image/video as panel-sized frames.

    Images are held for the whole line.  Videos are held on their last frame
    when the narration runs longer than the generated clip.
    """
    if not _decodable(src):
        print(f"  muse: {src.name} is not a decodable image/video - scene keeps its fallback")
        return None
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("f_*.jpg"):
        old.unlink()
    w, h = PANEL
    duration = max(0.1, seconds + 0.3)
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={fps}")
    if src.suffix.lower() in (".jpg", ".jpeg", ".png"):
        # -t belongs to the looped input as well as the output: a corrupt image
        # otherwise makes ffmpeg retry the same packet forever.
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-framerate", str(fps),
               "-t", f"{duration:.2f}", "-i", str(src), "-vf", vf,
               "-q:v", "4", str(out_dir / "f_%04d.jpg")]
    else:
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-t", f"{duration:.2f}",
               "-vf", vf + f",tpad=stop_mode=clone:stop_duration={duration:.2f}",
               "-q:v", "4", str(out_dir / "f_%04d.jpg")]
    try:
        subprocess.run(cmd, check=True, timeout=30, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as ex:
        print(f"  muse: frames failed for {src.name}: {ex}")
        return None
    n = len(list(out_dir.glob("f_*.jpg")))
    # '재연': generated re-enactment, not footage of the real event.
    return {"dir": str(out_dir), "n": n, "id": f"muse-{src.stem}", "url": "", "by": "",
            "tag": "재연", "source": "muse"} if n else None
