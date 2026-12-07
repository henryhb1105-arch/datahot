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
        cut = index[-1]
        start, stop, step = cut.indices(self.shape[-1])
        return DecodeArray((*self.shape[:-1], len(range(start, stop, step))), self.ready)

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
        for frames, expected_windows in [(1,[1]),(300,[300]),(301,[300,26]),(600,[300,325]),(601,[300,325,26])]:
            tokenizer,mx,windows=fake_decoder()
            result=mlx_worker.bounded_decode(tokenizer,DecodeArray((1,frames,16)),mx)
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
                with patch.object(tts_generate,'audio_info',side_effect=info):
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
