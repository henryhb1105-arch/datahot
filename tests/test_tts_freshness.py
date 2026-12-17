import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
from tts_freshness import newest


class AudioHealth(unittest.TestCase):
    now = datetime(2026, 12, 18, tzinfo=timezone.utc)

    def page(self, *hours):
        items = [dict(audio='audio/abc.mp3', date='2026-12-13', duration=33,
                      generated=(self.now - timedelta(hours=h)).isoformat()) for h in hours]
        return '<script type="application/json" id="audioCatalog">' + json.dumps(items) + '</script>'

    def test_generation_not_publication_or_sort_order(self):
        self.assertEqual(newest(self.page(99, 1, 36), self.now)[0], self.now - timedelta(hours=1))

    def test_empty_future_and_stale(self):
        for html in ('', self.page(), self.page(-9, 24), self.page(25),
                     self.page(1).replace('abc.mp3', '../index.html')):
            with self.assertRaises(ValueError):
                newest(html, self.now)
