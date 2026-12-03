import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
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


class MlxNarrationTests(unittest.TestCase):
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
