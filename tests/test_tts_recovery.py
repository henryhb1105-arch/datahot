"""Offline recovery checks. No model, private voice material or real cache."""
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
import tts_generate as t
from test_tts import event_fixture


class NarrationBoundaryTests(unittest.TestCase):
    def test_credit_list_omitted_but_source_thanks_and_counts_remain(self):
        event = event_fixture()
        names = '、'.join('@author' + str(i) for i in range(14)) + ' 和 @last。'
        paragraphs = ['此次发布包含 200 项更改，并欢迎 15 位首次贡献者。',
                      '欢迎我们的首次贡献者：' + names,
                      '感谢所有为此次发布做出贡献并帮助验证的人员！',
                      '团队邀请 @member、@other 和 @third 负责验证。',
                      '欢迎新贡献者：@alex、@lee 和 @chris 已验证所有样本。']
        event['content_blocks'] = [
            {'type': 'paragraph', 'id': f'p-{i}', 'children': [{'type': 'text', 'text': s}]}
            for i, s in enumerate(paragraphs)]
        plan = t.build_narration_plan(event)
        self.assertEqual(plan.mode, 'excerpt')
        self.assertNotIn('@author', plan.text)
        self.assertEqual([r['text'] for r in plan.selected], paragraphs[:1] + paragraphs[2:])
        self.assertEqual([(r['block'], r['reason']) for r in plan.omitted], [(1, 'contributor_credits')])
        self.assertTrue(t.narration_chunks(plan.text))
        event['content_blocks'][1]['children'][0]['text'] = paragraphs[1].replace('@last', '@new')
        changed = t.build_narration_plan(event)
        self.assertNotEqual(plan.source_hash, changed.source_hash)
        self.assertEqual(plan.text, changed.text)

    def test_heading_anchors_and_list_separators_only_change_spoken_text(self):
        event = event_fixture()
        event['content_blocks'] = [
            {'type': 'heading', 'children': [{'type': 'text', 'text': 'Postgres WAL 🔗'}]},
            {'type': 'list', 'items': [
                {'children': [{'type': 'text', 'text': '第一项说明 WAL 的用途。'}]},
                {'children': [{'type': 'text', 'text': '第二项说明 WAL 的更新过程。'}]},
            ]},
            {'type': 'paragraph', 'children': [{'type': 'text', 'text': '状态图标 🔗 表示关联的数据源。'}]},
        ]
        plan = t.build_narration_plan(event)
        self.assertIn('Postgres 预写日志\n', plan.text)
        self.assertIn('第一项说明 预写日志 的用途。第二项说明 预写日志 的更新过程。', plan.text)
        self.assertIn('状态图标 🔗 表示关联的数据源。', plan.text)
        self.assertIn('。；', plan.selected[1]['text'])
        for row in plan.selected:
            original = row['text']
            rebuilt = original
            for change in reversed(plan.spoken_normalizations):
                if change['block'] != row['block']:
                    continue
                left, right = change['source_start'], change['source_end']
                self.assertEqual(original[left:right], change['original'])
                rebuilt = rebuilt[:left] + change['spoken'] + rebuilt[right:]
            self.assertIn(rebuilt, plan.text)

    def test_binary_decimal_units_and_variable_have_exact_source_offsets(self):
        event = event_fixture()
        original = ('内存从 464 MiB 增加到了 480 MiB。日志还有 128 KiB 和 7.5 GiB，'
                    '另外分配了 920 MB 和 16 GB。请求从 463.83 MiB 降到了 463.84 MiB。'
                    '若初始ACV每年x%每年增长，长期增长率将为 100% + x%。')
        event['content_blocks'] = [{'type': 'paragraph', 'children': [{'type': 'text', 'text': original}]}]
        plan = t.build_narration_plan(event)
        expected = ('内存从464二进制兆字节增加到了480二进制兆字节。日志还有128二进制千字节和7.5二进制吉字节，'
                    '另外分配了920兆字节和16吉字节。请求从463.83二进制兆字节降到了463.84二进制兆字节。'
                    '若初始ACV每年增长百分之艾克斯，长期增长率将为 100% + 百分之艾克斯。')
        self.assertTrue(plan.text.endswith(expected))
        self.assertEqual(plan.selected[0]['text'], original)
        self.assertEqual(len(plan.spoken_normalizations), 10)
        rebuilt = original
        for change in reversed(plan.spoken_normalizations):
            left, right = change['source_start'], change['source_end']
            self.assertEqual(original[left:right], change['original'])
            self.assertEqual((change['block'], change['id']), (0, plan.selected[0]['id']))
            rebuilt = rebuilt[:left] + change['spoken'] + rebuilt[right:]
        self.assertEqual(rebuilt, expected)

    def test_byte_units_require_independent_numeric_argument_and_correct_case(self):
        from tts_text import _spoken_source_text
        text = (r'RUBY128MiB cache_12GB x-24MB ./7.5GiB /16GB/ C:\tools\8GB 4MiB.bin '
                r'4MiB/s 12GiBs 8MiB_2 1.7.5GB 20Gb 30Mib 24mb 5gib 8MBps 9MiB-flag '
                r'The MiB in MiB is binary. 32 megabytes and KB are units.')
        self.assertEqual(_spoken_source_text(text, False), (text, []))
        spoken, _ = _spoken_source_text('1,024.25MiB、2TiB、32KB、4TB、1.25GB。', False)
        self.assertEqual(spoken, '1,024.25二进制兆字节、2二进制太字节、32千字节、4太字节、1.25吉字节。')

    def test_percentage_variable_is_not_a_path_operator_or_word_suffix(self):
        from tts_text import _spoken_source_text
        text = (r'x轴是年份，2 x 3、2x%、3×x%、x%2、x%20、X%、prefix%、id_x% 和 /x%/。'
                r'模块 C:\bin\x%.txt 保留，x+y 和 x % 2 不变。')
        self.assertEqual(_spoken_source_text(text, False), (text, []))
        spoken, changes = _spoken_source_text('每年增长x%，总计 100% + x%。', False)
        self.assertEqual(spoken, '每年增长百分之艾克斯，总计 100% + 百分之艾克斯。')
        self.assertEqual([v['original'] for v in changes], ['x%', 'x%'])

    def test_spoken_checksum_and_enumeration_preserve_original_and_offsets(self):
        from tts_text import _spoken_source_text
        text = '签名和SHA-512 校验和。面临两类问题：一是速度，二是稳定性。'
        spoken, changes = _spoken_source_text(text, False, 'paragraph')
        self.assertEqual(spoken, '签名和S H A 五一二 校验和。面临两种问题：一是速度，二是稳定性。')
        self.assertEqual([c['original'] for c in changes], ['SHA-512', '两类'])
        restored = text
        for c in reversed(changes):
            start, end = c['source_start'], c['source_end']
            self.assertEqual(text[start:end], c['original'])
            restored = restored[:start] + c['spoken'] + restored[end:]
        self.assertEqual(restored, spoken)
        keep = 'SHA-512.txt ./SHA-512 校验和 my_SHA-512 校验和以及 SHA-512/256。两类模型。'
        self.assertEqual(_spoken_source_text(keep, False, 'paragraph'), (keep, []))

    def test_list_boundary_fallback_is_lossless_and_preserves_normal_chunking(self):
        items = ['data_pipeline_' + str(i) for i in range(18)]
        body = '依赖列表：' + '、'.join(items) + '。'
        with self.assertRaisesRegex(ValueError, 'no safe chunk boundary'):
            t.narration_chunks(body)
        chunks = t._article_chunks(body)
        self.assertEqual(''.join(chunks).replace('\n', ''), body)
        self.assertTrue(all(len(chunk) <= 100 for chunk in chunks))
        self.assertTrue(all(any(item in c for c in chunks) for item in items))
        normal = '生产环境包括销售、财务、数据平台和治理工作流。' * 8
        self.assertEqual(t._article_chunks(normal), t.narration_chunks(normal))
        with self.assertRaises(ValueError):
            t._article_chunks('短项、' + 'x' * 150)


class TokenRecoveryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.args = SimpleNamespace(cache_dir=self.root, model_source='fake', device='mps',
                                    reference_audio='unused.wav', reference_text_file='unused.txt')
        self.identity = dict(backend='mlx', mps_high_watermark='.65', mps_low_watermark='.50')
        self.backend = self.new_backend()
        info = patch.object(t, 'audio_info', side_effect=self.wav_info)
        info.start()
        self.addCleanup(info.stop)

    def new_backend(self):
        backend = t.CachedChunkBackend(self.args, self.identity, time.monotonic()+300)
        self.addCleanup(backend.close)
        return backend

    @staticmethod
    def wav_info(path):
        with wave.open(str(path)) as stream:
            return {'duration_seconds': stream.getnframes()/stream.getframerate(),
                    'sample_rate': stream.getframerate(), 'sha256': t.file_hash(path)}

    @staticmethod
    def complete(request, output):
        with wave.open(str(output), 'wb') as stream:
            stream.setparams((1, 2, 24000, 0, 'NONE', 'not compressed'))
            stream.writeframes(bytes(4800))
        return 0, {'status': 'ready', 'seed': request['seed']}

    @staticmethod
    def limited():
        return 77, {'reason': 'token_limit', 'details': {'generated_tokens': 384, 'token_limit': 384}}

    def test_retries_use_complete_short_clauses_without_splitting_units(self):
        examples = [
            (49, '这可能看起来很奇怪，因为NRR会复利增长而客户价值不会，', '但只要客户增长率超过扩张率，'),
            (54, '实际上将虚拟内存使用量从 464 MiB ', '增加到了 480 MiB。'),
            (80, '在多轮对话后往往面临两类问题：', '一是多表关联时容易出错，二是前后数据的口径不一致。'),
        ]
        for seed, left, right in examples:
            text = left + right
            calls = []
            def render(request, output):
                calls.append((request['text'], request['seed']))
                if request['text'] == text:
                    return self.limited()
                return self.complete(request, output)
            with self.subTest(seed=seed), patch.object(self.backend, '_mlx_synthesize', side_effect=render):
                path = self.backend._part(text, seed=seed)
                self.assertEqual(self.backend._part(text, seed=seed), path)
                self.assertEqual(calls, [(text, seed), (left.strip(), seed), (right, seed)])
                self.assertAlmostEqual(self.wav_info(path)['duration_seconds'], .34)

    def test_known_failure_and_complete_child_resume_after_pressure(self):
        left, right = '在多轮对话后往往面临两类问题：', '一是多表关联时容易出错，二是前后数据的口径不一致。'
        text = left + right
        def render(request, output):
            if request['text'] == text:
                return self.limited()
            if request['text'] == left:
                return self.complete(request, output)
            raise t.ResourceDeferred('memory_headroom')
        with patch.object(self.backend, '_mlx_synthesize', side_effect=render):
            with self.assertRaises(t.ResourceDeferred):
                self.backend._part(text, seed=80)
        self.assertFalse(self.backend._cache_paths(text, 80)[0].exists())
        resumed = self.new_backend()
        with patch.object(resumed, '_mlx_synthesize', side_effect=self.complete) as worker:
            self.assertTrue(resumed._part(text, seed=80).exists())
            self.assertEqual([c.args[0]['text'] for c in worker.call_args_list], [right])
        self.assertEqual(len(list((self.root/'failures').glob('*.json'))), 1)

    def test_unverified_or_irrelevant_receipt_never_bypasses_render(self):
        text = '实际上将虚拟内存使用量从 464 MiB 增加到了 480 MiB。'
        output, _, expected = self.backend._cache_paths(text, 54)
        failure_dir = self.root/'failures'
        failure_dir.mkdir()
        receipt = dict(expected, exit_code=77, retry_depth=0, characters=len(text), **self.limited()[1])
        for i, change in enumerate([{'details': {'generated_tokens': 383, 'token_limit': 384}},
                                    {'seed': 55}, {'retry_depth': 1}, {'synthesis_signature': 'other'},
                                    {'text_sha256': 'other'}, {'exit_code': 75}, {'reason': 'memory_limit'}]):
            (failure_dir/f'{output.stem}-{i}.json').write_text(json.dumps({**receipt, **change}))
        (failure_dir/f'{output.stem}-bad.json').write_text('{')
        with patch.object(self.backend, '_mlx_synthesize', side_effect=self.complete) as worker:
            self.backend._part(text, seed=54)
            self.assertEqual([c.args[0]['text'] for c in worker.call_args_list], [text])

    def test_new_shorter_retry_is_for_token_limit_only(self):
        text = '在多轮对话后往往面临两类问题：一是多表关联时容易出错，二是前后数据的口径不一致。'
        for code in [1, 75, 124]:
            with self.subTest(code=code), patch.object(
                    self.backend, '_mlx_synthesize', return_value=(code, {})) as worker:
                with self.assertRaisesRegex(RuntimeError, 'exit ' + str(code)):
                    self.backend._part(text, seed=80)
                self.assertEqual(worker.call_count, 1)
        self.assertFalse(list(self.root.rglob('*.wav')))
