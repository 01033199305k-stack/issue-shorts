"""Upload checked Muse scenes to the release the renderer is waiting for.

Examples:
    # Tell the renderer Muse has started (do this before generating):
    python tools/muse_upload.py --key 2026-12-14-1800 --start-only

    # Upload finished, checked scenes; done.json is created and sent last:
    python tools/muse_upload.py --key 2026-12-14-1800 scene_03.jpg scene_07.mp4

    # Or upload every supported scene in a folder:
    python tools/muse_upload.py --key 2026-12-14-1800 --folder ./muse-2026-12-14-1800

Authentication is delegated to the already-signed-in GitHub CLI (`gh`).
This helper never reads, prints, or stores a token.
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = os.environ.get("MUSE_UPLOAD_REPO") or "01033199305k-stack/issue-shorts"
KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
SCENE_RE = re.compile(r"^scene_(\d{2})\.(jpg|png|mp4)$")


def gh_exe() -> str:
    hits = glob.glob(os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\GitHub.cli_*\bin\gh.exe"))
    return hits[0] if hits else "gh"


def gh(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([gh_exe(), *args, "-R", REPO], capture_output=True, text=True, encoding="utf-8")


def _fail(action: str, result: subprocess.CompletedProcess) -> RuntimeError:
    # gh errors can be long; keep the useful tail and never echo command input.
    detail = (result.stderr or result.stdout or "").strip().splitlines()
    return RuntimeError(f"{action} 실패" + (f": {detail[-1][:240]}" if detail else ""))


def ensure_release(key: str) -> str:
    tag = f"muse-{key}"
    if gh("release", "view", tag, "--json", "tagName").returncode == 0:
        return tag
    r = gh("release", "create", tag, "--prerelease", "--title", f"Muse 장면 {key}",
           "--notes", "썰가챠 Muse 생성·검수 장면 (렌더링이 받아 쓰고 며칠 뒤 지워짐)")
    if r.returncode != 0:
        # Another uploader may have created it between view and create.
        if gh("release", "view", tag, "--json", "tagName").returncode != 0:
            raise _fail(f"{tag} 릴리스 만들기", r)
    return tag


def upload_json(tag: str, name: str, payload: dict) -> None:
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / name
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        r = gh("release", "upload", tag, str(path), "--clobber")
    if r.returncode != 0:
        raise _fail(f"{tag}/{name} 올리기", r)
    print(f"{tag}/{name} 올림")


def validate_scenes(paths: list[Path]) -> list[Path]:
    seen = {}
    for path in paths:
        m = SCENE_RE.match(path.name)
        if not m:
            raise ValueError(f"장면 파일 이름은 scene_XX.jpg|png|mp4 여야 합니다: {path.name}")
        if not path.is_file() or path.stat().st_size == 0:
            raise ValueError(f"비어 있거나 없는 장면 파일입니다: {path}")
        index = int(m.group(1))
        if index in seen:
            raise ValueError(f"같은 장면이 두 개입니다: {seen[index].name}, {path.name}")
        seen[index] = path
    return [seen[i] for i in sorted(seen)]


def upload(key: str, scenes: list[Path], start_only: bool = False) -> None:
    if not KEY_RE.fullmatch(key or ""):
        raise ValueError(f"회차 key 형식이 올바르지 않습니다: {key!r}")
    scenes = validate_scenes(scenes)
    if not start_only and not scenes:
        raise ValueError("올릴 장면이 없습니다. 시작 표시만 하려면 --start-only 를 쓰세요.")

    tag = ensure_release(key)
    upload_json(tag, "start.json", {"key": key, "source": "muse", "state": "started"})
    if start_only:
        return
    for path in scenes:
        r = gh("release", "upload", tag, str(path), "--clobber")
        if r.returncode != 0:
            raise _fail(f"{tag}/{path.name} 올리기", r)
        print(f"{tag}/{path.name} 올림")
    # done.json is deliberately last: the renderer stops waiting when it sees it.
    upload_json(tag, "done.json", {
        "key": key,
        "source": "muse",
        "state": "done",
        "scenes": [p.name for p in scenes],
    })


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="검수한 Muse 장면을 muse-<key> 릴리스에 올립니다.")
    ap.add_argument("--key", required=True, help="대본 회차 key (예: 2026-12-14-1800)")
    ap.add_argument("--folder", type=Path, help="scene_XX.jpg|png|mp4 파일이 있는 폴더")
    ap.add_argument("--start-only", action="store_true", help="start.json만 올려 렌더러에 작업 시작을 알립니다")
    ap.add_argument("scenes", nargs="*", type=Path, help="올릴 scene_XX.jpg|png|mp4 파일")
    args = ap.parse_args(argv)

    scenes = list(args.scenes)
    if args.folder:
        if not args.folder.is_dir():
            ap.error(f"폴더가 없습니다: {args.folder}")
        scenes += [p for p in sorted(args.folder.iterdir()) if SCENE_RE.match(p.name)]
    try:
        upload(args.key, scenes, start_only=args.start_only)
    except (ValueError, RuntimeError) as ex:
        print(str(ex), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
