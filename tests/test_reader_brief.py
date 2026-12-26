import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
from reader_brief import selection, related_practice, render_selection, path_for


class ReaderBriefTests(unittest.TestCase):
    def test_week_never_counts_archived_edits_or_unpublished_audio(self):
        ref = datetime(2026, 12, 26, tzinfo=timezone.utc)
        events = [{
            'event_id': str(i), 'zh_title': f'场景 <{i}>',
            'items': [{'source': str(i % 3)}], 'reason': '现场证据',
            'published': '2026-12-25', 'category':'agent', 'importance':70,
        } for i in range(9)]
        events[0]['published'] = '2022-11-01'
        events[0]['first_seen'] = '2026-12-25'
        events[1]['published'] = '2026-12-19'
        events[2]['published'] = None
        records = [{'id':str(i)} for i in range(8)]
        digest, play = selection(events, records, ref)
        self.assertEqual(len(digest), 5)
        self.assertEqual([event['event_id'] for event in digest], play)
        self.assertEqual(set(play), {'3','4','5','6','7'})
        digest, play = selection(events, records[:5], ref)
        self.assertEqual(len(digest), 5)
        self.assertEqual(set(play), {'3','4'})
        page = render_selection(digest, play, ref)
        self.assertIn('听精选 · 2 篇', page)
        self.assertNotIn('场景 <', page)
        self.assertNotIn('audio.html',render_selection(digest, [], ref))
        self.assertEqual(render_selection([], [], ref), '')

    def test_publisher_and_subject_variety_without_inventing_audio(self):
        now = datetime(2026, 12, 26, tzinfo=timezone.utc)
        feeds = [
            ("InfoQ 中文", "Agent 1"), ("InfoQ 中文", "Agent 2"),
            ("InfoQ（AI/数据工程）", "Agent 3"), ("InfoQ（AI/数据工程）", "Parquet 4"),
            ("dbt", "dbt Charts"), ("Aloudata", "语义层"), ("Aloudata", "渠道招商"),
        ]
        events = [{
            "event_id": str(i), "zh_title": title, "reason": "测试",
            "published": "2026-12-24", "category": "agent", "importance": 90 - i,
            "items": [{"source": name}],
        } for i, (name, title) in enumerate(feeds)]
        digest, play = selection(events, [{"id":str(i)} for i in range(len(feeds))], now)
        self.assertEqual(len(play), 5)
        self.assertEqual(sum(e["items"][0]["source"].startswith("InfoQ") for e in digest), 2)
        self.assertIn("3", play)
        self.assertEqual(len({path_for(e) for e in digest}), 4)

    def test_related_exploration_is_contextual(self):
        semantic = {'category':'agent','topics':['语义层'],'zh_title':'模型使用的定义'}
        self.assertEqual(path_for(semantic), 'semantic-contract')
        evidence = related_practice(semantic)
        self.assertIn('tech.meituan.com', evidence)
        self.assertIn('paths.html#semantic-contract', evidence)
        self.assertIn('cases/compare.html', evidence)
        self.assertEqual(path_for(dict(semantic,zh_title='dbt Charts')), 'ai-dashboard')
        self.assertFalse(related_practice({'zh_title':'无关的公司信息'}))
