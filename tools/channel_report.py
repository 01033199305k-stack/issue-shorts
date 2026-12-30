"""스튜디오의 영상별 수치를 대본과 맞춰, 무엇이 다른 편이 잘됐는지 본다 (사용자 PC 전용, 읽기만 한다).

    python tools/channel_report.py                      # 최근 4주
    python tools/channel_report.py --since 2026-12-30   # 이 날부터 공개한 편

Aside 브라우저에 썰가챠 계정 프로필 창이 열려 있어야 한다. 스튜디오 표는 상위 50편까지만 보여 줘서 2주씩 나눠 읽고
더한다. 하루 전까지의 수치다 (오늘 공개한 편은 아직 없다).

읽는 법: 편마다 소재도 시기도 다르다. 같은 시기 편끼리만 비교하고, 한쪽이 10편이 안 되면 결론을 내지 않는다.
2026-12-30 ROUTINE 절(제목끝·아이)은 이 표로 다시 잰다.
"""
import argparse
import datetime as dt
import json
import os
import re
import statistics as st
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import rules

CHANNEL = "UCtboT_eIViVbTQt-k-TDKtw"
# 표의 칸 순서는 스튜디오가 정한다. 합계가 있는 칸은 '값 | 비중%' 두 칸씩이고, 평균 조회율과 계속 시청함은 한 칸이다.
METRICS = ("VIEWS ENGAGED_VIEWS AVERAGE_WATCH_PERCENTAGE SUBSCRIBERS_NET_CHANGE RATINGS_LIKES COMMENTS SHARINGS "
           "SHORTS_FEED_IMPRESSIONS_VTR").split()
HEADER = "조회수 | 유효 조회수 | 평균 조회율 | 구독자 | 좋아요 | 추가된 댓글 수 | 공유 | 계속 시청함"
CELLS = {"views": 0, "engaged": 2, "watched": 4, "subs": 5, "likes": 7, "comments": 9, "shares": 11, "stay": 13}


def number(cell: str) -> float | None:
    digits = re.sub(r"[,%+]", "", cell).replace("\u2212", "-").strip()
    return float(digits) if re.fullmatch(r"-?\d+(\.\d+)?", digits) else None


def rows(page: str) -> dict[str, dict]:
    """화면 글자(줄마다 한 칸)에서 영상별 수치. '0:25' 다음이 제목, 그 뒤 14칸이 수치다."""
    cells = [c.strip() for c in page.splitlines() if c.strip()]
    found = {}
    for i, c in enumerate(cells):
        if re.fullmatch(r"\d+:\d\d", c) and i + 15 < len(cells):
            got = {k: number(cells[i + 2 + n]) for k, n in CELLS.items()}
            if got["views"] is not None:
                found[cells[i + 1]] = got
    return found


def add_up(parts: list[dict[str, dict]]) -> dict[str, dict]:
    """2주씩 읽은 표를 더한다. 비율 두 칸은 조회수로 무게를 줘서 평균한다."""
    total = {}
    for part in parts:
        for title, r in part.items():
            t = total.setdefault(title, {k: 0.0 for k in CELLS} | {"stay_w": 0.0, "watched_w": 0.0})
            for k in ("views", "engaged", "subs", "likes", "comments", "shares"):
                t[k] += r[k] or 0
            for k in ("stay", "watched"):
                if r[k] is not None:
                    t[k] += r[k] * r["views"]
                    t[k + "_w"] += r["views"]
    for t in total.values():
        for k in ("stay", "watched"):
            w = t.pop(k + "_w")
            t[k] = t[k] / w if w else None
    return total


def windows(since: dt.date, until: dt.date) -> list[tuple[dt.date, dt.date]]:
    out = []
    while since < until:
        out.append((since, min(since + dt.timedelta(days=14), until)))
        since = out[-1][1]
    return out


def read_window(span: tuple[dt.date, dt.date], account: str) -> dict[str, dict]:
    ms = [int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp() * 1000) for d in span]
    url = (f"https://studio.youtube.com/channel/{CHANNEL}/analytics/tab-overview/period-{ms[0]},{ms[1]}/explore?entity_type=CHANNEL"
           f"&entity_id={CHANNEL}&time_period={ms[0]}%2C{ms[1]}&explore_type=TABLE_AND_CHART&metric=VIEWS&granularity=DAY&"
           + "&".join(f"t_metrics={m}" for m in METRICS)
           + "&dimension=VIDEO&o_column=VIEWS&o_direction=ANALYTICS_ORDER_DIRECTION_DESC")
    # 탭을 닫지 않는다: 마지막 탭이면 프로필 창까지 닫혀 네이버 클립 루틴이 멈춘다 (2026-12-29)
    code = (f"const p=await openTab({json.dumps(url)}); let t='',n=-1; for(let i=0;i<22;i++){{await sleep(1200); "
            "t=await p.evaluate(()=>document.body.innerText); const c=(t.match(/\\n\\d+:\\d\\d\\n/g)||[]).length; "
            "if(c>0&&c===n)break; n=c;} console.log('PAGE'+JSON.stringify(t));")
    exe = Path(os.environ["LOCALAPPDATA"]) / "Aside/CLI/current/aside.exe"
    r = subprocess.run([str(exe), "repl", "--account", account, code], capture_output=True, encoding="utf-8", errors="replace", timeout=90)
    page = next((ln[4:] for ln in r.stdout.splitlines() if ln.startswith("PAGE")), "")
    if not page:
        raise SystemExit("스튜디오를 못 읽었습니다. Aside 에서 썰가챠 계정 프로필 창을 열고 다시 돌리세요.\n" + (r.stdout + r.stderr)[-400:])
    text = json.loads(page)
    if HEADER not in " | ".join(c.strip() for c in text.splitlines() if c.strip()):
        raise SystemExit(f"{span[0]} 표의 칸 순서가 달라졌습니다. HEADER 와 CELLS 를 화면에 맞추세요.")
    return rows(text)


def history() -> list[dict]:
    return json.loads((ROOT / "state/history.json").read_text(encoding="utf-8"))


def join(total: dict[str, dict], since: str) -> list[dict]:
    out = []
    for h in history():
        path = ROOT / "scripts" / f"{h['key']}.json"
        if h["key"] < since or h.get("title") not in total or not path.exists():
            continue
        s = json.loads(path.read_text(encoding="utf-8"))
        kid, brief = rules.kid_story(s), str(s.get("brief", ""))
        lane = re.search(r"레인:[ *`]*(우리얘기|사건)", brief)
        muse = len(h.get("muse_scenes") or [])
        out.append({"key": h["key"], "title": h["title"], **total[h["title"]], "회차": h["key"][-4:], "소재형": rules.topic_kind(s) or "-",
                    "제목끝": rules.title_end(s) or "-", "아이": "-" if kid is None else "예" if kid else "아니오",
                    "레인": lane[1] if lane else "-", "Muse 장면": "없음" if not muse else "1~2" if muse < 3 else "3 이상",
                    "아이없음": rules.no_kid_reason(s)})
    return out


def summary(videos: list[dict]) -> str:
    v = sum(x["views"] for x in videos) or 1
    stay = [x["stay"] for x in videos if x["stay"] is not None]
    return (f"{len(videos):3}편  조회 중앙값 {st.median(x['views'] for x in videos):6,.0f}  안 넘긴 비율 "
            + (f"{st.median(stay):4.1f}%" if stay else "   - ")
            + f"  좋아요 천 회당 {sum(x['likes'] for x in videos) / v * 1e3:4.1f}  구독 만 회당 {sum(x['subs'] for x in videos) / v * 1e4:4.2f}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--since", type=dt.date.fromisoformat, default=dt.date.today() - dt.timedelta(days=28))
    ap.add_argument("--account", default="u1", help="썰가챠 계정이 든 Aside 프로필")
    a = ap.parse_args()
    with ThreadPoolExecutor(2) as pool:
        parts = list(pool.map(lambda w: read_window(w, a.account), windows(a.since, dt.date.today() + dt.timedelta(days=1))))
    total = add_up(parts)
    videos = join(total, a.since.isoformat())
    if not videos:
        raise SystemExit("그 기간에 공개한 편의 수치가 아직 없습니다.")
    out = ROOT / "output" / "channel_report.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(videos, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{a.since} 부터  {summary(videos)}")
    for name in ("회차", "소재형", "제목끝", "아이", "레인", "Muse 장면"):
        print(f"\n[{name}]")
        for value in sorted({x[name] for x in videos}):
            print(f"  {value:6} {summary([x for x in videos if x[name] == value])}")
    dodged = [x["key"] for x in videos if x["아이없음"]]
    print(f"\n'아이없음'으로 넘어간 회차 {len(dodged)}편: {', '.join(dodged) or '-'}")
    # 표는 기간마다 상위 50편까지다: 빠지는 건 조회가 가장 낮은 편이라, 많이 빠지면 중앙값이 실제보다 높게 나온다
    lost = [h["key"] for h in history() if h["key"] >= a.since.isoformat() and h.get("video_id") and h.get("title") not in total]
    print(f"표에 없는 편 {len(lost)}편 (아직 집계 전이거나 비공개이거나 50위 밖): {', '.join(lost) or '-'}")
    best = sorted(videos, key=lambda x: -x["views"])
    print("\n[위 5편 / 아래 5편]")
    for x in best[:5] + best[5:][-5:]:
        print(f"  {x['key']} {x['views']:7,.0f}  {x['stay'] or 0:4.1f}%  {x['title'].replace(' #shorts', '')}")
    print(f"\n편별 수치: {out}")


if __name__ == "__main__":
    main()
