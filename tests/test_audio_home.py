import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
import audio_home
import build_site


class AudioHomeTests(unittest.TestCase):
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

    def test_legacy_scope_is_honest_and_markup_escaped(self):
        with tempfile.TemporaryDirectory() as directory:
            path = 'audio/2026/12/012345abcdef-0123456789ab.mp3'
            target = Path(directory) / path; target.parent.mkdir(parents=True); target.touch()
            event = {'event_id': '012345abcdef', 'zh_title': '</script><script>alert(1)</script>', 'items': [{'source': 'S', 'published': '2026-12-01T08:00:00+08:00'}]}
            record = audio_home.catalog([event], {'items': {event['event_id']: {'status':'ready','audio_path':path,'duration_seconds':45}}}, directory)[0]
            self.assertEqual(record['modeLabel'], '摘要朗读')
            self.assertEqual(record['dateLabel'], '原文 2026-12-01')
            markup = audio_home.body([record], 'abc')
            self.assertNotIn('</script><script>alert', markup)
            self.assertIn('preload="none"', markup)
            self.assertNotIn('autoplay', markup)
            self.assertEqual(markup.count('<audio '), 1)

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
