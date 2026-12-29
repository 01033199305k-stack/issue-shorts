import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import channel_report as cr


def row(title, views, stay, subs="0"):
    return ["0:25", title, views, "7.4%", "500", "7.1%", "105.9%", subs, "2.0%", "46", "1.3%", "16", "5.7%", "0", "0.0%", stay]


class Table(unittest.TestCase):
    def test_reads_every_row_with_or_without_a_footer(self):
        page = "\n".join(["조회수", "합계", "1,500"] + row("계산서 #shorts", "1,000", "72.8%", "\u22121") + row("합의금 #shorts", "500", "\u2014"))
        for tail in ("", "\n상위 50개 결과를 표시하는 중입니다."):
            got = cr.rows(page + tail)
            self.assertEqual({"계산서 #shorts", "합의금 #shorts"}, set(got))
            self.assertEqual((1000, 500, 105.9, -1, 46, 16, 0, 72.8), tuple(got["계산서 #shorts"].values()))
            self.assertIsNone(got["합의금 #shorts"]["stay"])

    def test_windows_are_added_and_rates_weighted_by_views(self):
        a, b = cr.rows("\n".join(row("가", "1,000", "80.0%", "2"))), cr.rows("\n".join(row("가", "3,000", "40.0%", "1")))
        got = cr.add_up([a, b])["가"]
        self.assertEqual((4000, 3, 50.0), (got["views"], got["subs"], got["stay"]))
        self.assertIsNone(cr.add_up([cr.rows("\n".join(row("나", "10", "\u2014")))])["나"]["stay"])

    def test_two_week_windows_leave_no_gap(self):
        w = cr.windows(dt.date(2026, 12, 1), dt.date(2026, 12, 30))
        self.assertEqual([dt.date(2026, 12, 1), dt.date(2026, 12, 15), dt.date(2026, 12, 29)], [a for a, _ in w])
        self.assertEqual([a for a, _ in w][1:] + [dt.date(2026, 12, 30)], [b for _, b in w])
        self.assertEqual([], cr.windows(dt.date(2026, 12, 30), dt.date(2026, 12, 30)))


if __name__ == "__main__":
    unittest.main()
