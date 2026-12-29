"""Exercise the post-run observer with fake GitHub, both public sites and a clock."""
import base64
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import mock_open, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ops.tts_delivery import tts_batch_observer as observer
from pipeline.tts_freshness import HUB, SITE


A, B = 'ab' * 6, 'cd' * 6
SOURCE, PAGES, TRIGGER = '1' * 40, '2' * 40, '3' * 40
GREEN = dict(status='completed', conclusion='success')
JOBS = 'actions/runs/101/attempts/2/jobs?per_page=100'
MANIFEST = 'site/data/tts-manifest.json'


def file(path, data):
    return dict(path=path, encoding='base64',
                content=base64.encodebytes(json.dumps(data).encode()).decode())


class Observation(unittest.TestCase):
    def setUp(self):
        self.now, self.waits, self.calls = 0, [], []
        self.release = dict(source_sha=SOURCE, run_id='101', should_publish=True,
                            generated_at='2026-12-29T08:51:01Z')
        self.live, self.hub, self.items, self.media = [], [], {}, {}
        for key in (A, B):
            digest = hashlib.sha256(key.encode()).hexdigest()
            name = f'{key}-{digest[:16]}.mp3'
            path = 'audio/2026/12/' + name
            sample = b'ID3' + key[0].encode() * 4093
            sha = hashlib.sha256(sample).hexdigest()
            self.items[key] = dict(status='ready', audio_path=path,
                                   content_hash=digest, audio_sha256=sha)
            self.live.append(dict(id=key, audio=path, duration=45))
            self.hub.append(dict(id=key, audio='/audio/' + name, sha256=sha,
                                 article=f'/articles/{key}.json'))
            self.media[SITE + path] = self.media[HUB + 'audio/' + name] = sample
            self.media[HUB + f'articles/{key}.json'] = json.dumps(
                dict(id=key, blocks=[dict(text='article')])).encode()
        self.releases, self.ready_at, self.deployed_at = [], 0, 0
        self.log = self.generated()
        common = dict(run_id=101, run_attempt=2, head_sha=TRIGGER, **GREEN)
        self.generate = dict(common, name='generate', id=201, steps=[
            dict(number=7, name='本地生成正文朗读', **GREEN),
            dict(number=8, name='提交音频与 manifest', **GREEN)])
        self.upstream = dict(id=101, run_attempt=2, head_branch='main', head_sha=TRIGGER,
                             path='.github/workflows/tts.yml', event='workflow_run', **GREEN)
        self.publish = dict(common, name='发布含语音的静态站 / deploy', id=202, steps=[
            dict(number=10, name='发布前数据防缩水与 manifest', **GREEN),
            dict(number=11, name='发布到 GitHub Pages', **GREEN)])
        self.jobs = [self.generate, self.publish]

    def generated(self, ready=(A, B), failed=(), reason=None):
        lines = [f"[tts] ready {k}: 45.0s -> {self.items[k]['audio_path']}" for k in ready]
        summary = dict(completed_articles=len(ready), failed_jobs=[dict(event_id=k) for k in failed])
        if reason:
            summary.update(status='deferred', reason=reason)
        else:
            summary.update(status='failed' if failed else 'completed',
                           planned_articles=len(ready + failed), planned_ids=ready + failed,
                           failed_articles=len(failed), deferred_articles=0)
        return '\n'.join(lines + ['[tts-resource] ' + json.dumps(summary)])

    def api(self, path):
        self.calls.append(path)
        if path == 'actions/runs/101':
            return self.upstream
        if path == JOBS:
            return {'jobs': self.jobs}
        if path == 'actions/jobs/201/steps/7/logs':
            return self.log
        if path == 'actions/jobs/202/steps/10/logs':
            return '2026-12-29T08:51:38.2638199Z ' + json.dumps(self.release)
        if path == f'contents/{MANIFEST}?ref={SOURCE}':
            return file(MANIFEST, dict(items=self.items))
        if path == 'git/ref/heads/gh-pages':
            return dict(ref='refs/heads/gh-pages', object=dict(type='commit', sha=PAGES))
        if path == f'contents/data/release.json?ref={PAGES}':
            return file('data/release.json', self.release)
        if path == f'actions/runs?head_sha={PAGES}&per_page=100':
            return dict(workflow_runs=[dict(id=301, run_attempt=1, head_sha=PAGES,
                         head_branch='gh-pages', path='dynamic/pages/pages-build-deployment',
                         event='dynamic', **GREEN)])
        if path == 'actions/runs/301/attempts/1/jobs':
            return dict(jobs=[dict(id=401, name='deploy', run_id=301, run_attempt=1,
                         head_sha=PAGES, steps=[dict(name='Deploy to GitHub Pages', **GREEN)],
                         **GREEN)] if self.now >= self.deployed_at else [])
        self.fail(f'unexpected GitHub request {path}')

    def get(self, url, audio=False):
        self.calls.append(url)
        self.assertEqual(audio, url.endswith('.mp3'))
        if url == SITE + 'data/release.json':
            return json.dumps(self.releases.pop(0) if self.releases else self.release).encode()
        if url == SITE + 'audio.html':
            return ('<script id="audioCatalog">' + json.dumps(self.live) + '</script>').encode()
        if url == HUB + 'catalog.json':
            return json.dumps(self.hub if self.now >= self.ready_at else self.hub[:1]).encode()
        return self.media[url]

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.now += seconds

    def check(self, schedule=(0,), api=None):
        report = observer.observe(101, 2, api or self.api, self.get, schedule=schedule,
                                  clock=lambda: self.now, sleep=self.sleep)
        self.assertNotIn('action', report)
        return report

    def test_pages_then_one_downstream_recording_then_complete(self):
        self.deployed_at, self.ready_at = 90, 480
        self.releases = [dict(self.release, run_id='100')]
        result = self.check((0, 30, 90, 300, 480, 600))
        self.assertTrue(result['ok'])
        self.assertEqual(result['episodes'], {A: 'verified', B: 'verified'})
        self.assertEqual(self.waits, [30, 60, 210, 180])
        self.assertEqual(self.calls.count(JOBS), 1)
        self.assertEqual(self.calls.count(SITE + 'audio.html'), 3)

    def test_timeout_reports_the_exact_unsynced_episode(self):
        self.ready_at = 901
        report = self.check((0, 300, 900))
        self.assertFalse(report['ok'])
        self.assertEqual(report['episodes'], {A: 'verified', B: 'sync'})
        self.assertEqual(self.now, 900)

    def test_release_switch_during_reads_cannot_acknowledge_either_version(self):
        self.releases = [self.release, dict(self.release, generated_at='2026-12-29T08:59:00Z')]
        self.assertFalse(self.check()['ok'])
        self.assertIn(SITE + 'audio.html', self.calls)

    def test_partial_generation_never_counts_available_old_recording(self):
        self.log = self.generated((A,), (B,))
        result = self.check()
        self.assertFalse(result['ok'])
        self.assertEqual(result['episodes'], {A: 'verified', B: 'failed'})
        self.assertNotIn(SITE + self.items[B]['audio_path'], self.calls)

    def test_memory_stop_preserves_completed_item_but_never_confirms_batch(self):
        self.log = self.generated((A,), reason='memory_pressure')
        result = self.check()
        self.assertFalse(result['ok'])
        self.assertEqual(result['generation'], 'deferred')
        self.assertEqual(result['episodes'], {A: 'verified'})

    def test_stopped_without_work_never_polls_the_site(self):
        self.log = self.generated((), reason='memory_headroom')
        self.jobs.pop()
        self.assertFalse(self.check()['ok'])
        self.assertNotIn(SITE + 'data/release.json', self.calls)

    def test_skipped_or_empty_does_not_claim_a_delivery(self):
        self.jobs.pop()
        self.log = self.generated(())
        self.assertIsNone(self.check()['ok'])
        self.generate['conclusion'] = 'skipped'
        self.assertIsNone(self.check()['ok'])
        self.assertNotIn(SITE + 'data/release.json', self.calls)

    def test_unrelated_or_missing_attempt_stops_before_delivery(self):
        for jobs in ([self.generate], [], [dict(self.generate, run_attempt=1), self.publish],
                     [self.generate, dict(self.publish, run_id=99)], [self.generate] * 2):
            with self.subTest(jobs=len(jobs)):
                self.jobs = jobs
                self.assertFalse(self.check()['ok'])
        self.assertNotIn(SITE + 'data/release.json', self.calls)

    def test_transient_github_read_retries_only_observation(self):
        def flaky(path):
            if self.now == 0:
                raise TimeoutError('temporarily offline')
            return self.api(path)
        self.assertTrue(self.check((0, 30, 90), flaky)['ok'])
        self.assertEqual(self.waits, [30])

    def test_mutated_recording_hash_is_rejected_before_network_playback(self):
        self.items[B]['content_hash'] = '0' * 64
        self.assertFalse(self.check()['ok'])
        self.assertNotIn(SITE + 'audio.html', self.calls)

    def test_transient_invalid_public_response_can_recover(self):
        original = self.get
        def temporary_error(url, audio=False):
            if self.now == 0 and url == SITE + 'data/release.json':
                return b'<html>Temporarily unavailable</html>'
            return original(url, audio)
        self.get = temporary_error
        self.assertTrue(self.check((0, 30, 90))['ok'])
        self.assertEqual(self.waits, [30])

    def test_bad_attempt_step_or_hash_is_not_a_receipt(self):
        for row, changed in ((self.generate, dict(run_attempt=2.0)),
                             (self.publish, dict(steps=1)),
                             (self.items[A], dict(content_hash=10 ** 63))):
            with self.subTest(changed=changed), patch.dict(row, changed):
                self.assertFalse(self.check()['ok'])
        self.assertNotIn(SITE + 'audio.html', self.calls)

    def test_green_old_attempt_cannot_confirm_a_later_rerun(self):
        for change in (dict(run_attempt=3), dict(head_branch='other'), dict(id=99),
                       dict(path='.github/workflows/update.yml'), dict(status='in_progress'),
                       dict(conclusion='failure')):
            with self.subTest(change=change), patch.dict(self.upstream, change):
                self.assertFalse(self.check()['ok'])

    def test_new_generation_attempt_started_while_reading_audio(self):
        original = self.get
        def rerun(url, audio=False):
            if audio:
                self.upstream.update(run_attempt=3, status='in_progress', conclusion=None)
            return original(url, audio)
        self.get = rerun
        self.assertFalse(self.check()['ok'])
        self.assertEqual(self.upstream['run_attempt'], 3)

    def test_cli_writes_summary_only_even_on_failure(self):
        self.ready_at = 10
        report = self.check()
        output = StringIO()
        with patch.object(observer, 'observe', return_value=report), \
                patch.object(sys, 'argv', ['observe', '101', '2']), \
                patch.dict(os.environ, GITHUB_OUTPUT='controls', GITHUB_STEP_SUMMARY='summary'), \
                patch('builtins.open', mock_open()) as files, redirect_stdout(output):
            self.assertEqual(observer.main(), 1)
        self.assertEqual(json.loads(output.getvalue()), report)
        self.assertEqual([call.args[0] for call in files.call_args_list], ['summary'])


if __name__ == '__main__':
    unittest.main()
