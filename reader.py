"""낯선 독자: 대본을 쓴 사람이 아닌, 취재 내용을 모르는 독자에게 '들리는 말'만 읽히고 알아들었는지 묻는다.

    python3 reader.py scripts/2026-12-21-0700.json               # 독자가 볼 질문지 (.claude/agents/stranger.md 가 실행)
    python3 reader.py scripts/2026-12-21-0700.json --save <<'EOF'
    점수: 6.5
    줄거리: ...
    모른 줄: 4 - ...
    EOF                                                           # 독자의 답을 대본의 "reader" 칸에 적는다

답이 JSON 이 아닌 이유: 중괄호와 따옴표가 든 명령은 Bash 도구의 안전 검사에 막힌다 (2026-12-20 시험에서 확인).

왜 필요한가 (2026-12-20): "뭐라는지모르겠음" 댓글이 달린 12/20 18시 대본에도 쓴 사람이 적은 '이해검사:' 줄이 있었다.
취재를 다 한 사람은 대본에 빠진 설명을 머릿속으로 채워서 읽는다. 그날 실행 기록을 보면 이해검사를 적은 뒤에
글자 수를 맞추느라 설명을 60자 잘라 냈고, 그 뒤로 다시 읽지 않았다. 그래서
- 질문은 취재를 모르는 쪽(새 하위 에이전트)이 답하고,
- 답은 질문지에 실린 말에 묶어 둔다: 한 글자라도 고치면 rules.py 가 다시 읽히라고 한다.

질문지에 실린 말과 읽힌 원고의 답은 cache/reader/<회차>.json 에 쌓는다. 대본 파일을 통째로 다시 만들어도(그림을
붙일 때), 앞 원고로 되돌려도 말이 같으면 그때 답이 그대로 통한다.

서드파티 모듈 없이 돈다 (클라우드 대본 루틴이 그대로 실행한다).
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

PASS = 7          # 2026-12-20 시험: 7점 이상 받은 네 편은 따로 들려준 네 독자에게 5.8~7.5점, 6~6.5점에 멈춘 다섯 편은 4.0~5.0점을 받았다
DRAFTS = 6        # 여기까지 읽혀도 PASS 를 못 넘으면 그중 가장 나은 원고를 통과시킨다 (한 이야기에 세 번, 각도나 소재를 바꿔 세 번)
KEPT = Path(__file__).resolve().parent / "cache" / "reader"      # .gitignore 의 cache/ - 저장소에 안 올라간다
HOW = "ROUTINE 3장 '낯선 독자 검사'"

QUOTES = "\"'“”‘’「」『』"

# 점수 눈금 (2026-12-20). 이야기를 모르는 독자 에이전트 넷이 39편에 매긴 평균에서 골라 반올림했다 (9.2, 8.0, 6.8, 4.8, 3.0).
# 마지막 마트 편만 다르다: 네 독자는 5.2 를 줬지만 실제 시청자가 "뭐라는지모르겠음" 이라고 해서 2 로 내려 잡았다.
GAUGE = [
    (9, "9살 아이가 방에 숨어서 경찰한테 짜장면 한 그릇 달라 함. / 근데 이게 장난 전화가 아니었음. / 통화 중에 집에 가족이 몇 명 있는지도 설명함. / "
        "아이가 진짜 하려던 말은 이거였음. / 아빠가 엄마를 때리려 한다는 신고였음. / 경찰은 3분 만에 도착해서 아빠를 입건함.",
     "한 사람에게 일어난 일 하나를 순서대로 말한다"),
    (8, "손님 둘이 감자탕 먹다 술을 더 시켰는데, / 신분증 달라니까 폰 사진을 내밂. / 직원이 사진으론 안 된다며 술을 거절함. / “저희는 술 마시려고 온 건데요” / "
        "그러곤 감자탕값도 안 내고 나갔다고. / 근데 여기서 반전. / 사장님은 예전에 위조 신분증에 속아 / 영업정지까지 당했던 거임.",
     "누가 무엇을 했는지가 줄마다 있다"),
    (7, "캐디피가 20년 새 8만 원대에서 15만 원이 됐음. / 넷이 나눠도 한 명당 3만 7500원임. / 결국 골퍼 64.2%가 캐디 필요 없다고 했음. / 골프장 절반 가까이가 캐디 없이 치게 바꿨는데, / "
        "근데 여기서 반전이 있음. / 캐디 없이 치는 팀한테 카트비를 / 2만에서 4만 원 더 받는 골프장이 있다고. / 캐디만 빠진 계산서임.",
     "숫자는 많아도 전부 같은 이야기를 밀고 간다"),
    (5, "4,759만 원이던 현대차 평균 차값이 / 5년 만에 5,703만 원이 됐음. / 현대차가 원가 줄이는 부서를 만든다고 함. / 중국이랑 원가 차이가 30%쯤 난다고. / 근데 여기서 반전, / "
        "현대차가 100원 팔 때 원가가 / 3년 새 79원에서 84원이 됐음. / “언제 소비자가를 줄인다고 했냐고”",
     "핵심 숫자를 머릿속으로 계산해야 하고, 따옴표 말이 누구 말인지 없다"),
    (3, "경상환자 합의금에 얹던 치료비가 5년 새 / 1조 3천억에서 1조 4100억이 됐는데, / 정작 다친 사람은 4% 줄었음. / 그래서 9월부터 경상환자는 / 앞으로 치료비 명목 돈을 못 받게 됐음. / "
        "“사지멀쩡하면 입원 못하게 해야함” / 근데 여기서 반전. / 3% 내려 준다던 자동차보험료는 / 보험사가 아직 이르다며 그대로임.",
     "풀어 주지 않은 보험 말에 조 단위 숫자가 겹친다. 제목의 '15만 원'은 끝까지 안 나온다"),
    (2, "남편이랑 마트 가기 힘들다는 글의 베스트 댓글. / “1시간도 아니고 3시간” / 입장 바꿔 보라는 댓글도 나옴. / “주말에 전자상가 3시간 쇼핑” / 근데 여기서 반전, / "
        "마트가 그 3시간을 노리고 있었음. / 매대 줄이고 쉼터 들인 이마트 3곳은 / 3시간 넘게 머무는 손님이 90.8% 늘었다고.",
     "무엇이 3시간인지, 누구 입장인지 말해 주지 않는다. 실제로 '뭐라는지모르겠음' 댓글이 달렸다"),
]

ASK = """너는 유튜브 쇼츠를 넘겨 보던 40대 시청자다. 이 채널도, 이 사건도, 요즘 화제도 모른다.
쇼츠는 25초 동안 빠른 목소리로 딱 한 번 지나간다. 글로 여러 번 읽으면 이해되는 것도 한 번 듣고는 놓친다.

알아듣기 점수의 눈금 (같은 길이의 쇼츠 여섯 편):
{gauge}

이제 방금 지나간 쇼츠다. 들린 말은 이게 전부다. [0]은 제목이고, (다른 목소리) 줄만 다른 사람 목소리다.

{lines}

1. 줄거리: 들은 말만으로 누가, 무슨 일로, 어떻게 됐는지 한두 문장으로 옮긴다. 상식으로 채우지 않는다. 안 나온 것은 "안 나옴"이라고 쓴다.
2. 모른 줄: 이야기를 놓치게 만든 줄을 크게 걸린 순서로 최대 3개. 이유는 보통 이 다섯 가지 중 하나다.
   누구 말·누구 얘기인지 모름 / 무엇을 센 숫자인지 모르거나 계산해야 함 / 처음 듣는 제도·업계 말 / 앞줄과 안 이어짐 / 제목이 말한 게 끝까지 안 나옴
   조사 기관·기간처럼 몰라도 따라가는 데 지장 없는 것은 적지 않는다.
3. 점수: 눈금의 여섯 편과 하나씩 견줘서 어느 것보다 알아듣기 쉽고 어느 것보다 어려운지 정한 뒤 1~10으로 매긴다 (소수점 가능). 소재가 재미있는지는 보지 않는다.

설명을 덧붙이지 말고 아래 모양으로만 답한다. 모른 줄은 한 줄에 하나씩 쓰고, 없으면 "모른 줄: 없음"이라고 쓴다.
점수: <숫자>
줄거리: <한두 문장>
모른 줄: <줄 번호> - <이유>"""


def question(script: dict) -> str:
    gauge = "\n".join(f"- {n}점: {text}\n  ({why})" for n, text, why in GAUGE)
    return ASK.format(gauge=gauge, lines=spoken(script))


def pure_quote(seg: dict) -> bool:
    """따옴표 말 하나로만 된 인용 화면인가 - 렌더러가 다른 목소리로 읽는다 (pipeline/render.py pure_quote 와 같은 기준)."""
    t = str(seg.get("text", "")).strip().rstrip(".!?… ")
    return seg.get("cap") == "quote" and len(t) > 2 and t[0] in QUOTES and t[-1] in QUOTES \
        and not any(c in QUOTES for c in t[1:-1])


def spoken(script: dict) -> str:
    return "\n".join(f"[{i}] " + ("(다른 목소리) " if pure_quote(s) else "") + str(s.get("text", "")).strip()
                     for i, s in enumerate(script.get("segments", [])))


def words_code(script: dict) -> str:
    """들리는 말의 지문. 그림·효과음을 고쳐도 그대로이고, 말이나 순서를 고치면 바뀐다."""
    return hashlib.sha1(re.sub(r"[^\S\n]+", " ", spoken(script)).encode("utf-8")).hexdigest()[:10]


FIELD = re.compile(r"^\W*(점수|줄거리|모른[ _]?줄)\W*?[:\uff1a]\s*(.*)$")


def parse_answer(text: str) -> dict:
    """독자의 답(점수·줄거리·모른 줄)을 대본에 적을 모양으로. 모양이 틀리면 ValueError."""
    score, story, lost, key = None, "", [], ""
    for line in text.splitlines():
        m = FIELD.match(line)
        if m:
            key, value = m.group(1), m.group(2).strip("*` ")
        elif key == "줄거리" and line.strip():                                # 줄거리를 두 줄로 쓴 경우
            value = line.strip()
        elif key.startswith("모른") and re.match(r"[-*•\s]*\[?\d", line):     # 둘째 줄부터 '모른 줄:' 없이 쓴 목록
            value = line.strip("-*• ")
        else:
            continue
        if key == "점수":
            n = re.match(r"(\d+(?:\.\d+)?)\s*(?:점|/\s*10)?\W*$", value)
            if not n or not 1 <= float(n.group(1)) <= 10:
                raise ValueError(f"점수는 1~10 숫자 하나여야 합니다: {value!r}")
            score = float(n.group(1))
        elif key == "줄거리":
            story = f"{story} {value}".strip()
        elif not re.match(r"(없음|없다|-*)\W*$", value):
            n = re.match(r"\[?(\d+)\]?(?:번\s*줄|번|줄)?[\s\-–—:|,.)]*(.*)", value)
            if not n or not n.group(2).strip():
                raise ValueError(f"모른 줄은 '4 - 이유' 모양이어야 합니다: {value!r}")
            lost.append({"line": int(n.group(1)), "why": n.group(2).strip()[:120]})
    if score is None:
        raise ValueError("'점수:' 줄이 없습니다")
    if len(story) < 10:
        raise ValueError("'줄거리:' 를 한두 문장으로 적어야 합니다")
    return {"score": score, "story": story[:400], "lost": lost}


def notes(path: Path) -> Path:
    return KEPT / f"{path.stem}.json"


def kept(path: Path) -> dict:
    """이 회차의 기록. asked = 마지막 질문지에 실린 말의 지문, read = 지금까지 읽힌 원고들의 답 (원고마다 하나)."""
    return json.loads(notes(path).read_text(encoding="utf-8")) if notes(path).exists() else {"asked": "", "read": []}


def settle(script: dict, read: list[dict]) -> None:
    """지금 말과 같은 원고의 답을 대본에 적는다. 없으면 마지막 답을 적어 두고 problems 가 다시 읽히라고 한다."""
    if read:
        now = words_code(script)
        mine = next((r for r in read if r["words"] == now), read[-1])
        script["reader"] = {**mine, "scores": [r["score"] for r in read]}


def save(script: dict, text: str, read: list[dict]) -> None:
    """새 답을 read 에 쌓고 대본에 적는다. 같은 말을 다시 물었으면 낮은 점수를 남긴다 (될 때까지 묻는 것을 막는다)."""
    got = {**parse_answer(text), "words": words_code(script)}
    same = next((i for i, r in enumerate(read) if r["words"] == got["words"]), None)
    if same is None:
        read.append(got)
    elif got["score"] < read[same]["score"]:
        read[same] = got
    settle(script, read)


def attach(path: Path, script: dict) -> None:
    """rules.py 가 부른다: 대본을 새로 만들어 쓰느라 지워졌거나 앞 원고로 되돌린 대본에 그 말의 답을 돌려놓는다."""
    before = script.get("reader")
    if not script.get("skip"):
        settle(script, kept(path)["read"])
    if script.get("reader") != before:
        write(path, script)


def write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def problems(script: dict) -> list[str]:
    """rules.py 가 부른다: 낯선 독자가 지금 이 말을 듣고 알아들었는가."""
    r = script.get("reader")
    try:
        score, words, scores = float(r["score"]), r["words"], [float(x) for x in r["scores"]]
        lost = " · ".join(f"[{x['line']}] {x['why']}" for x in r["lost"]) or "(줄 표시 없음)"
    except (TypeError, KeyError, ValueError):      # 칸이 없거나 손으로 적은 답
        return [f"no reader answer - nobody who doesn't know the story has read the spoken lines yet ({HOW})"]
    if words != words_code(script):
        return [f"the spoken lines changed after the stranger read them - call a new stranger ({HOW})"]
    if len(scores) > DRAFTS:    # 가장 나은 원고로 되돌린 뒤에도 말을 고쳐야 할 때가 있다 (제목 글자 수 등) - 한 번 더 읽히면 끝낸다
        return []
    need = PASS if len(scores) < DRAFTS else min(PASS, max(scores))
    if score < need:
        return [f"the stranger could not follow it: {score:g}/10, need {need:g} - lost at {lost} ({HOW})"]
    return []


def main() -> int:
    ap = argparse.ArgumentParser(description="낯선 독자 질문지와 답 저장")
    ap.add_argument("script")
    ap.add_argument("--save", action="store_true", help="표준 입력으로 받은 독자의 답을 대본에 적는다")
    a = ap.parse_args()
    path = Path(a.script)
    script = json.loads(path.read_text(encoding="utf-8"))
    if script.get("skip"):
        print("건너뛴 회차입니다")
        return 0
    note = kept(path)
    if not a.save:
        write(notes(path), {**note, "asked": words_code(script)})
        print(question(script))
        return 0
    if note["asked"] != words_code(script):
        print("질문지를 열지 않았거나, 연 뒤에 대본의 말이 바뀌었습니다. 질문지를 다시 열어 지금 말로 새로 답하세요.")
        return 1
    try:
        save(script, sys.stdin.read(), note["read"])
    except ValueError as e:
        print(f"답을 읽지 못했습니다: {e}")
        return 1
    write(path, script)
    write(notes(path), note)
    r = script["reader"]
    print(f"저장: {r['score']:g}/10 (읽힌 원고 {len(r['scores'])}개: {', '.join(f'{x:g}' for x in r['scores'])})")
    print("\n".join(problems(script)) or "통과")
    return 0


if __name__ == "__main__":
    for s in (sys.stdin, sys.stdout):
        s.reconfigure(encoding="utf-8")
    sys.exit(main())
