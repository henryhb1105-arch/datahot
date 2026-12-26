import importlib.util
import json
import math
import os
from pathlib import Path
import signal
import shutil
import subprocess
import struct
import sys
import tempfile
import time
import unittest
import wave
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'pipeline'))
import tts_resources as resources


def healthy():
    return {'pressure':1,'available_bytes':10*resources.GIB,'disk_free_bytes':12*resources.GIB}


class ResourceTests(unittest.TestCase):
    def test_only_transient_unfinished_auto_runs_recover_within_original_deadline(self):
        import tts_generate as generation
        warning = {'completed_articles': 0, 'reason': 'memory_pressure', 'snapshot': {'pressure': 2}}
        with tempfile.TemporaryDirectory() as raw, patch.object(generation.time, 'sleep') as sleep, \
                patch.object(generation.time, 'monotonic', return_value=0), \
                patch.object(generation, 'run_attempt') as attempt:
            status = Path(raw)/'run.json'
            status.write_text('{}')
            status.with_suffix('.pressure.json').write_text('{}')
            def run(auto=True, deadline=2400):
                return generation.run_with_recovery(SimpleNamespace(), 'source-v2', (), deadline, status, auto)
            attempt.return_value = (78, warning)
            self.assertEqual(run(), 78)
            self.assertEqual(attempt.call_count, 3)
            self.assertEqual([call.args[0] for call in sleep.call_args_list], [60, 120])
            self.assertTrue(status.with_suffix('.before-60.pressure.json').exists())
            self.assertFalse(status.with_suffix('.pressure.json').exists())
            sleep.reset_mock()
            for change in [{'completed_articles': 1}, {'snapshot': {'pressure': 4}},
                           {'reason': 'disk_headroom'}, {'reason': 'external_stop'},
                           {'reason': 'resource_probe_unavailable'}, {'receipt_unavailable': True}]:
                attempt.return_value = (78, {**warning, **change})
                self.assertEqual(run(), 78)
            attempt.return_value = (78, warning)
            self.assertEqual(run(auto=False), 78)
            self.assertEqual(run(deadline=210), 78)
            sleep.assert_not_called()
            attempt.side_effect = [(78, warning), (0, {})]
            self.assertEqual(run(), 0)
            sleep.assert_called_once_with(60)

    def test_unloaded_wait_rechecks_startup_and_never_waits_through_warning(self):
        import tts_generate as generation
        headroom = resources.ResourceDeferred('memory_headroom', {**healthy(), 'available_bytes': 3*resources.GIB})
        warning = resources.ResourceDeferred('memory_pressure', {'pressure': 2, 'available_bytes': 4*resources.GIB})
        with patch.object(generation.time, 'sleep') as sleep, \
                patch.object(resources.ResourceGuard, 'check', side_effect=[headroom, None, warning]) as check:
            guard = resources.ResourceGuard([], Path('unused'))
            generation.wait_for_admission(guard, time.monotonic()+600)
            with self.assertRaises(resources.ResourceDeferred):
                generation.wait_for_admission(guard, time.monotonic()+600)
            sleep.assert_called_once_with(5)
            self.assertTrue(all(call.kwargs['startup'] for call in check.call_args_list))

    def test_unloaded_grace_is_bounded_by_recovery_and_job_budget(self):
        import tts_generate as generation
        short = resources.ResourceDeferred('memory_headroom', {**healthy(), 'available_bytes': 3*resources.GIB})
        for deadline, expected in ((600, 24), (170, 4)):
            clock = [0]
            def advance(delay):
                clock[0] += delay
            with patch.object(generation.time, 'monotonic', side_effect=lambda: clock[0]), \
                    patch.object(generation.time, 'sleep', side_effect=advance) as sleep, \
                    patch.object(resources.ResourceGuard, 'check', side_effect=short):
                with self.assertRaises(resources.ResourceDeferred):
                    generation.wait_for_admission(resources.ResourceGuard([], Path('unused')), deadline)
                self.assertEqual(sleep.call_count, expected)

    def test_admission_thresholds_and_invalid_readings_fail_closed(self):
        for startup, memory, disk in [(True, resources.START_MEMORY, 8), (False, resources.RUN_MEMORY, 4)]:
            value = {**healthy(), 'available_bytes': memory, 'disk_free_bytes': disk * resources.GIB}
            self.assertIsNone(resources.reason_for(value, startup))
            self.assertEqual(resources.reason_for({**value, 'available_bytes': memory - 1}, startup), 'memory_headroom')
            self.assertEqual(resources.reason_for({**value, 'disk_free_bytes': disk * resources.GIB - 1}, startup), 'disk_headroom')
        # Critical pressure (4) always defers regardless of available memory.
        for startup in (True, False):
            self.assertEqual(resources.reason_for({**healthy(), 'pressure': 4}, startup), 'memory_pressure')
        # Warning pressure (2) defers below warn floors (5 GiB start / 3 GiB run), admits above.
        for startup, warn_floor in [(True, resources.WARN_START_MEMORY), (False, resources.WARN_RUN_MEMORY)]:
            self.assertIsNone(resources.reason_for({**healthy(), 'pressure': 2, 'available_bytes': warn_floor}, startup))
            self.assertEqual(
                resources.reason_for({**healthy(), 'pressure': 2, 'available_bytes': warn_floor - 1}, startup),
                'memory_pressure',
            )
        self.assertEqual(resources.reason_for({**healthy(), 'tts_rss_bytes': resources.MAX_RSS}), 'tts_rss_budget')
        for invalid in [{},{'probe_error':True},{**healthy(),'pressure':9},
                        {**healthy(),'sampled_at':time.time()-10},
                        *[{**healthy(),'available_bytes':number} for number in [None,-1,float('nan'),float('inf'),'10',True]]]:
            self.assertEqual(resources.reason_for(invalid),'resource_probe_unavailable')

    def test_macos_uses_os_pressure_and_percentage_not_raw_free_pages(self):
        with patch.object(resources.sys,'platform','darwin'), patch.object(resources,'_output',side_effect=['1\n17179869184\n','System-wide memory free percentage: 50%\n']):
            value=resources.snapshot([Path(tempfile.gettempdir())])
        self.assertEqual(value['available_bytes'],8*resources.GIB)
        self.assertEqual(value['pressure'],1)
        with patch.object(resources,'_output',side_effect=subprocess.TimeoutExpired('probe',1)):
            self.assertTrue(resources.snapshot([ROOT]).get('probe_error')) if sys.platform=='darwin' else None

    def test_preflight_never_launches_monitor_when_unsafe(self):
        with tempfile.TemporaryDirectory() as raw, patch.object(resources,'snapshot',return_value={**healthy(),'pressure':4}), patch.object(resources.subprocess,'Popen') as launch:
            with self.assertRaises(resources.ResourceDeferred):
                with resources.ResourceGuard([Path(raw)],Path(raw)/'status.json'):
                    self.fail('unsafe body entered')
            launch.assert_not_called()

    def test_capacity_receipts_do_not_trigger_resource_retries_or_hide_failures(self):
        import tts_generate as generation
        reserve = generation.MAX_ITEM_BYTES
        cases = [
            # Stub outcomes apply only after admission. A first success consumes
            # a byte of headroom even when the initial reserve fits exactly.
            # planned, audio left, site left, outcomes, exit, status, deferral counts
            (0, 11_311_828, reserve, [], 0, 'completed', {}),
            (1, 11_311_828, reserve, [], 0, 'deferred', {'published_capacity_reserve': 1}),
            (2, 11_311_828, reserve, [], 0, 'deferred', {'published_capacity_reserve': 2}),
            (1, reserve, reserve-1, [], 0, 'deferred', {'published_capacity_reserve': 1}),
            (1, reserve, reserve, ['ok'], 0, 'completed', {}),
            (2, reserve, reserve, ['ok'], 0, 'deferred', {'published_capacity_reserve': 1}),
            (1, reserve, reserve, ['large'], 0, 'deferred', {'per_article_capacity': 1}),
            (3, reserve, reserve, ['large', 'ok'], 0, 'deferred',
             {'per_article_capacity': 1, 'published_capacity_reserve': 1}),
            (2, reserve, reserve, ['error', 'large'], 1, 'failed', {'per_article_capacity': 1}),
            (3, reserve, reserve, ['error', 'ok'], 0, 'failed', {'published_capacity_reserve': 1}),
        ]
        for n, audio, site, outcomes, code, status, reasons in cases:
            with self.subTest(planned=n, audio=audio, site=site, outcomes=outcomes), tempfile.TemporaryDirectory() as raw:
                root = Path(raw)
                with patch.object(sys, 'argv', ['tts_generate']):
                    args = generation.parse_args()
                args.site_root = root
                args.cache_dir, args.lock_file = root/'cache', root/'lock'
                args.data, args.manifest, args.run_status = root/'data.json', root/'manifest.json', root/'result.json'
                args.data.write_text('{"events":[]}')
                args.reference_audio = args.reference_text_file = root/'fixture'
                args.reference_text_file.write_text('fixture')
                args.model_source, args.profile, args.backend, args.event_ids = 'fixture', 'source-v2', 'mlx', ''
                keys = ['117e8d3b5016', 'abcdef123456', '0123456789ab']
                jobs = [generation.NarrationJob(key, '示例。', key*4, f'audio/2026/12/{key}-{key}.mp3', '2026-12-07')
                        for key in keys[:n]]
                capacity = {'audio_bytes': generation.MAX_AUDIO_BYTES-audio,
                            'site_bytes': generation.MAX_SITE_BYTES-site, 'files': {}}
                effects = {'ok': None, 'large': generation.ItemCapacityExceeded(), 'error': RuntimeError()}
                with (
                    patch.object(generation, 'parse_args', return_value=args),
                    patch.object(generation, 'synthesis_identity', return_value={'model': 'fixture'}),
                    patch.object(generation, 'published_capacity', return_value=capacity),
                    patch.object(generation, 'select_jobs', return_value=jobs) as select,
                    patch.object(generation.CachedChunkBackend, 'synthesize',
                                 side_effect=[effects[item] for item in outcomes]) as synth,
                    patch.object(generation, 'encode_mp3', side_effect=lambda _, path, **kw: path.write_bytes(b'x')),
                    patch.object(generation, 'audio_info', return_value={'duration_seconds': 1, 'bytes': 1, 'sha256': 'fixture'}),
                    patch.object(resources.ResourceGuard, '__enter__', lambda guard: guard),
                    patch.object(resources, 'snapshot', return_value=healthy()),
                    patch.object(generation.time, 'sleep') as sleep,
                ):
                    self.assertEqual(generation.main(), code)
                sleep.assert_not_called()
                select.assert_called_once()
                self.assertEqual(synth.call_count, len(outcomes))
                receipt = json.loads(args.run_status.read_text())
                self.assertEqual(receipt['status'], status)
                self.assertEqual(receipt['planned_articles'], n)
                self.assertEqual(receipt['completed_articles'], outcomes.count('ok'))
                self.assertEqual(receipt['failed_articles'], outcomes.count('error'))
                self.assertEqual(receipt['deferred_articles'], sum(reasons.values()))
                self.assertEqual(receipt.get('deferred_reasons', {}), reasons)
                if status == 'deferred':
                    self.assertEqual(receipt['reason'], next(iter(reasons)) if len(reasons)==1 else 'multiple_capacity_limits')
                else:
                    self.assertNotIn('reason', receipt)
                if 'published_capacity_reserve' in reasons:
                    self.assertEqual(receipt['reserve_bytes'], reserve)
                    self.assertEqual(receipt['audio_headroom_bytes'], audio-outcomes.count('ok'))
                    self.assertEqual(receipt['site_headroom_bytes'], site-outcomes.count('ok'))
                manifest = json.loads(args.manifest.read_text())
                self.assertEqual(set(manifest['items']), {k for k, result in zip(keys, outcomes) if result == 'ok'})
                for record in manifest['items'].values():
                    self.assertEqual((root/record['audio_path']).read_bytes(), b'x')

    def test_receipt_counts_durable_articles_not_legacy_default_fields(self):
        import tts_generate as generation
        for completed in (0,1):
            with self.subTest(completed=completed), tempfile.TemporaryDirectory() as raw:
                root=Path(raw)
                with patch.object(sys,'argv',['tts_generate']):args=generation.parse_args()
                args.site_root=root;args.cache_dir=root/'cache';args.lock_file=root/'lock'
                args.data=root/'latest.json';args.data.write_text('{"events":[]}')
                args.manifest=root/'manifest.json';args.run_status=root/'result.json'
                args.reference_audio=root/'private.wav';args.reference_audio.write_bytes(b'fixture')
                args.reference_text_file=root/'private.txt';args.reference_text_file.write_text('fixture')
                args.model_source='fake';args.profile='legacy';args.backend='qwen';args.event_ids=''
                sparse={'status':'ready','content_hash':'old','audio_path':'audio/2026/12/0123456789ab-bbbbbbbbbbbb.mp3'}
                original={'items':{'0123456789ab':sparse},'voice_version':'old'}
                generation.write_manifest(args.manifest,original)
                original_bytes=args.manifest.read_bytes()
                jobs=[generation.NarrationJob('abcdef123456','完整首篇。','a'*64,'audio/2026/12/abcdef123456-aaaaaaaaaaaa.mp3','2026-12-07'),
                      generation.NarrationJob('0123456789ab','完整次篇。','c'*64,'audio/2026/12/0123456789ab-cccccccccccc.mp3','2026-12-07')]
                calls=0
                def synthesize(text,output):
                    nonlocal calls
                    calls+=1
                    if calls>completed:raise resources.ResourceDeferred('memory_pressure')
                    output.write_bytes(b'validated fixture')
                backend=SimpleNamespace(synthesize=synthesize,close=lambda:None)
                with patch.object(generation,'parse_args',return_value=args), \
                     patch.object(generation,'select_jobs',return_value=jobs), \
                     patch.object(generation,'QwenVoiceCloneBackend',return_value=backend), \
                     patch.object(generation,'encode_mp3',side_effect=lambda source,target,**_:target.write_bytes(b'encoded fixture')), \
                     patch.object(generation,'audio_info',return_value={'duration_seconds':1,'bytes':15,'sha256':'fixture'}), \
                     patch.object(resources.ResourceGuard,'__enter__',lambda guard:guard), \
                     patch.object(resources,'snapshot',return_value=healthy()):
                    self.assertEqual(generation.main(),78)
                receipt=json.loads(args.run_status.read_text())
                self.assertEqual(receipt['status'],'deferred')
                self.assertEqual(receipt['completed_articles'],completed)
                if completed==0:self.assertEqual(args.manifest.read_bytes(),original_bytes)
                else:self.assertEqual(json.loads(args.manifest.read_text())['items']['abcdef123456']['status'],'ready')

    def test_monitor_death_interrupts_parent_fail_closed(self):
        with tempfile.TemporaryDirectory() as raw, patch.object(resources,'snapshot',return_value=healthy()):
            guard=resources.ResourceGuard([Path(raw)],Path(raw)/'status.json')
            with self.assertRaises(resources.ResourceDeferred):
                with guard:
                    guard.process.kill()
                    time.sleep(3)
            self.assertIsNotNone(guard.process.poll())

    def test_watch_reaps_only_owned_stuck_parent_and_child(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);marker=root/'child.json'
            child_source='import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);time.sleep(60)'
            parent_source=f'''import signal,subprocess,sys,time,json
from pathlib import Path
signal.signal(signal.SIGUSR1,signal.SIG_IGN)
signal.signal(signal.SIGTERM,signal.SIG_IGN)
child=subprocess.Popen([sys.executable,'-c',{child_source!r}])
Path({str(marker)!r}).write_text(json.dumps({{'pid':child.pid}}))
time.sleep(60)
'''
            parent=subprocess.Popen([sys.executable,'-c',parent_source],start_new_session=True)
            sentinel=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'],start_new_session=True)
            child_pid=None;watcher=None
            try:
                deadline=time.monotonic()+5
                while not marker.exists() and time.monotonic()<deadline:time.sleep(.02)
                self.assertTrue(marker.exists());child_pid=json.loads(marker.read_text())['pid']
                birth=resources.processes()[parent.pid]['birth']
                source=f'''import sys
from pathlib import Path
sys.path.insert(0,{str(ROOT/'pipeline')!r})
import tts_resources as r
raise SystemExit(r.watch({parent.pid},{birth!r},[Path({raw!r})],Path({str(root/'pressure.json')!r}),sampler=lambda _:{{'pressure':4,'available_bytes':10*r.GIB,'disk_free_bytes':10*r.GIB}},interval=.05))
'''
                started=time.monotonic();watcher=subprocess.Popen([sys.executable,'-I','-S','-c',source])
                self.assertEqual(watcher.wait(timeout=15),78)
                self.assertLess(time.monotonic()-started,12)
                parent.wait(timeout=2)
                # A killed orphan may briefly remain a zombie before OS reaping.
                state=subprocess.run(['/bin/ps','-p',str(child_pid),'-o','stat='],capture_output=True,text=True).stdout.strip()
                self.assertTrue(not state or state.startswith('Z'),state)
                self.assertIsNone(sentinel.poll())
                self.assertEqual(json.loads((root/'pressure.json').read_text())['reason'],'memory_pressure')
            finally:
                for proc in [watcher,parent,sentinel]:
                    if proc is not None and proc.poll() is None:proc.kill();proc.wait(timeout=3)
                if child_pid:
                    try:os.kill(child_pid,signal.SIGKILL)
                    except ProcessLookupError:pass

    def test_install_is_reversible_and_never_starts_runner(self):
        spec=importlib.util.spec_from_file_location('installer',ROOT/'ops/install-tts-resource-hook.py')
        installer=importlib.util.module_from_spec(spec);spec.loader.exec_module(installer)
        with tempfile.TemporaryDirectory() as raw:
            base=Path(raw);runner=base/'runner';runner.mkdir();(runner/'.runner').write_text('{}')
            old=base/'old.sh';old.write_text('# prior hook\n')
            original=f'KEEP=this-value\nACTIONS_RUNNER_HOOK_JOB_STARTED={old}\nOTHER=untouched\n'.encode()
            (runner/'.env').write_bytes(original)
            result=installer.install(runner,base/'safety');receipt=json.loads(Path(result['receipt']).read_text())
            self.assertEqual(Path(receipt['env_backup']).read_bytes(),original)
            self.assertEqual(Path(receipt['previous_hook_backup']).read_bytes(),old.read_bytes())
            self.assertFalse(receipt['runner_started'])
            self.assertEqual((runner/'.env').read_text(),f'KEEP=this-value\nOTHER=untouched\nACTIONS_RUNNER_HOOK_JOB_STARTED={result["hook"]}\n')
            self.assertEqual(Path(result['hook']).parent.joinpath('tts_resources.py').read_bytes(),(ROOT/'pipeline/tts_resources.py').read_bytes())
            with patch.dict(os.environ,{'GITHUB_REPOSITORY':'unrelated/repo'}):
                self.assertEqual(subprocess.run(['/bin/bash',result['hook']],capture_output=True).returncode,78)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'media tools required')
    def test_pressure_retains_old_ready_and_valid_cache_then_resumes(self):
        import tts_generate as generation
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);cache=root/'cache';manifest_path=root/'manifest.json'
            text=('第一段明确说明问题的背景、原因和约束，保持完整的意思。'*2+'\n\n'+
                  '第二段完整给出操作步骤、必要条件和结论，不能跳过任何内容。'*2)
            job=generation.NarrationJob('0123456789ab',text,'a'*64,'audio/2026/12/0123456789ab-aaaaaaaaaaaa.mp3','2026-12-07')
            old={'status':'ready','audio_path':'audio/2026/12/0123456789ab-bbbbbbbbbbbb.mp3','content_hash':'old'}
            old_path=root/old['audio_path'];old_path.parent.mkdir(parents=True);old_path.write_bytes(b'old playable marker')
            manifest=generation.empty_manifest('v1');manifest['items'][job.event_id]=old.copy()
            generation.write_manifest(manifest_path,manifest);prior=manifest_path.read_bytes()
            checks=0
            def check(startup=False):
                nonlocal checks
                if startup:return
                checks+=1
                if checks==2:raise resources.ResourceDeferred('memory_pressure')
            args=SimpleNamespace(cache_dir=cache,model_source='fake',reference_audio=root/'unused.wav',reference_text_file=root/'unused.txt',device='mps',resource_guard=SimpleNamespace(check=check))
            identity={'backend':'mlx','worker_code_sha256':generation.tts_mlx_worker.source_hash(),'mps_high_watermark':'.65','mps_low_watermark':'.50'}
            generated=[]
            def synthesize(payload,output,timeout):
                generated.append(payload['text'])
                with wave.open(str(output),'wb') as stream:
                    stream.setparams((1,2,24000,7200,'NONE','not compressed'))
                    stream.writeframes(b''.join(struct.pack('<h',int(3000*math.sin(2*math.pi*440*i/24000))) for i in range(7200)))
                return 0,{'characters':len(payload['text']),'generated_tokens':2}
            backend=generation.CachedChunkBackend(args,identity,time.monotonic()+300)
            backend.session=SimpleNamespace(synthesize=synthesize,close=lambda:None)
            with self.assertRaises(resources.ResourceDeferred):
                generation.process_jobs([job],manifest,root,backend,'v1',manifest_path=manifest_path)
            self.assertEqual(manifest_path.read_bytes(),prior)
            self.assertEqual(old_path.read_bytes(),b'old playable marker')
            self.assertEqual(backend.generated,1)
            self.assertTrue((cache/'pending'/f'{job.event_id}.json').exists())
            chunks=list(cache.glob('segments/*/*.wav'));first_hash=generation.file_hash(chunks[0])
            args.resource_guard=SimpleNamespace(check=lambda startup=False:None)
            resumed=generation.CachedChunkBackend(args,identity,time.monotonic()+300)
            resumed.session=SimpleNamespace(synthesize=synthesize,close=lambda:None)
            self.assertEqual(generation.process_jobs([job],manifest,root,resumed,'v1',manifest_path=manifest_path),(1,0))
            self.assertEqual(resumed.hits,1)
            self.assertEqual(generation.file_hash(chunks[0]),first_hash)
            self.assertEqual(generated,generation.narration_chunks(text))
            self.assertFalse((cache/'pending'/f'{job.event_id}.json').exists())
            self.assertEqual(json.loads(manifest_path.read_text())['items'][job.event_id]['status'],'ready')


if __name__=='__main__':unittest.main()
