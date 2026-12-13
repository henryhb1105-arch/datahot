import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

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


class SourceHealthTests(unittest.TestCase):
    def test_source_rows_name_the_fetch_failure_and_last_success(self):
        self.assertEqual(
            build_site.source_health_text({
                "fails": 6, "error": "HTTP Error 429: Too Many Requests",
                "last_ok": "2026-12-09T02:39:11+08:00",
            }),
            "抓取被限流 · 上次成功 12-09",
        )
        self.assertEqual(
            build_site.source_health_text({
                "fails": 121, "error": "HTTP Error 404: Not Found",
                "last_ok": "2026-10-20T06:28:30+08:00",
            }),
            "抓取地址返回 404 · 上次成功 10-20",
        )


if __name__ == "__main__":
    unittest.main()
