import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
import hashlib
import wave
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
import tts_generate
import tts_mlx_worker as mlx_worker


class Codes:
    def __init__(self, values, shape=None):
        self.values = values
        self.shape = shape or (1, len(values), 16)

    def __lt__(self, number):
        return SimpleNamespace(any=lambda: any(value < number for value in self.values))


class DecodeArray:
    def __init__(self, shape, ready=True):
        self.shape, self.ready = shape, ready

    def __getitem__(self, index):
        shape = list(self.shape)
        for axis, cut in enumerate(reversed(index), 1):
            if cut is Ellipsis:
                break
            shape[-axis] = len(range(*cut.indices(shape[-axis])))
        return DecodeArray(tuple(shape), self.ready)

    def squeeze(self, axis):
        assert self.shape[axis] == 1
        return DecodeArray(self.shape[:axis] + self.shape[axis+1:], self.ready)


def fake_decoder():
    """Refuse a second layer before the previous layer has materialized."""
    windows = []
    def layer(name, factor=1, channels=None):
        def call(self, x):
            if not x.ready:raise AssertionError('retained an unevaluated layer graph')
            return DecodeArray((x.shape[0], x.shape[1]*factor, channels or x.shape[2]), False)
        return type(name, (), {'__call__':call})()
    def dequantize(x):
        windows.append(x.shape[-1])
        return DecodeArray((1, 32, x.shape[-1]), False)
    blocks = []
    for factor in [8, 5, 4, 3]:
        block = type('DecoderBlock', (), {})()
        block.block = [layer('SnakeBeta'), layer('DecoderBlockUpsample', factor),
                       *[layer('DecoderResidualUnit') for _ in range(3)]]
        blocks.append(block)
    decoder = SimpleNamespace(total_upsample=1920,quantizer=SimpleNamespace(decode=dequantize),
        pre_conv=layer('CausalConv1d'),pre_transformer=layer('DecoderTransformer'),
        upsample=[[layer('CausalTransposeConv1d',2),layer('ConvNeXtBlock')] for _ in range(2)],
        decoder=[layer('DecoderInitialConv'),*blocks,layer('DecoderOutputSnake'),layer('DecoderOutputConv',channels=1)])
    tokenizer = SimpleNamespace(decode_upsample_rate=1920,decoder=SimpleNamespace(chunked_decode=SimpleNamespace(__self__=decoder)))
    def concatenate(values, axis):
        assert axis == -1 and all(value.ready for value in values)
        return DecodeArray((1,sum(value.shape[-1] for value in values)),False)
    mx = SimpleNamespace(transpose=lambda x, axes:DecodeArray(tuple(x.shape[i] for i in axes),x.ready),
        eval=lambda x:setattr(x,'ready',True),clip=lambda x,low,high:x,concatenate=concatenate)
    return tokenizer, mx, windows


class MlxNarrationTests(unittest.TestCase):
    def test_recycled_model_waits_then_rechecks_startup_before_actual_reload(self):
        clock=[10.0];checks=[];calls=[]
        previous=SimpleNamespace(poll=lambda:0)
        session=SimpleNamespace(process=previous)
        session.close=lambda:setattr(session,"process",None)
        def synthesize(payload,wav,timeout):
            calls.append(clock[0])
            session.process=None if len(calls)==1 else SimpleNamespace()
            return 0,{'status':'ready'}
        session.synthesize=synthesize
        backend=object.__new__(tts_generate.CachedChunkBackend)
        backend.args=SimpleNamespace(resource_guard=SimpleNamespace(check=lambda startup=False:checks.append((clock[0],startup))))
        backend.deadline=1000;backend.session=session;backend.mlx_reload_after=0
        def sleep(seconds):clock[0]+=seconds
        with patch.object(tts_generate.time,'monotonic',side_effect=lambda:clock[0]),patch.object(tts_generate.time,'sleep',side_effect=sleep):
            backend._mlx_synthesize({},Path('unused'))
            self.assertEqual(clock[0],10)
            self.assertEqual(backend.mlx_reload_after,14)
            backend._mlx_synthesize({},Path('unused'))
        self.assertEqual(calls,[10,14])
        self.assertEqual(checks[-1],(14,True))
        self.assertEqual(len([x for x in checks if not x[1]]),4)

    def test_parent_admits_and_reaps_every_segment(self):
        admissions = []
        process = SimpleNamespace(poll=lambda: 0)
        session = SimpleNamespace(process=None, count=0)
        def run(*args):
            session.process = process
            session.count += 1
            return 0, {}
        session.synthesize = run
        session.close = lambda: setattr(session, 'process', None)
        backend = object.__new__(tts_generate.CachedChunkBackend)
        backend.args = SimpleNamespace(resource_guard=SimpleNamespace(check=lambda startup: admissions.append(startup)))
        backend.session = session
        backend.deadline = time.monotonic()+600
        backend.mlx_reload_after = 0
        backend._mlx_synthesize({}, Path('unused'))
        self.assertIsNone(session.process)
        self.assertGreater(backend.mlx_reload_after, time.monotonic()+3)
        backend.mlx_reload_after = 0
        backend._mlx_synthesize({}, Path('unused'))
        self.assertIsNone(session.process)
        self.assertEqual(admissions, [True, True])
        self.assertGreater(backend.mlx_reload_after, time.monotonic()+3)

    def test_lookup_reads_only_requested_bf16_rows_and_rejects_other_shapes(self):
        class IDs(list):
            dtype = SimpleNamespace(kind='i')
            ndim = 2
            shape = (1, 3)
            size = 3
            def min(self): return min(self[0])
            def max(self): return max(self[0])
        class RowBuffer(dict):
            def __missing__(self, key):
                self[key] = bytearray(4096)
                return self[key]
            def view(self, dtype):
                return dtype, list(self.values())
        np = SimpleNamespace(asarray=lambda x:x, uint16='u16', empty=lambda *a, **k:RowBuffer())
        mx = SimpleNamespace(array=lambda x:x, bfloat16='bf16')
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw)/'model.safetensors'
            def write(dtype):
                entry = {'data_offsets':[0,151936*4096], 'shape':[151936,2048], 'dtype':dtype}
                header = json.dumps({'talker.model.text_embedding.weight':entry}).encode()
                path.write_bytes(len(header).to_bytes(8, 'little') + header + b'a'*4096 + b'b'*4096)
            write('BF16')
            with self.assertRaisesRegex(ValueError, 'unsupported text embedding'):
                mlx_worker.text_lookup(raw, mx, np)
            with patch.object(Path, 'stat', return_value=SimpleNamespace(st_size=700_000_000)):
                lookup = mlx_worker.text_lookup(raw, mx, np)
                self.assertEqual(lookup(IDs([[1,0,1]])), ('bf16', [b'b'*4096,b'a'*4096,b'b'*4096]))
                for token in (-1,151936,2):
                    with self.assertRaises(ValueError):
                        lookup(IDs([[0,token,1]]))
                write('F16')
                with self.assertRaisesRegex(ValueError, 'unsupported text embedding'):
                    mlx_worker.text_lookup(raw, mx, np)

    def test_cached_segment_and_final_close_do_not_wait_for_an_unused_model(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);args=SimpleNamespace(cache_dir=root)
            backend=tts_generate.CachedChunkBackend(args,{'backend':'mlx'},time.monotonic()+600)
            output,meta,expected=backend._cache_paths('已经完成的片段',42)
            output.parent.mkdir(parents=True,exist_ok=True)
            with wave.open(str(output),'wb') as f:
                f.setnchannels(1);f.setsampwidth(2);f.setframerate(24000);f.writeframes(b'\0\0'*2400)
            meta.write_text(json.dumps({**expected,'audio_sha256':hashlib.sha256(output.read_bytes()).hexdigest()}))
            backend.mlx_reload_after=time.monotonic()+4
            backend.session=SimpleNamespace(process=None,close=lambda:None)
            with patch.object(tts_generate.time,'sleep',side_effect=AssertionError('cache/close must not wait')), \
                    patch.object(tts_generate,'audio_info',return_value={'duration_seconds':.1}):
                self.assertEqual(backend._part('已经完成的片段',seed=42),output)
                backend.close()
            self.assertEqual(backend.hits,1)

    def test_bounded_decoder_preserves_windows_and_evaluates_between_layers(self):
        for frames, expected_windows in [(1,[1]),(16,[16]),(17,[17]),(300,[300]),(301,[300,26]),(600,[300,325]),(601,[300,325,26])]:
            tokenizer,mx,windows=fake_decoder()
            tiles = []
            mx.clip = lambda x,low,high: tiles.append(x.shape[2]) or x
            result=mlx_worker.bounded_decode(tokenizer,DecodeArray((1,frames,16)),mx)
            self.assertLessEqual(max(tiles), (32+24)*480)
            if frames == 17:
                self.assertEqual(tiles, [32*480, 56*480, 28*480])
            self.assertEqual(result.shape,(1,frames*1920))
            self.assertTrue(result.ready)
            self.assertEqual(windows,expected_windows)

    def test_bounded_decoder_rejects_changed_contract_and_wrong_output_length(self):
        tokenizer,mx,_=fake_decoder()
        tokenizer.decode_upsample_rate=100
        with self.assertRaisesRegex(ValueError,'unsupported MLX decoder'):
            mlx_worker.bounded_decode(tokenizer,DecodeArray((1,301,16)),mx)
        tokenizer,mx,_=fake_decoder()
        decoder=tokenizer.decoder.chunked_decode.__self__
        decoder.decoder[1].block.pop()
        with self.assertRaisesRegex(ValueError,'unsupported MLX decoder'):
            mlx_worker.bounded_decode(tokenizer,DecodeArray((1,301,16)),mx)
        tokenizer,mx,_=fake_decoder()
        mx.clip=lambda x,low,high:DecodeArray((1,1,100),True)
        with self.assertRaisesRegex(ValueError,'complete frames'):
            mlx_worker.bounded_decode(tokenizer,DecodeArray((1,301,16)),mx)

    def test_zero_is_a_frame_not_padding(self):
        self.assertEqual(mlx_worker.explicit_lengths(Codes([4, 0, 6]), 1920), [5760])
        for codes in [Codes([]), Codes([3, -1, 4]), Codes([2], (2, 1, 16)), Codes([2], (1, 1, 15))]:
            with self.assertRaises(ValueError):
                mlx_worker.explicit_lengths(codes, 1920)
        with self.assertRaises(ValueError):
            mlx_worker.explicit_lengths(Codes([1]), 100)

    def test_cache_identity_includes_effective_seed(self):
        with tempfile.TemporaryDirectory() as raw:
            args = SimpleNamespace(cache_dir=Path(raw))
            backend = tts_generate.CachedChunkBackend(args, {'backend': 'mlx'}, time.monotonic()+300)
            try:
                first = backend._cache_paths('相同正文', 42)
                second = backend._cache_paths('相同正文', 43)
                self.assertNotEqual(first[0], second[0])
                self.assertEqual(first[0], backend._cache_paths('相同正文', 42)[0])
                self.assertEqual(first[2]['seed'], 42)
                with self.assertRaises(ValueError):backend._cache_paths('相同正文')
            finally:backend.close()

    def test_reference_cut_uses_integer_frames(self):
        # These complete frame counts expose rounding in int(ref/total*samples).
        for total in (161, 167, 193, 289):
            self.assertEqual(mlx_worker.reference_cut(total, total-100, total*1920),192000)
        for total, generated, samples in ((100,0,192000),(100,100,192000),(100,101,192000),(100,50,191999)):
            with self.assertRaises(ValueError):mlx_worker.reference_cut(total,generated,samples)

    def test_token_limit_retries_safe_parts_and_keeps_diagnostic(self):
        text='先保留原始记录并核查数据来源，再检查重复发生在哪一步。最后使用同一组完整样本重新验证统计结果。'
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw)
            args=SimpleNamespace(cache_dir=root,model_source='model',reference_audio=root/'private.wav',reference_text_file=root/'private.txt',device='mps')
            identity={'backend':'mlx','mps_high_watermark':'.65','mps_low_watermark':'.50'}
            backend=tts_generate.CachedChunkBackend(args,identity,time.monotonic()+600)
            calls=[]
            def synthesize(request,output,timeout):
                calls.append(request)
                if request['text']==text:return 77,{'reason':'token_limit','details':{'generated_tokens':384,'token_limit':384}}
                with wave.open(str(output),'wb') as f:
                    f.setnchannels(1);f.setsampwidth(2);f.setframerate(24000);f.writeframes(b'\0\0'*2400)
                return 0,{'status':'ready'}
            def info(path):
                with wave.open(str(path),'rb') as f:seconds=f.getnframes()/f.getframerate()
                return {'sample_rate':24000,'duration_seconds':seconds,'sha256':hashlib.sha256(Path(path).read_bytes()).hexdigest()}
            backend.session=SimpleNamespace(synthesize=synthesize,close=lambda:None)
            try:
                clock = [time.monotonic()]
                def sleep(seconds): clock[0] += seconds
                with patch.object(tts_generate,'audio_info',side_effect=info), \
                        patch.object(tts_generate.time,'monotonic',side_effect=lambda:clock[0]), \
                        patch.object(tts_generate.time,'sleep',side_effect=sleep):
                    output=backend._part(text,seed=72)
                    self.assertTrue(output.is_file())
                    self.assertEqual(''.join(x['text'] for x in calls[1:]),text)
                    self.assertEqual([x['seed'] for x in calls],[72,72,72])
                    before=len(calls);backend._part(text,seed=72);self.assertEqual(len(calls),before)
                failures=list((root/'failures').glob('*.json'));self.assertEqual(len(failures),1)
                failure=json.loads(failures[0].read_text())
                self.assertEqual(failure['reason'],'token_limit');self.assertEqual(failure['details']['token_limit'],384)
                self.assertNotIn(text,failures[0].read_text());self.assertNotIn('private.txt',failures[0].read_text())
            finally:backend.close()

    # Production event e6fcc9f609bb, logical chunk 10, low-memory part 2.
    lake_left = '这种高效管理结构化、半结构化和非结构化数据的能力赋予数据湖显著优势，'
    lake_right = '使其成为处理各种数据类型的企业的理想选择。'

    def isolated_backend(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        args = SimpleNamespace(cache_dir=root, model_source='model', device='mps',
                               reference_audio=root/'private.wav', reference_text_file=root/'private.txt')
        identity = {'backend': 'mlx', 'mps_high_watermark': '.65', 'mps_low_watermark': '.50'}
        backend = tts_generate.CachedChunkBackend(args, identity, time.monotonic()+600)
        self.addCleanup(backend.close)
        return backend

    def test_split_token_limit_resamples_only_indivisible_child_and_reuses_cache(self):
        backend = self.isolated_backend()
        left, right = self.lake_left, self.lake_right
        text = left + right
        self.assertEqual((len(text), len(left), len(right)), (55, 34, 21))
        alternate = 51 ^ (1 << 30)
        calls = []

        def synthesize(request, output):
            pair = request['text'], request['seed']
            calls.append(pair)
            if pair in ((text, 51), (left, 51)):
                return 77, {'reason': 'token_limit'}
            with wave.open(str(output), 'wb') as audio:
                audio.setparams((1, 2, 24000, 0, 'NONE', 'not compressed'))
                audio.writeframes(bytes(4800))
            return 0, {'status': 'ready'}

        def info(path):
            return {'sample_rate': 24000, 'duration_seconds': 0.1,
                    'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}

        with patch.object(backend, '_mlx_synthesize', side_effect=synthesize), \
                patch.object(tts_generate, 'audio_info', side_effect=info):
            self.assertIsNone(backend._part(text, seed=51, cache_only=True))
            joined = backend._part(text, seed=51)
            with wave.open(str(joined), 'rb') as audio:
                self.assertEqual(audio.getnframes(), 2 * 2400 + round(24000 * .14))
            self.assertFalse(backend._cache_paths(left, 51)[0].exists())
            wav, meta, _ = backend._cache_paths(left, alternate)
            self.assertEqual(json.loads(meta.read_text())['seed'], alternate)
            self.assertEqual(backend._part(left, depth=1, seed=51, cache_only=True), wav)
            self.assertEqual(backend._part(left, depth=1, seed=51), wav)
            self.assertEqual(backend._part(text, seed=51), joined)
        self.assertEqual(calls, [(text, 51), (left, 51), (left, alternate), (right, 51)])

    def test_persistent_token_limit_never_joins_or_caches_incomplete_article(self):
        backend = self.isolated_backend()
        with patch.object(backend, '_mlx_synthesize', return_value=(77, {'reason': 'token_limit'})) as worker:
            with self.assertRaisesRegex(RuntimeError, 'exit 77'):
                backend._part(self.lake_left + self.lake_right, seed=51)
        self.assertEqual([(len(c.args[0]['text']), c.args[0]['seed']) for c in worker.call_args_list],
                         [(55, 51), (34, 51), (34, 51 ^ (1 << 30))])
        failures = (backend.cache_dir/'failures').glob('*.json')
        self.assertEqual(sorted(json.loads(p.read_text())['retry_depth'] for p in failures), [0, 1, 2])
        self.assertFalse(list(backend.cache_dir.rglob('*.wav')))

    def test_unsplittable_retry_bounds_and_exit_codes(self):
        alternate = 51 ^ (1 << 30)
        for depth, code, seed, expected in (
            (0, 77, 51, [51, alternate]), (1, 77, 51, [51, alternate]),
            (2, 77, 51, [51]), (0, 77, alternate, [alternate]),
            (1, 75, 51, [51]), (1, 124, 51, [51]),
        ):
            with self.subTest(depth=depth, code=code, seed=seed):
                backend = self.isolated_backend()
                with patch.object(backend, '_mlx_synthesize', return_value=(code, {})) as worker:
                    with self.assertRaisesRegex(RuntimeError, f'exit {code}'):
                        backend._part(self.lake_left, depth=depth, seed=seed)
                self.assertEqual([c.args[0]['seed'] for c in worker.call_args_list], expected)
                self.assertFalse(list(backend.cache_dir.rglob('*.wav')))

    def test_session_recycles_after_four_and_reaps_timeout(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);worker=root/'fake.py'
            worker.write_text("import sys,json,os,time\nfor line in sys.stdin:\n r=json.loads(line)\n if r.get('hang'):time.sleep(10)\n print(json.dumps({'exit_code':0,'pid':os.getpid(),'seed':r['seed']}),flush=True)\n")
            session=mlx_worker.MlxSession(worker,'unused',root/'runtime')
            try:
                rows=[session.synthesize({'seed':42+i},root/'audio.wav',2)[1] for i in range(5)]
                self.assertEqual(len({row['pid'] for row in rows[:4]}),1)
                self.assertNotEqual(rows[3]['pid'],rows[4]['pid'])
                self.assertEqual([row['seed'] for row in rows],list(range(42,47)))
                child=session.process
                code,_=session.synthesize({'seed':47,'hang':True},root/'audio.wav',.05)
                self.assertEqual(code,124)
                self.assertIsNotNone(child.poll())
                self.assertIsNone(session.process)
            finally:session.close()

    def test_interruption_reaps_resident_worker(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);worker=root/'fake.py'
            worker.write_text("import sys,json,time\nfor line in sys.stdin:\n print(json.dumps({'exit_code':0}),flush=True)\n")
            session=mlx_worker.MlxSession(worker,'unused',root/'runtime')
            session.synthesize({'seed':42},root/'audio.wav',2)
            child=session.process
            with patch.object(mlx_worker.select,'select',side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):session.synthesize({'seed':43},root/'audio.wav',2)
            self.assertIsNotNone(child.poll())
            self.assertIsNone(session.process)

    def test_model_mismatch_is_explicit_failure(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw)
            (root/'config.json').write_text(json.dumps({'tts_model_size':'1b7','tts_model_type':'base','quantization':{'bits':4,'group_size':64}}))
            with self.assertRaisesRegex(ValueError,'reviewed'):
                mlx_worker.model_config(str(root))


if __name__ == '__main__':unittest.main()
