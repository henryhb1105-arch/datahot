"""Metadata-only selection tests. No model or audio backend is started."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

from test_tts import event_fixture
from tts_generate import select_jobs


class ReaderQueueTests(unittest.TestCase):
    def test_existing_protections_take_precedence_over_mix(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = {"items": {}, "voice_version":"v1"}
            events = []
            for index in range(5):
                event = event_fixture()
                event["event_id"] = f"{index:012x}"
                event["published"] = f"2026-12-{26-index}T08:00:00+08:00"
                body = "团队按真实业务问题建立标准答案，逐项测量交付成本和误差。" * 46
                event["content_blocks"][1]["children"][0]["text"] = body
                event["full_zh"] = body
                if index == 1:
                    event["zh_title"] = "会员经营中怎样核对客户留存率"
                if index >= 2:
                    path = f'audio/2026/12/{event["event_id"]}-012345abcdef.mp3'
                    (root / path).parent.mkdir(parents=True, exist_ok=True)
                    (root / path).touch()
                    manifest["items"][event["event_id"]] = {"audio_path":path,"status":"ready"}
                events.append(event)

            def first(**kwargs):
                return select_jobs(events, manifest, root, "v1", 3000, 1, profile="source-v2", **kwargs)[0].event_id

            tech, business = [event["event_id"] for event in events[:2]]
            self.assertEqual(first(), business)
            self.assertEqual(first(event_ids=(tech,)), tech)
            self.assertEqual(first(deferred_ids=(business,)), tech)
            self.assertEqual(first(pending_ids=(tech,)), tech)
            self.assertEqual(first(cooling_ids=(business,)), tech)
            events[2]["topics"] = ["供应链"]
            self.assertEqual(first(), tech)
            events[2]["topics"] = []
            events[1]["published"] = "2026-12-20T08:00:00+08:00"
            self.assertEqual(first(), tech)
