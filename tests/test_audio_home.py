import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
import audio_home
import build_site


class AudioHomeTests(unittest.TestCase):
    def test_categories_distinguish_business_outcomes_from_infrastructure(self):
        cases = [
            ("Bosch与Databricks合作推动智能制造数据语义化", ["湖仓"], "business"),
            ("DoorDash用AI智能体将生鲜复购延迟从16秒降至2秒", ["Data Agent"], "business"),
            ("高德 Data Agent 实践：从业务问题到可信数据", [], "business"),
            ("用工业大模型学习老师傅手感", ["供应链"], "business"),
            ("Amplitude客户留存策略指南", [], "business"),
            ("Uber构建MCP Gateway", ["Data Agent"], "technology"),
            ("Lakebase架构重思读副本", ["湖仓"], "technology"),
            ("爱分析发布Data Agent市场分析", ["Data Agent"], "industry"),
        ]
        for title, topics, expected in cases:
            with self.subTest(title=title):
                self.assertEqual(audio_home.audio_category({'zh_title': title, 'topics': topics}), expected)

    def test_catalog_is_intersection_of_events_ready_manifest_and_real_safe_media(self):
        with tempfile.TemporaryDirectory() as directory:
            path = 'audio/2026/12/012345abcdef-0123456789ab.mp3'
            audio = Path(directory) / path
            audio.parent.mkdir(parents=True)
            audio.write_bytes(b'published media')
            event = {'event_id': '012345abcdef', 'zh_title': 'A < title', 'zh_summary': 'Summary', 'first_seen': '2026-12-01T08:00:00+08:00', 'items': [{'source': 'Source'}]}
            ready = {'status': 'ready', 'audio_path': path, 'duration_seconds': 224.6, 'narration_mode': 'full'}
            manifest = {'items': {'012345abcdef': ready, 'abcdef012345': dict(ready)}}
            result = audio_home.catalog([event], manifest, directory)
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0]['duration'], 225)
            self.assertEqual(result[0]['modeLabel'], '正文朗读')
            self.assertEqual(result[0]['dateLabel'], '收录 2026-12-01')
            for mutation in [{'status': 'pending'}, {'audio_path': '../private.mp3'}, {'audio_path': 'https://example.com/x.mp3'}, {'duration_seconds': float('nan')}, {'duration_seconds': -10}, {'duration_seconds': 'invalid'}]:
                with self.subTest(mutation=mutation):
                    self.assertEqual(audio_home.catalog([event], {'items': {event['event_id']: dict(ready, **mutation)}}, directory), [])
            audio.unlink()
            self.assertEqual(audio_home.catalog([event], manifest, directory), [])

    def test_article_info_matches_detail_page_and_keeps_source_labels(self):
        collected = {"first_seen": "2026-12-06T08:00:00+08:00"}
        event = dict(collected, published="2026-12-04T22:05:00+00:00")
        primary = {"published": "2026-12-01T04:00:00Z", "link": "https://example.org/read?x=1&y=2"}
        # The compact label changes at midnight in Beijing, while the full date stays fixed.
        for utc, published_label, collected_label in (
            ("2026-12-31T15:59:59+00:00", "12/05 发布", "12/06 收录"),
            ("2026-12-31T16:00:00+00:00", "2026/12/05 发布", "2026/12/06 收录"),
        ):
            with self.subTest(utc=utc), patch("article_time.datetime", wraps=datetime) as clock:
                clock.now.side_effect = datetime.fromisoformat(utc).astimezone
                info = audio_home.article_info(event, primary)
                self.assertEqual(info["displayDate"], published_label)
                self.assertEqual(info["dateInfo"], "原文 2026-12-05 06:05")
                self.assertEqual(info["original"], primary["link"])
                fallback = audio_home.article_info(collected, primary)
                self.assertEqual(fallback["displayDate"], collected_label)
                self.assertEqual(fallback["dateInfo"], "收录 2026-12-06 08:00")
                unverified = dict(collected, source_date_label="原始发布日期未核验")
                self.assertEqual(audio_home.article_info(unverified, primary)["displayDate"], "原始发布日期未核验")
        for bad in ["javascript:alert(1)", "//host", "https://a:b@host", "https://host:xyz", "http://[", None]:
            self.assertEqual(audio_home.original_url(bad), "")

    def test_legacy_scope_is_honest_and_markup_escaped(self):
        with tempfile.TemporaryDirectory() as directory:
            path = 'audio/2026/12/012345abcdef-0123456789ab.mp3'
            target = Path(directory) / path; target.parent.mkdir(parents=True); target.touch()
            event = {'event_id': '012345abcdef', 'published': '2026-12-01T08:00:00+08:00', 'zh_title': '</script><script>alert(1)</script>', 'items': [{'source': 'S', 'link': 'https://example.org/read?a=1&b=2', 'published': '2026-12-01T08:00:00+08:00'}]}
            manifest = {'items': {event['event_id']: {'status':'ready','audio_path':path,'duration_seconds':45}}}
            with patch("article_time.datetime", wraps=datetime) as clock:
                clock.now.side_effect = datetime.fromisoformat("2026-12-31T15:59:59+00:00").astimezone
                record = audio_home.catalog([event], manifest, directory)[0]
            self.assertEqual(record['modeLabel'], '摘要朗读')
            self.assertEqual(record['dateLabel'], '原文 2026-12-01')
            markup = audio_home.body([record], 'abc')
            self.assertNotIn('</script><script>alert', markup)
            self.assertIn('href="https://example.org/read?a=1&amp;b=2" target="_blank" rel="noopener noreferrer"', markup)
            self.assertIn('>12/01 发布</time><a class="audio-original"', markup)
            self.assertIn('<strong>今日精选</strong><span>技术实现</span><span>0:45</span>', markup)
            self.assertEqual(markup.count('id="radio-dial"'), 1)
            self.assertIn('<use href="#radio-dial"/>', markup)
            self.assertEqual(markup.count('href="e/012345abcdef.html"'), 1)
            self.assertNotIn('class="audio-read"', markup)
            self.assertIn('<span class="audio-source">S</span>', markup.split('class="audio-original"', 1)[1].split("</a>")[0])
            self.assertIn('preload="none"', markup)
            self.assertNotIn('autoplay', markup)
            self.assertEqual(markup.count('<audio '), 1)

    def test_catalog_orders_by_labeled_date_and_puts_previews_last(self):
        with tempfile.TemporaryDirectory() as directory:
            records = []
            specs = [
                ("aaaaaaaaaaaa", "2026-12-13T01:00:00+08:00", "2026-12-13T02:00:00+08:00", False),
                ("bbbbbbbbbbbb", "2026-12-12T01:00:00+08:00", "2026-12-13T03:00:00+08:00", False),
                ("cccccccccccc", "2026-12-12T08:00:00+08:00", "2026-12-13T04:00:00+08:00", True),
            ]
            events, manifest = [], {"items": {}}
            for event_id, published, generated, preview in specs:
                path = f"audio/2026/12/{event_id}-0123456789ab.mp3"
                target = Path(directory) / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"audio")
                body = "已确认出席并作主题分享。演讲提纲。" if preview else "已经发布的实践。"
                events.append({
                    "event_id": event_id, "zh_title": event_id, "zh_summary": "摘要",
                    "published": published, "full_zh": body, "items": [{"source": "来源", "published": published}],
                })
                manifest["items"][event_id] = {
                    "status": "ready", "audio_path": path, "duration_seconds": 30,
                    "narration_mode": "summary", "generated_at": generated,
                }
            catalog = audio_home.catalog(events, manifest, directory)
            self.assertEqual([item["id"] for item in catalog], ["aaaaaaaaaaaa", "bbbbbbbbbbbb", "cccccccccccc"])
            self.assertTrue(catalog[-1]["preview"])
            self.assertFalse(catalog[0]["preview"])
            page = audio_home.body(catalog, "abc")
            self.assertIn("按原文或收录日期", page)
            self.assertIn(">会议预告<", page)

    def test_catalog_separates_narration_label_from_untranslated_body(self):
        with tempfile.TemporaryDirectory() as directory:
            event_id = "012345abcdef"
            path = f"audio/2026/12/{event_id}-0123456789ab.mp3"
            audio = Path(directory) / path
            audio.parent.mkdir(parents=True)
            audio.touch()
            event = {"event_id": event_id, "zh_title": "测试文章", "zh_summary": "中文速览",
                     "content_mode": "original", "source_language": "en"}
            manifest = {"items": {event_id: {"status": "ready", "audio_path": path,
                                             "duration_seconds": 30, "narration_mode": "summary"}}}
            record = audio_home.catalog([event], manifest, directory)[0]
            self.assertTrue(record["untranslated"])
            page = audio_home.body([record], "abc")
            self.assertIn("<span>摘要朗读</span><span>正文未翻译</span>", page)
            self.assertIn('"untranslated":true', page)
            for fields in ({"content_mode": "translated"}, {"source_language": "zh"},
                           {"translation_status": "not_needed"}):
                with self.subTest(fields=fields):
                    translated = audio_home.catalog([dict(event, **fields)], manifest, directory)[0]
                    self.assertFalse(translated["untranslated"])
                    self.assertNotIn("正文未翻译", audio_home.row(translated))

    def test_feature_occupies_one_position_and_rows_share_prints(self):
        entries = []
        for index, (category, title) in enumerate([('technology', '文章'), ('technology', '智能体'),
                                                    ('business', '实践'), ('industry', '市场分析')]):
            entries.append(dict(id=str(index), title=title, category=category, source='来源',
                                summary='', modeLabel='正文朗读', duration=72, href=f'e/{index}.html'))
        entries.append(dict(entries[0], id='b43210afe765', href='e/b43210afe765.html'))
        page = audio_home.body(entries, 'v')
        stage = page.split('id="audioStage"', 1)[1].split('</ul>', 1)[0]
        queue = page.split('id="audioList"', 1)[1].split('</ul>', 1)[0]
        self.assertIn('data-audio-id="0"', stage)
        self.assertEqual(stage.count('data-audio-play='), 1)
        self.assertEqual(queue.count('data-audio-play='), 4)
        self.assertNotIn('data-audio-id="0"', queue)
        self.assertLess(queue.index('data-audio-id="2"'), queue.index('data-audio-id="1"'))
        for name in ('business', 'technology', 'industry', 'agents', 'ribbons'):
            self.assertEqual(page.count(f'id="art-{name}"'), 1)
            self.assertIn(f'href="#art-{name}"', page)

    def test_navigation_has_audio_and_keeps_reading_explicit(self):
        primary = build_site.tabbar('audio').split('</nav>')[0]
        self.assertIn('href="audio.html" class="on"', primary)
        self.assertIn('href="index.html"', primary)
        self.assertEqual(primary.count('<a '), 4)
        self.assertIn("location.replace('audio.html' + location.search)", build_site.DEFAULT_HOME_REDIRECT)
        self.assertIn("['q', 'topic', 'category', 'view', 'page']", build_site.DEFAULT_HOME_REDIRECT)
        self.assertNotIn('dh_default_home_v1', build_site.DEFAULT_HOME_REDIRECT)
        self.assertNotIn('id="fmDefaultHome"', build_site.render_for_me_page(''))

if __name__ == '__main__':
    unittest.main()
