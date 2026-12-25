"""No model load: test B chunk/checkpoint and queue behavior in isolation."""
import sys
import tempfile
import time
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import tts_generate as t
from test_tts import event_fixture


class RotationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.site = Path(tmp.name)
        self.cache = self.site / 'cache'
        self.backend = t.CachedChunkBackend(SimpleNamespace(cache_dir=self.cache),
                                            {'backend':'mlx'}, time.monotonic()+240)
        self.addCleanup(self.backend.close)
        self.events = [event_fixture(), event_fixture()]
        self.events[1]['event_id'] = 'bbbbbbbbbbbb'
        for event in self.events:
            event['content_blocks'][1]['children'][0]['text'] *= 8
        self.manifest = t.empty_manifest('v1')

    def jobs(self, **options):
        return t.select_jobs(self.events, self.manifest, self.site, 'v1', 3000, 1,
                             profile='source-v2', synthesis_signature=self.backend.signature, **options)

    def test_retry_rotation_survives_restart_preserves_pending_and_has_an_expiry(self):
        job = self.jobs()[0]
        self.backend.mark_pending(job)
        pending = t.resumable_job_ids(self.cache, self.events, self.manifest, self.site, 'v1', 3000,
                                      self.backend.signature)
        self.assertEqual(pending, (job.event_id,))
        self.assertEqual(t.cooling_job_ids(self.cache, pending), ())
        self.backend.mark_pending(job)
        cool = t.cooling_job_ids(self.cache, pending)
        self.assertEqual(cool, pending)
        self.assertNotEqual(self.jobs(pending_ids=pending, cooling_ids=cool)[0].event_id, job.event_id)
        self.assertEqual(self.jobs(cooling_ids=cool, event_ids=pending)[0].event_id, job.event_id)
        self.events = self.events[:1]
        self.assertEqual(self.jobs(pending_ids=pending, cooling_ids=cool)[0].event_id, job.event_id)
        with patch.object(t, 'utc_now', return_value=t.utc_now()+timedelta(hours=13)):
            self.assertEqual(t.cooling_job_ids(self.cache, pending), ())
            self.backend.mark_pending(job)
            self.assertEqual(t.cooling_job_ids(self.cache, pending), ())
        self.backend.mark_complete(job)
        self.assertFalse((self.cache/'pending'/f'{job.event_id}.json').exists())

    def test_short_b_segments_honor_cached_parent_and_original_seeds(self):
        text = ('长期保存原始记录有助于核查数据来源，不能悄悄跳过任何步骤。'*3)
        pieces = t.low_memory_parts(text)
        self.assertEqual(''.join(pieces), text)
        self.assertTrue(all(len(x)<=60 for x in pieces))
        self.assertTrue(all(x.endswith('。') for x in pieces))
        calls = []
        def part(value, seed, cache_only=False):
            calls.append((value,seed,cache_only))
            return None if cache_only else self.site/'part.wav'
        with patch.object(self.backend, '_part', side_effect=part):
            list(self.backend._article_parts(text))
        self.assertEqual(calls, [(text,42,True)] + [(s,42,False) for s in pieces])
        output, meta, expected = self.backend._cache_paths(text,42)
        output.write_bytes(b'old')
        t.write_manifest(meta, dict(expected, audio_sha256=t.file_hash(output)))
        with patch.object(t, 'audio_info'), patch.object(self.backend, '_mlx_synthesize') as synth:
            self.assertEqual(list(self.backend._article_parts(text)), [output])
            synth.assert_not_called()

    def test_no_broken_numbers_or_oversized_word(self):
        text = '在 12:30 以前，累计收到 1,000 条消息。'*3
        for chunk in t.low_memory_parts(text):
            self.assertEqual(chunk.count('12:'), chunk.count('12:30'))
            self.assertEqual(chunk.count('1,'), chunk.count('1,000'))
        self.assertEqual(t.low_memory_parts('x'*88), ['x'*88])

    def test_worker_migration_requires_only_decoder_to_change(self):
        identity = dict(backend='mlx', worker_code_sha256=t.EQUIVALENT_B_WORKER, voice_version='v1')
        prior = t.identity_hash(dict(identity, worker_code_sha256=t.PREVIOUS_B_WORKER))
        self.assertEqual(t.prior_b_signature(identity), prior)
        self.assertNotEqual(t.prior_b_signature(dict(identity, voice_version='v2')), prior)
        self.assertFalse(t.prior_b_signature(dict(identity, worker_code_sha256='unknown')))
        with patch.object(t.tts_mlx_worker, 'source_hash', return_value='unknown'):
            self.assertFalse(t.prior_b_signature(identity))
        job = self.jobs()[0]
        old = self.site/job.audio_path
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_bytes(b'published')
        self.manifest['items'][job.event_id] = dict(status='ready', source_hash=job.source_hash,
            content_hash='historical', audio_path=job.audio_path, voice_version='v1',
            text_version=job.text_version)
        self.assertNotEqual(self.jobs(prior_signature=prior)[0].event_id, job.event_id)
        self.events[0]['zh_title'] += '文章已更新'
        self.assertEqual(self.jobs(prior_signature=prior)[0].event_id, job.event_id)

    def test_long_excerpt_preserves_whole_paragraphs_and_coverage(self):
        from tts_text import _limit_long_excerpt
        rows = [dict(block=i, text='段落'*300, kind='paragraph') for i in range(15)]
        sections = [dict(selected_blocks=list(range(15)))]
        selection = _limit_long_excerpt(rows, sections, 4700)
        self.assertLessEqual(sum(len(row['text'])+1 for row in selection), 4700)
        blocks = [row['block'] for row in selection]
        self.assertEqual(blocks, sections[0]['selected_blocks'])
        self.assertTrue({0, 7, 14}.issubset(blocks))

    def test_only_trailing_ticket_and_copyright_notices_are_removed(self):
        from tts_text import build_narration_plan, narration_chunks
        def paragraph(text):
            return {'type': 'paragraph', 'children': [{'type': 'text', 'text': text}]}
        notice = '【声明：本文由 InfoQ 翻译，未经许可禁止转载。'
        event = event_fixture()
        event['content_blocks'] += [paragraph(notice), paragraph(
            '这是对上文版权声明的讨论，企业应当重视文章的使用权限。' * 30)]
        before = build_narration_plan(event)
        event['content_blocks'] += [
            paragraph('12 月 18–19 日，AICon 全球人工智能开发与应用大会将在北京举办。'),
            paragraph('大会即将开幕，查看更多详情可扫码或联系票务经理进行咨询。'),
            paragraph(notice)]
        after = build_narration_plan(event)
        self.assertGreater(len(narration_chunks(before.text)), 6)
        self.assertEqual(narration_chunks(before.text)[:6], narration_chunks(after.text)[:6])
        self.assertEqual(before.text, after.text)
        self.assertIn('禁止转载', after.text)  # The earlier quote is substantive.
        self.assertNotIn('票务经理', after.text)
        self.assertNotIn('AICon', after.text)
        self.assertEqual([x['reason'] for x in after.omitted[-3:]], ['publishing_metadata']*3)

    def test_auto_prefers_depth_and_rotation_looks_past_short_news(self):
        from copy import deepcopy
        short = self.events[0]
        long, medium = deepcopy(short), deepcopy(short)
        long.update(event_id='111111111111', published='2026-08-11')
        medium.update(event_id='222222222222', published='2026-08-10')
        long['content_blocks'][1]['children'][0]['text'] *= 20
        medium['content_blocks'][1]['children'][0]['text'] *= 9
        self.events = [dict(short, event_id=f'{n:012x}') for n in range(10)] + [long, medium]
        self.assertEqual(self.jobs()[0].event_id, long['event_id'])
        cool = (self.events[0]['event_id'],)
        self.assertEqual(self.jobs(cooling_ids=cool)[0].event_id, medium['event_id'])
        self.assertEqual(self.jobs(event_ids=cool)[0].event_id, cool[0])
        self.assertEqual(self.jobs(pending_ids=cool)[0].event_id, cool[0])
        medium['published'] = '2026-07-01'
        self.assertEqual(self.jobs(cooling_ids=cool)[0].event_id, long['event_id'])
        self.events = self.events[:10]
        self.assertEqual(self.jobs()[0].event_id, cool[0])

    def test_cleanup_only_unlinks_expired_articles_missing_from_catalog(self):
        now = t.utc_now()
        ids = ['aaaaaaaaaaaa', 'bbbbbbbbbbbb', 'cccccccccccc']
        paths = []
        for key, days in zip(ids, (90, 90, 1)):
            rel = f'audio/2026/08/{key}-aaaaaaaaaaaaaaaa.mp3'
            path = self.site/rel
            paths.append(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'ready')
            self.manifest['items'][key] = dict(status='ready', audio_path=rel,
                generated_at=(now-timedelta(days=days)).isoformat())
        removed = t.prune_expired(self.manifest, self.site, 30, now, active_ids=frozenset(ids[:1]))
        self.assertEqual(removed, [ids[1]])
        self.assertEqual([p.exists() for p in paths], [True, False, True])
        self.assertIn(ids[0], self.manifest['items'])

    def _setup_seed_retry(self):
        self.backend.args = SimpleNamespace(model_source='model', reference_audio='reference',
            reference_text_file='transcript', device='mps')
        self.backend.identity.update(mps_high_watermark='.65', mps_low_watermark='.50')

    def test_unsplittable_limit_retries_once_and_caches_actual_seed(self):
        import json
        self._setup_seed_retry()
        text = '原始记录不能悄悄跳过。'
        calls = []
        def synth(payload, output):
            calls.append(payload)
            if len(calls) == 1:
                output.write_bytes(b'rejected')
                return 77, {'reason': 'token_limit'}
            output.write_bytes(b'complete')
            return 0, {'status': 'ready', 'seed': payload['seed']}
        def info(path):
            return dict(sample_rate=24000, duration_seconds=2, sha256=t.file_hash(path))
        with patch.object(self.backend, '_mlx_synthesize', side_effect=synth), \
                patch.object(t, 'audio_info', side_effect=info):
            output = self.backend._part(text, seed=42)
            self.assertEqual(output, self.backend._part(text, seed=42))
        self.assertEqual([c['text'] for c in calls], [text, text])
        seed = calls[1]['seed']
        self.assertNotEqual(seed, 42)
        self.assertFalse(self.backend._cache_paths(text, 42)[0].exists())
        wav, meta, _ = self.backend._cache_paths(text, seed)
        self.assertEqual(output, wav)
        self.assertEqual(wav.read_bytes(), b'complete')
        self.assertEqual(json.loads(meta.read_text())['seed'], seed)

    def test_seed_retry_rejects_second_failure_and_skips_other_codes_and_depths(self):
        self._setup_seed_retry()
        for code, depth, count in [(77, 0, 2), (77, 1, 2), (77, 2, 1), (75, 0, 1), (124, 0, 1)]:
            with self.subTest(code=code, depth=depth), patch.object(
                    self.backend, '_mlx_synthesize', return_value=(code, {})) as synth:
                with self.assertRaisesRegex(RuntimeError, f'exit {code}'):
                    self.backend._part('这段不适合分割。', depth=depth, seed=42)
                self.assertEqual(synth.call_count, count)
                self.assertEqual(list((self.cache/'segments').rglob('*.wav')), [])

    def test_retry_can_split_after_a_short_complete_sentence(self):
        self._setup_seed_retry()
        first = '治理机制运行在智能体循环内部。'
        second = '用量计划定义了每用户每日和每月配额、每分钟节流、每个智能体的上限以及每次会话预算。'
        calls = []
        def synth(payload, output):
            calls.append(payload['text'])
            if len(calls) == 1:
                return 77, {}
            output.write_bytes(b'audio')
            return 0, {}
        with patch.object(self.backend, '_mlx_synthesize', side_effect=synth), \
                patch.object(t, '_join_wavs', side_effect=lambda files, out: out.write_bytes(b'joined')), \
                patch.object(t, 'audio_info', side_effect=lambda path: dict(
                    sample_rate=24000, duration_seconds=2, sha256=t.file_hash(path))):
            self.backend._part(first + second, seed=52)
        self.assertEqual(calls, [first + second, first, second])

    def test_placeholder_page_needs_all_signals(self):
        event = event_fixture()
        event['content_blocks'] = [
            dict(type=kind, children=[dict(type='text', text=text)]) for kind, text in (
                ('paragraph', '谢谢！你的提交已收到！'),
                ('paragraph', '哎呀！提交表单时出错了。'),
                ('heading', '文章标题'),
                ('paragraph', '欢迎加入使用数据库复制进行集中管理和转换的团队。' * 3))]
        self.events = [event]
        self.assertEqual(self.jobs(), [])
        event['content_blocks'][2]['children'][0]['text'] = '提交表单的错误处理'
        self.assertEqual(len(self.jobs()), 1)

    def test_disclosures_require_corresponding_publisher_evidence(self):
        from tts_text import _without_publisher_tail
        def row(i, text, kind='paragraph'):
            return dict(id=str(i), block=i, text=text, kind=kind)
        body = [row(0, '文章结论。')]
        disclosure = row(1, '当您通过我们文章中的链接购买时，我们可能会赚取少量佣金。')
        popular = [row(2, '最受欢迎', 'heading'), row(3, '作者', 'list'),
                   row(4, '标题', 'heading'), row(5, '作者', 'list'), row(6, '标题', 'heading')]
        for tail in [[disclosure], popular, [row(1, '立即开始', 'heading')]]:
            self.assertEqual(_without_publisher_tail(body+tail, [], []), body+tail)
        for tail in [[disclosure]+popular, [row(1, '2026 InfoQ 技术大会 PPT 合集，限时领取。')],
                     [row(1, '立即开始', 'heading'), row(2, '想知道 ClickHouse 的表现？ClickHouse Cloud 提供免费额度。')]]:
            self.assertEqual(_without_publisher_tail(body+tail, [], []), body)
        author = row(1, '作者是营销官。本文转载自作者的LinkedIn通讯。订阅现在。')
        self.assertEqual(_without_publisher_tail(body+[author], [], [])[-1]['text'], '作者是营销官。')
        self.assertIn('订阅现在', author['text'])
        blocks = [dict(children=[dict(type='text', text='更多信息')])]
        blocks.extend(dict(id=str(i), children=[dict(type='text', text='推荐', marks=[dict(type='link')])])
                      for i in (1, 2))
        self.assertEqual(_without_publisher_tail(body+[row(1, '推荐。')], [], blocks), body)

    def test_google_category_needs_publisher_label_and_link(self):
        from tts_text import _without_publisher_tail
        records = [dict(block=0, id='a', kind='paragraph',
                        text='运维成本随之降低。如需开始使用，请立即开始 Google Cloud 免费试用。'),
                   dict(block=2, id='b', kind='list', text='数据分析。')]
        blocks = [dict(children=[dict(type='text', text='发布于')]),
                  dict(items=[dict(children=[dict(marks=[dict(type='link',
                      href='https://cloud.google.com/blog/products/data-analytics')])])])]
        cleaned = _without_publisher_tail(records, [], blocks)
        self.assertEqual([r['text'] for r in cleaned], ['运维成本随之降低。'])
        self.assertEqual(_without_publisher_tail(records, [], [])[1]['text'], '数据分析。')
