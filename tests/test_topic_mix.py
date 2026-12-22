import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
import rules

RULE, STORY = "소재형: 제도설명 (답: 과태료)", "소재형: 이야기 (답: 손편지)"


class RuleTopicGap(unittest.TestCase):
    def flagged(self, before: list[str], now: str) -> bool:
        with tempfile.TemporaryDirectory() as td:
            for k, brief in enumerate(before + [now]):
                (Path(td) / f"2027-01-{k + 1:02d}-0700.json").write_text(json.dumps({"brief": brief}), encoding="utf-8")
            path = Path(td) / f"2027-01-{len(before) + 1:02d}-0700.json"
            return any("explained a rule" in p for p in rules.series_problems(path, {"brief": now}))

    def test_one_in_nine(self):
        self.assertTrue(self.flagged([RULE] + [STORY] * 7, RULE))
        self.assertFalse(self.flagged([RULE] + [STORY] * 8, RULE))

    def test_stories_and_old_scripts_are_free(self):
        self.assertFalse(self.flagged([RULE] * 3, STORY))
        self.assertFalse(self.flagged(["레인: 사건"] * 3, RULE))

    def test_line_is_required(self):
        self.assertEqual("", rules.topic_kind({"brief": "소재형: 이야기"}))   # the answer has to be named
        script = json.loads((REPO / "scripts" / "2026-12-22-1800.json").read_text(encoding="utf-8"))
        script["brief"] = str(script["brief"]).replace("소재형", "")
        missing = lambda: any("소재형" in p for p in rules.lint(script))
        self.assertTrue(missing())
        script["brief"] = str(script["brief"]) + "\n**소재형:** 이야기 (답: 배민이 얹어 준 배달료)"
        self.assertFalse(missing())


if __name__ == "__main__":
    unittest.main()
