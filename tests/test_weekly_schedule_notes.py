import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
import build_site
from weekly_brief import weekly_schedule_notes


class WeeklyScheduleNoteTests(unittest.TestCase):
    def test_current_week_is_not_treated_as_missing_and_gaps_keep_their_reasons(self):
        notes = weekly_schedule_notes(
            ["2026-W42", "2026-W47", "2026-W49"],
            {
                "2026-W43": {"reason": "signals_invalid:model_error:HTTPError:HTTP Error 401: Unauthorized"},
                "2026-W46": {"reason": "personal_invalid:$.for_you[0].insight: early signal overstates the trend"},
            },
            datetime(2026, 12, 13, 17, 50, tzinfo=timezone(timedelta(hours=8))),
        )
        text = "\n".join(notes)
        self.assertIn("2026-W50", text)
        self.assertIn("2026-W49", text)
        self.assertIn("2026-W43：生成简报时鉴权失败", text)
        self.assertIn("2026-W44：没有留存当周材料或成稿", text)
        self.assertIn("2026-W45：没有留存当周材料或成稿", text)
        self.assertIn("2026-W46：信号已整理，个人简报未通过事实校验", text)
        self.assertNotIn("2026-W50：没有", text)


    def test_monday_before_eight_shows_completed_week_as_pending(self):
        for stamp in ("2026-12-14T00:01:00+08:00", "2026-12-14T07:59:00+08:00",
                      "2026-12-13T23:59:00+00:00"):
            with self.subTest(stamp=stamp):
                notes = weekly_schedule_notes(
                    ["2026-W49"], {"2026-W50": {"reason": "401"}}, datetime.fromisoformat(stamp),
                )
                self.assertIn("2026-W50 尚未到计划发布时间（2026-12-14 周一 08:00）", notes[0])
                self.assertIn("最新已发布：2026-W49", notes[0])
                self.assertFalse(any(note.startswith("2026-W50：") for note in notes))

    def test_monday_at_eight_reports_absent_week_and_cache_reason(self):
        for stamp in ("2026-12-14T08:00:00+08:00", "2026-12-14T08:01:00+08:00"):
            with self.subTest(stamp=stamp):
                now = datetime.fromisoformat(stamp)
                notes = weekly_schedule_notes(["2026-W49"], {"2026-W50": {"reason": "401"}}, now)
                self.assertIn("2026-W51 尚未到计划发布时间（2026-12-21 周一 08:00）", notes[0])
                self.assertIn("最新已发布：2026-W49", notes[0])
                self.assertIn("2026-W50：生成简报时鉴权失败，重试后仍没有成稿。", notes)
                unknown = weekly_schedule_notes(["2026-W48"], {}, now)
                for week in ("2026-W49", "2026-W50"):
                    self.assertIn(f"{week}：已到计划发布时间，截至本次更新没有成稿发布。", unknown)

    def test_published_week_is_not_a_gap_and_iso_year_boundary_is_respected(self):
        now = datetime.fromisoformat("2027-01-04T08:01:00+08:00")
        notes = weekly_schedule_notes(["2026-W53", "2026-W99"], {"2026-W53": {"reason": "401"}}, now)
        self.assertIn("2027-W01 尚未到计划发布时间（2027-01-11 周一 08:00）", notes[0])
        self.assertIn("最新已发布：2026-W53", notes[0])
        self.assertEqual(len(notes), 1)

    def test_first_issue_empty_state_names_unpublished_week(self):
        now = datetime.fromisoformat("2026-12-14T08:01:00+08:00")
        notes = weekly_schedule_notes([], {}, now)
        self.assertIn("暂无已发布周报", notes[0])
        self.assertIn("2026-W50：已到计划发布时间，截至本次更新没有成稿发布。", notes)


class SourceHealthTests(unittest.TestCase):
    def test_source_rows_name_the_fetch_failure_and_last_success(self):
        limited = {
            "fails": 6, "error": "HTTP Error 429: Too Many Requests",
            "last_ok": "2026-12-09T02:39:11+08:00",
        }
        missing = {
            "fails": 121, "error": "HTTP Error 404: Not Found",
            "last_ok": "2026-10-20T06:28:30+08:00",
        }
        for utc, limited_date, missing_date in (
            ("2026-12-31T15:59:59+00:00", "12-09", "10-20"),
            ("2026-12-31T16:00:00+00:00", "2026-12-09", "2026-10-20"),
        ):
            with self.subTest(utc=utc), patch.object(build_site, "datetime", wraps=datetime) as clock:
                clock.now.side_effect = datetime.fromisoformat(utc).astimezone
                self.assertEqual(build_site.source_health_text(limited), f"抓取被限流 · 上次成功 {limited_date}")
                self.assertEqual(build_site.source_health_text(missing), f"抓取地址返回 404 · 上次成功 {missing_date}")


if __name__ == "__main__":
    unittest.main()
