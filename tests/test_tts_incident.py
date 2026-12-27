"""Replay the Dec 27 narration failures without loading a model or touching host caches."""
from contextlib import ExitStack, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
import tts_generate as g
import tts_resources as resources
from test_tts import event_fixture


# These clauses have no safe cut with 16 characters on each side.
CLAUSES = (
    '这可能看起来很奇怪，因为NRR会复利增长而客户价值不会，但只要客户增长率超过扩张率，',
    '实际上将虚拟内存使用量从 464 MiB 增加到了 480 MiB。',
    '在多轮对话后往往面临两类问题：一是多表关联时容易出错，二是前后数据的口径不一致。',
)
UNBREAKABLE = '完整但没有中途停顿的一段话。'
VOICE = 'datahot-anchor-v1-mlx06b-v1'


class IncidentTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.log = stack.enter_context(redirect_stdout(io.StringIO()))
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.clock = 0
        self.gauges = dict(pressure=1, available_bytes=9 * resources.GIB, disk_free_bytes=12 * resources.GIB)
        self.capacity = dict(site_bytes=0, audio_bytes=0, files={})
        self.interrupt = None
        self.calls = []
        self.accepted = []
        self.args = SimpleNamespace(
            data=root/'data.json', site_root=root, cache_dir=root/'cache', manifest=root/'manifest.json',
            reference_audio=root/'fixture', reference_text_file=root/'fixture', max_characters=3000,
            voice_version=VOICE, backend='mlx', model_source='fixture', device='mps', bitrate='64k',
            no_cleanup=True, max_events=4, dry_run=False, published_ref='fixture',
        )
        self.args.data.write_text('{"events":[]}')
        self.args.reference_text_file.write_text('fixture')
        self.receipt = root/'run.json'
        self.identity = dict(backend='mlx', voice_version=VOICE, mps_high_watermark='.65', mps_low_watermark='.50')
        session = SimpleNamespace(synthesize=self.worker, close=lambda: None)
        stack.enter_context(patch.object(g.tts_mlx_worker, 'MlxSession', return_value=session))
        stack.enter_context(patch.object(g, 'synthesis_identity', return_value=self.identity))
        stack.enter_context(patch.object(g, 'published_capacity', return_value=self.capacity))
        stack.enter_context(patch.object(g, 'time', SimpleNamespace(
            monotonic=lambda: self.clock, time_ns=time.time_ns, sleep=self.advance)))
        stack.enter_context(patch.object(resources.ResourceGuard, '__enter__', lambda guard: guard))
        stack.enter_context(patch.object(resources, 'snapshot', side_effect=lambda _: self.gauges.copy()))
        stack.enter_context(patch.object(g, 'audio_info', side_effect=lambda p: dict(
            duration_seconds=.1, sample_rate=24000, bytes=p.stat().st_size, sha256=g.file_hash(p))))
        stack.enter_context(patch.object(g, 'encode_mp3',
                                         side_effect=lambda wav, mp3, **kw: mp3.write_bytes(b'fixture')))

    def advance(self, seconds):
        self.clock += seconds

    def worker(self, payload, target, timeout):
        text = payload['text']
        self.calls.append((text, payload['seed']))
        if text in CLAUSES or text == UNBREAKABLE:
            return 77, dict(reason='token_limit', details=dict(generated_tokens=384, token_limit=384))
        self.accepted.append(text)
        with wave.open(str(target), 'wb') as audio:
            audio.setparams((1, 2, 24000, 0, 'NONE', 'not compressed'))
            audio.writeframes(bytes(4800))
        # Inject the stop after the first accepted child of a rejected clause.
        if self.interrupt and CLAUSES[1].startswith(text):
            if self.interrupt == 'time':
                self.clock += 2300
            elif self.interrupt == 'disk':
                self.gauges.update(disk_free_bytes=3 * resources.GIB)
            else:
                self.gauges.update(pressure=4)
        return 0, dict(status='ready', seed=payload['seed'])

    def batch(self, *texts):
        jobs = []
        for text in texts:
            digest = hashlib.sha256(text.encode()).hexdigest()
            key = digest[:12]
            jobs.append(g.NarrationJob(key, text, digest, f'audio/2026/12/{key}-{digest[:16]}.mp3',
                                       '2026-12-27', source_hash=digest, text_version=g.SOURCE_TEXT_VERSION))
        with patch.object(g, 'select_jobs', return_value=jobs):
            code, _ = g.run_attempt(self.args, 'source-v2', (), self.clock + 2400, self.receipt)
        return code, json.loads(self.receipt.read_text()), jobs

    def test_both_failed_batches_recover_all_four_articles(self):
        credits = '欢迎我们的首次贡献者：' + '、'.join(f'@tester-{n}' for n in range(20)) + '。'
        event = event_fixture()
        body = ['本次发布让分析团队可以直接读取数据表并根据快照检查数据来源。' * 6,
                credits, '感谢所有为此次发布做出贡献并帮助验证的人员！', '社区下一步会继续完善扫描计划和性能分析。']
        event['content_blocks'] = [dict(type='paragraph', children=[dict(type='text', text=t)]) for t in body]
        plan = g.build_narration_plan(event)
        self.assertNotIn('@tester', plan.text)
        self.assertIn(body[-2], plan.text)
        self.assertIn(body[-1], plan.text)
        self.assertEqual(plan.mode, 'excerpt')
        for pair in (CLAUSES[:2], (CLAUSES[2], plan.text)):
            code, receipt, _ = self.batch(*pair)
            self.assertEqual((code, receipt['completed_articles'], receipt['failed_articles']), (0, 2, 0))
        manifest = json.loads(self.args.manifest.read_text())
        self.assertEqual(len(manifest['items']), 4)
        self.assertEqual({x['voice_version'] for x in manifest['items'].values()}, {VOICE})
        self.assertTrue(all((self.args.site_root/x['audio_path']).is_file() for x in manifest['items'].values()))
        self.assertIn(''.join(CLAUSES).replace(' ', ''), ''.join(self.accepted).replace(' ', ''))
        for unit in ('464 MiB', '480 MiB'):
            self.assertTrue(any(unit in text for text in self.accepted))

    def test_failed_first_article_does_not_hide_or_discard_second(self):
        code, receipt, jobs = self.batch(UNBREAKABLE, CLAUSES[0])
        self.assertEqual((code, receipt['status'], receipt['failed_articles'],
                          receipt['completed_articles']), (0, 'failed', 1, 1))
        self.assertEqual(set(json.loads(self.args.manifest.read_text())['items']), {jobs[1].event_id})
        self.assertTrue((self.args.cache_dir/'pending'/f'{jobs[0].event_id}.json').exists())
        self.assertFalse((self.args.site_root/jobs[0].audio_path).exists())
        self.assertEqual(receipt['failed_jobs'], [{'event_id': jobs[0].event_id, 'reason': 'token_limit'}])
        self.assertEqual(receipt['planned_ids'], [j.event_id for j in jobs])
        self.assertEqual(g.cooling_job_ids(self.args.cache_dir, tuple(j.event_id for j in jobs)),
                         (jobs[0].event_id,))
        self.assertNotIn(UNBREAKABLE, self.log.getvalue())
        self.assertNotIn(UNBREAKABLE, json.dumps(receipt, ensure_ascii=False))

    def test_unrecoverable_source_keeps_diagnostic_and_rotates_immediately(self):
        code, receipt, jobs = self.batch('X' * 136)
        self.assertEqual((code, receipt['status'], receipt['completed_articles']), (1, 'failed', 0))
        key = jobs[0].event_id
        self.assertEqual(receipt['failed_jobs'], [{'event_id': key, 'reason': 'no_safe_boundary'}])
        self.assertEqual(g.cooling_job_ids(self.args.cache_dir, (key,)), (key,))
        self.assertEqual(self.calls, [])

    def test_retry_queue_leaves_room_for_recent_long_article_even_during_cooldown(self):
        keys = tuple(letter * 12 for letter in 'abcdef')
        events = []
        for n, key in enumerate(keys):
            article = event_fixture()
            article.update(event_id=key, published=f'2026-12-{20 + n:02d}T09:00:00+08:00')
            article['content_blocks'][1]['children'][0]['text'] *= 160 if key == keys[-1] else 80
            events.append(article)
        for cooling in ((), keys[:1], keys[:2]):
            for limit in (1, 2, 3, 4):
                with self.subTest(cooling=cooling, limit=limit):
                    jobs = g.select_jobs(events, g.empty_manifest(VOICE), self.args.site_root,
                                         VOICE, 3000, limit, profile='source-v2', pending_ids=keys[:-1],
                                         cooling_ids=cooling)
                    start = len(cooling)
                    expected = list(keys[start:start+max(limit-1, 1)])
                    if limit > 1:
                        expected.append(keys[-1])
                        self.assertGreater(len(jobs[-1].text), 1800)
                    self.assertEqual([job.event_id for job in jobs], expected)

    def assert_interrupt_and_resume(self, fault, reason):
        self.interrupt = fault
        code, receipt, jobs = self.batch('第一篇正常完成。', CLAUSES[1], '不能运行这一篇。')
        self.assertEqual((code, receipt.get('reason'), receipt['completed_articles']), (78, reason, 1))
        self.assertEqual(set(json.loads(self.args.manifest.read_text())['items']), {jobs[0].event_id})
        self.assertEqual(len(self.accepted), 2)
        self.assertFalse(g.cooling_job_ids(self.args.cache_dir, (jobs[1].event_id,)))
        self.assertFalse((self.args.site_root/jobs[1].audio_path).exists())
        self.assertNotIn(jobs[2].text, self.accepted)
        # Simulate a later safe run using the existing on-disk segment and rejection.
        self.interrupt = None
        self.gauges.update(pressure=1, disk_free_bytes=12 * resources.GIB)
        code, receipt, _ = self.batch(CLAUSES[1])
        self.assertEqual((code, receipt['completed_articles']), (0, 1))
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(' '.join(self.accepted[1:]), CLAUSES[1])
        self.assertFalse((self.args.cache_dir/'pending'/f'{jobs[1].event_id}.json').exists())

    def test_repaired_articles_still_require_space_before_first_worker(self):
        # Recreate the last publication reserve shortfall before any token retry.
        self.capacity['audio_bytes'] = g.MAX_AUDIO_BYTES - 11_311_828
        code, receipt, _ = self.batch(*CLAUSES[:2])
        self.assertEqual((code, receipt['deferred_articles'], receipt['reason']),
                         (0, 2, 'published_capacity_reserve'))
        self.assertEqual(self.calls, [])
        self.assertFalse((self.args.cache_dir/'pending').exists())
        self.capacity['audio_bytes'] = g.MAX_AUDIO_BYTES - g.MAX_ITEM_BYTES
        code, receipt, jobs = self.batch(*CLAUSES[:2])
        self.assertEqual((code, receipt['completed_articles'], receipt['deferred_articles']), (0, 1, 1))
        self.assertEqual(set(json.loads(self.args.manifest.read_text())['items']), {jobs[0].event_id})
        self.assertNotIn(CLAUSES[1], [text for text, _ in self.calls])

    def test_critical_pressure_during_recovery(self):
        self.assert_interrupt_and_resume('memory', 'memory_pressure')

    def test_low_disk_during_recovery(self):
        self.assert_interrupt_and_resume('disk', 'disk_headroom')

    def test_time_budget_during_recovery(self):
        self.assert_interrupt_and_resume('time', 'wall_clock_budget')
