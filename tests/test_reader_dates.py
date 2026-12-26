import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
from article_time import article_time
from audio_home import audio_category, article_info
from lite_data import reason_break
from run_update import feed_dates
from source_controls import prefilter_entries
from source_dates import article_dates, repair_source_dates, source_stamp, verified_archive
from taxonomy import enrich_business_topics


class ReaderDates(unittest.TestCase):
    def test_original_wins_over_update_and_ingestion(self):
        evidence = article_dates('''
        <script type="application/ld+json">{"@graph":[
         {"@type":"BlogPosting","datePublished":"Nov 01, 2022","dateModified":"Dec 20, 2026"},
         {"@type":"VideoObject","datePublished":"2024-02-12"}]}</script>''')
        dates = source_stamp("2026-12-18", evidence, now=datetime(2026, 12, 26, tzinfo=timezone.utc))
        self.assertEqual(dates["published"], "2022-11-01T00:00:00+08:00")
        self.assertEqual(dates["source_modified"], "2026-12-20")
        self.assertEqual(article_time(dates).compact, "2022/11/01 发布")
        self.assertEqual(article_time(dates).full, "原文 2022-11-01")
        self.assertEqual(article_info(dates, {})["dateLabel"], "原文 2022-11-01")

    def test_local_wall_clock_preserves_publisher_day(self):
        now = datetime(2026, 12, 26, tzinfo=timezone.utc)
        naive = source_stamp(None, {"datePublished":"2026-12-25T18:12:02"}, now=now)
        utc = source_stamp(None, {"datePublished":"2026-12-25T18:12:02Z"}, now=now)
        self.assertEqual(article_time(naive).full, "原文 2026-12-25")
        self.assertEqual(article_time(utc).full, "原文 2026-12-26 02:12")
        self.assertEqual(article_time(utc, now).compact, "12/26 发布")
        self.assertEqual(article_time(utc, now.replace(year=2027)).compact, "2026/12/26 发布")

    def test_feed_dates_preserve_precision_and_keep_updates_out_of_publication(self):
        self.assertTrue(feed_dates("", "2026-12-20T07:20:00Z")["_updated_only"])
        stamp = feed_dates("2022-11-01", "2026-12-20T07:20:00Z")
        self.assertEqual(stamp["published"].isoformat(), "2022-11-01T00:00:00+08:00")
        self.assertEqual(stamp["publication_precision"], "day")
        self.assertFalse(stamp["_updated_only"])
        self.assertNotIn("publication_precision", feed_dates("Tue, 11 Aug 2026 08:00:00 GMT", ""))

    def test_unverified_publication_uses_collection(self):
        modified = article_dates('''<meta content="2026-01-01" property="article:modified_time">
                                  <time datetime="2025-01-01">More</time>''')
        self.assertIsNone(source_stamp("2026-01-02", modified)["published"])
        self.assertIsNone(source_stamp("2026-01-02", {}, require_original=True)["published"])
        ambiguous = article_dates('''<meta itemprop="datePublished" content="2025-01-02">
                                     <meta property="article:published_time" content="2026-01-01">''')
        self.assertIsNone(source_stamp("2026-01-02", ambiguous)["published"])
        self.assertIsNone(source_stamp(None, {"datePublished": "2100-01-01"})["published"])

    def test_archive_idempotent_no_loss_of_identity_or_original(self):
        url = "https://wf.fivetran.com/blog/how-real-time-data-movement-boosts-supply-chain-visibility"
        self.assertEqual(verified_archive()[url]["datePublished"], "2022-11-01")
        item = {"link": url, "id": "test", "published": "2026-12-18"}
        event = {"items": [item], "first_seen": "2026-12-18", "published": "2026-12-18"}
        self.assertGreater(repair_source_dates([event]), 0)
        self.assertEqual(repair_source_dates([event]), 0)
        self.assertEqual(event["first_seen"], "2026-12-18")
        self.assertEqual(item["published"], event["published"])
        self.assertEqual(item["link"], url)
        self.assertEqual(item["id"], "test")
        self.assertEqual(article_time(event).day, "2022-11-01")
        repair_source_dates([event], {url: {}})
        self.assertIsNone(event["published"])
        self.assertEqual(article_time(event).full[:13], "收录 2026-12-18")

    def test_technical_and_business_are_orthogonal(self):
        event = {"zh_title": "用 ADK 与 MCP 为数据中心供应链搭 AI 数据平台", "topics": ["平台AI化", "语义层"]}
        unrelated = {"zh_title": "防御软件供应链攻击"}
        self.assertEqual(enrich_business_topics([event, unrelated]), 1)
        self.assertEqual(enrich_business_topics([event, unrelated]), 0)
        self.assertEqual(event["topics"], ["平台AI化", "语义层", "供应链"])
        self.assertEqual(audio_category(event), "business")
        self.assertEqual(audio_category(unrelated), "technology")

    def test_value_preview_keeps_numbers_and_qualifiers(self):
        clause = "报告给出了95亿到912.8亿、76.1%复合增速的具体测算"
        long = clause + "，并把智能体拆成基础设施、平台与应用三层共十四个细分市场"
        self.assertEqual(reason_break("推荐理由：" + long), len(clause))
        self.assertEqual(reason_break(long.replace("，并把", "，但不能")), 0)
        self.assertEqual(reason_break(clause), 0)

    def test_practitioner_feeds_are_bounded(self):
        sources = json.loads((ROOT / "pipeline/sources.json").read_text())
        selected = [s for s in sources if s["name"] in ("美团技术团队", "Grab Engineering", "Shopify Engineering")]
        self.assertEqual(len(selected), 3)
        now = datetime.now(timezone.utc)
        for source in selected:
            self.assertLessEqual(source["max_candidates_per_run"], 2)
            self.assertTrue(source["enabled"])
            kept, _ = prefilter_entries([
                {"title": "搜索运营 experiment 123", "published": now}, {"title": "generic update", "published": now},
            ], source, now)
            self.assertEqual(len(kept), 1)
