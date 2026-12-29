"""Replay one generation receipt against two in-memory listener catalogs."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ops.tts_delivery.tts_batch_check import check_batch
from pipeline.tts_freshness import HUB, SITE, audit


EARLY, A, B = ("a0" * 6, "b1" * 6, "c2" * 6)
NOW = datetime(2026, 12, 29, 8, 45, tzinfo=timezone.utc)
STAMP = "2026-12-29T08:28:03.0000000Z "


def track(key, version="d"):
    return f"audio/2026/12/{key}-{version * 16}.mp3"


def receipt(status="completed"):
    failed = int(status == "failed")
    deferred = int(status == "deferred")
    ready = [A] if failed or deferred else [A, B]
    summary = dict(status=status, planned_ids=[A, B], planned_articles=2,
                   completed_articles=len(ready), deferred_articles=deferred,
                   failed_articles=failed, failed_jobs=[dict(event_id=B, reason="encode")] if failed else [])
    lines = [f"{STAMP}[tts] ready {key}: 303.3s -> {track(key)}" for key in ready]
    lines.append(STAMP + "[tts-resource] " + json.dumps(summary))
    return "\n".join(lines)


class BatchCheck(unittest.TestCase):
    def setUp(self):
        self.items, self.live, self.hub, self.content = {}, [], [], {}
        self.requests = []
        for key in (EARLY, A, B):
            data = b"ID3" + key[0].encode() * 4093
            sha = hashlib.sha256(data).hexdigest()
            stamp = NOW.replace(hour=5 if key == EARLY else 8, minute=11).isoformat()
            self.items[key] = dict(status="ready", audio_path=track(key), generated_at=stamp,
                                   audio_sha256=sha, duration_seconds=303.3)
            self.live.append(dict(id=key, audio=track(key), generated=stamp, duration=303.3))
            audio = "/audio/" + Path(track(key)).name
            article = f"/articles/{key}.json"
            self.hub.append(dict(id=key, audio=audio, sha256=sha, article=article))
            self.content[SITE + track(key)] = self.content[HUB.rstrip("/") + audio] = data
            self.content[HUB.rstrip("/") + article] = json.dumps(
                dict(id=key, blocks=[dict(text="正文")])).encode()

    def get(self, url, audio=False):
        self.requests.append(url)
        self.assertEqual(audio, url.endswith(".mp3"))
        if url == SITE + "audio.html":
            return ('<script id="audioCatalog">' + json.dumps(self.live) + '</script>').encode()
        if url == HUB + "catalog.json":
            return json.dumps(self.hub).encode()
        self.assertIn(url, self.content)
        return self.content[url]

    def expect(self, first, second, status="completed"):
        result = check_batch(receipt(status), self.items, self.get)
        self.assertEqual(result["episodes"], {A: first, B: second})
        self.assertIs(result["ok"], first == second == "verified")

    def test_whole_batch_read_on_both_sites(self):
        self.expect("verified", "verified")
        for key in (A, B):
            self.assertIn(SITE + track(key), self.requests)
            self.assertIn(HUB + "audio/" + Path(track(key)).name, self.requests)
            self.assertIn(HUB + f"articles/{key}.json", self.requests)
        self.assertNotIn(SITE + track(EARLY), self.requests)

    def test_daily_success_does_not_cover_missing_batch(self):
        self.live = self.live[:1]
        self.assertEqual(audit(self.items, NOW, self.get), ("verified", EARLY))
        self.requests.clear()
        self.expect("missing", "missing")
        self.assertFalse(any(url.endswith(".mp3") for url in self.requests))

    def test_only_one_published(self):
        self.live.pop()
        self.expect("verified", "missing")

    def test_same_article_wrong_recording(self):
        self.live[-1]["audio"] = track(B, "f")
        self.expect("verified", "stale")

    def test_player_selects_first_duplicate_even_when_last_is_correct(self):
        self.live.insert(0, dict(self.live[-1], audio=track(B, "f")))
        self.expect("verified", "stale")

    def test_downstream_missing_or_archived(self):
        self.hub[-1]["archived"] = True
        self.expect("verified", "sync")
        self.hub.pop()
        self.expect("verified", "sync")

    def test_downstream_lag_never_hides_an_unreadable_local_track(self):
        self.hub.clear()
        self.content[SITE + track(A)] = b'ID3'
        self.expect("unreadable", "sync")
        self.assertIn(SITE + track(B), self.requests)
        self.assertNotIn(HUB + "audio/" + Path(track(B)).name, self.requests)
        def offline(url, audio=False):
            if url == HUB + 'catalog.json':
                raise TimeoutError()
            return self.get(url, audio)
        result = check_batch(receipt(), self.items, offline)
        self.assertFalse(result['ok'])
        self.assertEqual(result['episodes'], {A:'unreadable', B:'sync'})

    def test_downstream_wrong_recording_hash(self):
        self.hub[-1]["sha256"] = self.hub[0]["sha256"]
        self.expect("verified", "sync")

    def test_downstream_serves_another_recording_despite_matching_catalog(self):
        self.content[HUB + "audio/" + Path(track(B)).name] = self.content[SITE + track(A)]
        self.expect("verified", "sync")

    def test_article_belongs_to_another_episode(self):
        self.content[HUB + f"articles/{B}.json"] = self.content[HUB + f"articles/{A}.json"]
        self.expect("verified", "sync")

    def test_file_read_failure_does_not_hide_next_episode(self):
        def request(url, audio=False):
            if url == SITE + track(A):
                raise TimeoutError("first track unavailable")
            return self.get(url, audio)
        result = check_batch(receipt(), self.items, request)
        self.assertFalse(result["ok"])
        self.assertEqual(result["episodes"], {A: "unreadable", B: "verified"})

    def test_partial_generation_cannot_borrow_previous_recording(self):
        for status in ("failed", "deferred"):
            with self.subTest(status=status):
                self.requests.clear()
                self.expect("verified", status, status)
                self.assertNotIn(SITE + track(B), self.requests)

    def test_incomplete_inconsistent_or_mixed_receipts_cannot_pass(self):
        log = receipt()
        first, _, summary = log.splitlines()
        for bad in ("", first, summary, first + "\n" + summary,
                    log.replace(track(A), track(B)), log.replace(track(B), track(B, "f")),
                    log.replace(track(B), "../old.mp3"),
                    log.replace('"completed_articles": 2', '"completed_articles": 1'),
                    log + "\n" + receipt("failed")):
            with self.subTest(log=bad):
                try:
                    result = check_batch(bad, self.items, self.get)
                except ValueError:
                    continue
                self.assertFalse(result["ok"])

    def test_deferred_id_cannot_also_succeed_or_disappear(self):
        for key in (A, B, EARLY):
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_batch(f"[tts] deferred {key}: capacity\n"+receipt(), self.items, self.get)
        self.assertEqual(self.requests, [])
        self.expect("verified", "deferred", "deferred")
        log = f"[tts] deferred {B}: capacity\n"+receipt('deferred')
        self.assertEqual(check_batch(log, self.items, self.get)['episodes'][B], 'deferred')

    def test_missing_or_invalid_duration_is_not_playable(self):
        self.live[-1].pop('duration')
        self.expect("verified", "stale")
        for value in (None, 0, -1, True, "90", float('inf'), float('nan')):
            self.live[-1]['duration'] = value
            self.expect("verified", "stale")

    def test_interrupted_receipt_keeps_finished_work_without_claiming_success(self):
        first = receipt().splitlines()[0]
        log = (first + f"\n[tts] deferred {B}: capacity\n[tts-resource] " +
               json.dumps(dict(status='deferred', completed_articles=1, reason='wall_clock_budget')))
        result = check_batch(log, self.items, self.get)
        self.assertFalse(result['ok'])
        self.assertEqual(result['episodes'], {A: 'verified', B: 'deferred'})

    def test_only_a_real_startup_backoff_may_precede_a_success(self):
        row = dict(status='deferred', completed_articles=0, reason='memory_pressure',
                   snapshot={'pressure': 2})
        prefix = ('[tts-resource] '+json.dumps(row)+
                  '\n[tts] yielding for 60s before a fresh startup check\n')
        self.assertTrue(check_batch(prefix + receipt(), self.items, self.get)['ok'])
        for wrong in (prefix.splitlines()[0]+'\n', prefix.replace('60s', '120s'),
                      prefix.replace('memory_pressure', 'disk_write_failed'),
                      prefix.replace('"pressure": 2', '"pressure": 4')):
            with self.assertRaises(ValueError):
                check_batch(wrong + receipt(), self.items, self.get)


if __name__ == "__main__":
    unittest.main()
