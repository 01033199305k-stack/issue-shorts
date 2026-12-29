import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
import rules


def script(title="결국 골퍼들이 받은 계산서", end="물건 (계산서)", kid="아니오", more=""):
    lines = ([f"제목끝: {end}"] if end else []) + ([f"아이: {kid}"] if kid else []) + [more]
    return {"brief": "\n".join(lines), "youtube": {"title": f"{title} #shorts"}}


def series(before: list[dict], now: dict, slot="0700") -> list[str]:
    with tempfile.TemporaryDirectory() as td:
        for k, d in enumerate(before):
            (Path(td) / f"2027-01-{k + 1:02d}-0700.json").write_text(json.dumps(d), encoding="utf-8")
        return rules.series_problems(Path(td) / f"2027-01-{len(before) + 1:02d}-{slot}.json", now)


KID = script(kid="예 (112에 짜장면을 시킴)")
MONEY = script("100% 피해자도 15만 원이라는 합의금", "돈 (합의금)")


class AmountTitles(unittest.TestCase):
    def flagged(self, before, now):
        return any("ended on an amount" in p for p in series(before, now))

    def test_one_in_six(self):
        self.assertTrue(self.flagged([MONEY] + [KID] * 4, MONEY))
        self.assertFalse(self.flagged([MONEY] + [KID] * 5, MONEY))
        self.assertFalse(self.flagged([MONEY] * 5, KID))

    def test_scripts_without_the_line_are_judged_by_the_title(self):
        self.assertTrue(self.flagged([script("챔스 못 가면 깎이는 맨유 선수들의 연봉", "")], MONEY))

    def test_the_line_alone_counts(self):
        unlisted = script("커닝 잡으면 5억 준다는 신고 사례", "돈 (신고 사례)")      # a last word the pattern does not know
        self.assertFalse(rules.MONEY_END.search(rules.plain_title(unlisted)))
        self.assertTrue(self.flagged([unlisted], MONEY))
        self.assertTrue(self.flagged([MONEY], unlisted))

    def test_skipped_slots_are_not_counted(self):
        self.assertTrue(self.flagged([MONEY] + [KID] * 4 + [{"skip": True}], MONEY))

    def test_which_last_words_are_amounts(self):
        ends = lambda t: bool(rules.MONEY_END.search(rules.plain_title(script(t))))
        for t in ("우회전한 앞차의 6만 원", "체납자 옷방의 9억", "서울대 정시 40점", "도미노 피자 진짜 가격", "공짜 달력의 몸값", "알바생이 받은 천만 원",
                  "5억 준다는 수능 포상금", "직원이 받게 된 돈", "외벌이 남편의 용돈", "앞차의 6만 원?"):
            self.assertTrue(ends(t), t)
        for t in ("3만 명 앞에서 노래한 직원", "아이가 옮긴 병원", "200만 원 아낀 집의 입찰표", "새로 만든 부서", "9살이 남긴 쪽지",
                  "상사의 나잇값", "20년 만에 만난 사돈", "직원 25명", "바닥에 쏟은 소금"):
            self.assertFalse(ends(t), t)

    def test_an_amount_cannot_be_called_something_else(self):
        wrong = script("100% 피해자도 15만 원이라는 합의금", "물건 (합의금)")
        self.assertTrue(any("ends on an amount" in p for p in rules.lint({**wrong, "segments": []})))
        self.assertTrue(self.flagged([MONEY], wrong))


    def test_the_word_has_to_be_in_the_title(self):
        said = lambda title, end: any("title's last word" in p and "names" in p for p in rules.lint({**script(title, end), "segments": []}))
        self.assertTrue(said("손님이 화낸 이유", "물건 (계산서)"))
        self.assertTrue(said("계산서에 손님이 화낸 이유", "물건 (계산서)"))
        self.assertFalse(said("깨 하나로 환불 막았다는 제육 사진", "물건 (제육사진)"))

    def test_shapes_of_the_line(self):
        read = lambda line: (rules.title_end({"brief": line}), rules.title_end_word({"brief": line}))
        for line in ("제목끝: 물건 (계산서)", "- **제목끝:** 물건 (계산서)", "**제목끝**: 물건(계산서)", "제목끝 : `물건` (계산서)"):
            self.assertEqual(("물건", "계산서"), read(line), line)
        self.assertEqual(("", ""), read("제목끝: 물건들 (계산서)"))
        self.assertEqual(("물건", ""), read("제목끝: 물건\n(계산서)"))


class ChildStories(unittest.TestCase):
    def flagged(self, before, now):
        return any("no child story" in p for p in series(before, now))

    def test_every_sixth_at_least(self):
        plain = script()
        self.assertTrue(self.flagged([KID] + [plain] * 5, plain))
        self.assertFalse(self.flagged([KID] + [plain] * 4, plain))
        self.assertFalse(self.flagged([plain] * 5, KID))

    def test_a_reason_lets_it_through(self):
        self.assertFalse(self.flagged([script()] * 5, script(more="아이없음: 어린이집 식판 편은 본문을 못 읽었고 계곡 구조 편은 사망 사건이라 뺌")))
        for more in ("아이없음: ", "아이없음: 없음", "아이없음: 위와 같음"):
            self.assertTrue(self.flagged([script()] * 5, script(more=more)), more)

    def test_not_asked_of_urgent_scripts_drafts_or_a_new_folder(self):
        asked = lambda before, now, slot="0700": any("no child story" in p for p in series(before, now, slot))
        self.assertTrue(asked([script()] * 5, script()))
        self.assertFalse(asked([script()] * 5, script(), "u0930"))
        self.assertFalse(asked([script()] * 5, {"segments": [{"text": "제목"}]}))
        self.assertFalse(asked([script()] * 4, script()))

    def test_shapes_of_the_line(self):
        for line in ("아이: 예 (짜장면)", "- **아이:** 예 (짜장면)", "**아이**: 예(짜장면)", "1. 아이 : 예 — 짜장면을 시킴"):
            self.assertIs(True, rules.kid_story({"brief": "화제: 없음\n" + line}), line)
        for line in ("아이: 아니오", "아이: 아니요", "**아이**: 아니오"):
            self.assertIs(False, rules.kid_story({"brief": line}), line)
        self.assertIsNone(rules.kid_story({"brief": "댓글거리: 우리 아이: 예 (편식)"}))

    def test_yes_has_to_say_what_the_child_did(self):
        self.assertIsNone(rules.kid_story(script(kid="예")))
        self.assertIsNone(rules.kid_story(script(kid="")))
        self.assertIs(False, rules.kid_story(script()))
        self.assertIsNone(rules.kid_story({"brief": "아이없음: 후보 둘 다 사망 사건"}))


class LinesAreRequired(unittest.TestCase):
    def test_missing_lines(self):
        said = lambda d: [w for w in ("'제목끝:'", "'아이:'") if any(w in p for p in rules.lint({**d, "segments": []}))]
        self.assertEqual(["'제목끝:'", "'아이:'"], said(script(end="", kid="")))
        self.assertEqual([], said(script()))


if __name__ == "__main__":
    unittest.main()
