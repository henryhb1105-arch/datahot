import json
import sys
import tempfile
import time
import subprocess
import wave
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))

import build_site  # noqa: E402
import tts_generate  # noqa: E402
from tts_generate import (  # noqa: E402
    DEFAULT_MAX_EVENTS_PER_RUN,
    QwenVoiceCloneBackend,
    TTSAlreadyRunningError,
    _release_accelerator_memory,
    empty_manifest,
    load_manifest,
    prune_expired,
    select_jobs,
    tts_process_lock,
    write_manifest,
)
from tts_text import build_tts_script, narration_hash, build_narration_plan, narration_chunks, safe_narration_cuts  # noqa: E402


def event_fixture():
    return {
        "event_id": "0123456789ab",
        "zh_title": "数据智能体正在进入生产环境",
        "zh_summary": "企业开始让数据智能体理解业务语义、分析指标变化，并给出可以验证的决策建议。",
        "reason": "推荐理由：这代表数据平台从查询工具走向可执行的业务系统。",
        "full_zh": "## 关键进展\n\n团队开始建立评测和审计机制。\n\n```sql\nSELECT secret FROM users\n```\n\n详情 https://example.com/private",
        "content_parse": {"status":"ready","quality_status":"pass","strategy":"semantic_container"},
        "content_blocks": [
            {"type": "heading", "children": [{"type": "text", "text": "关键进展"}]},
            {"type": "paragraph", "children": [{"type": "text", "text": "团队开始建立评测和审计机制。"}]},
            {"type": "code", "text": "SELECT secret FROM users"},
            {"type": "table", "rows": [{"cells": [{"children": [{"type": "text", "text": "不朗读表格"}]}]}]},
        ],
        "category": "agent",
        "importance": 82,
        "topics": ["Data Agent"],
        "vendors": [],
        "heat": 80,
        "published": "2026-08-12T09:00:00+08:00",
        "first_seen": "2026-08-12T09:05:00+08:00",
        "items": [{
            "id": "source-1",
            "source": "测试信源",
            "link": "https://example.com/article",
            "published": "2026-08-12T09:00:00+08:00",
            "title": "Source title",
        }],
    }


class TTSTextTests(unittest.TestCase):
    def test_spoken_terms_keep_exact_source_and_auditable_offsets(self):
        event = event_fixture()
        original = 'Postgres 的 WAL 记录写入操作。副本 24/7 运行，你 24/7 为计算和存储付费。'
        event['content_blocks'] = [{'type':'paragraph','children':[{'type':'text','text':original}]}]
        plan = build_narration_plan(event)
        self.assertIn('Postgres 的 预写日志 记录写入操作。副本 全天候 运行，你 全天候 为计算和存储付费。', plan.text)
        self.assertEqual(plan.selected[0]['text'], original)
        self.assertEqual(len(plan.spoken_normalizations), 3)
        rebuilt = original
        for change in reversed(plan.spoken_normalizations):
            self.assertEqual(original[change['source_start']:change['source_end']], change['original'])
            self.assertEqual(change['id'], plan.selected[0]['id'])
            self.assertEqual(change['block'], plan.selected[0]['block'])
            rebuilt = rebuilt[:change['source_start']] + change['spoken'] + rebuilt[change['source_end']:]
        self.assertTrue(plan.text.endswith(rebuilt))
        self.assertEqual(plan.source_hash, build_narration_plan(event).source_hash)

    def test_spoken_terms_do_not_rewrite_identifiers_paths_or_arithmetic(self):
        event = event_fixture()
        event['translation_status'] = 'complete'
        original = 'Postgres 测试 WALLET、WALTER、WAL2、WAL_LOG、/WAL/file 与 data/24/7。在线服务计算 24/7 = 3.428；另外 12/7 是分数。'
        event['content_blocks'] = [{'type':'paragraph','children':[{'type':'text','text':original}]}]
        plan = build_narration_plan(event)
        self.assertTrue(plan.text.endswith(original))
        self.assertEqual(plan.spoken_normalizations, [])
        for original in ['在线服务的指标按 24/7×60 计算。',
                         '计费公式采用 24/7*60。',
                         '在线服务里，24/7 的结果约为3.43。',
                         '在线服务按 24/7 − 1 计费。',
                         '运行成本按 24/7 减 1 计算。']:
            original = '以下是需要保留原样的算术说明。' + original
            event['content_blocks'][0]['children'][0]['text'] = original
            plan = build_narration_plan(event)
            self.assertTrue(plan.text.endswith(original))
            self.assertEqual(plan.spoken_normalizations, [])
        original = '市场报告提到 WAL，但这里没有确认它是数据库日志，不能自行展开。'
        event['content_blocks'][0]['children'][0]['text'] = original
        plan = build_narration_plan(event)
        self.assertTrue(plan.text.endswith(original))
        self.assertEqual(plan.spoken_normalizations, [])

    def test_source_plan_keeps_dates_and_normal_summary_headings(self):
        event = event_fixture()
        event['content_blocks'] = [
            {'type':'heading','level':2,'children':[{'type':'text','text':'核心观点'}]},
            {'type':'paragraph','children':[{'type':'text','text':'服务在 2026-12-01 发布，支持两个隔离的计算节点，前提是使用同一个存储层。'}]},
            {'type':'heading','level':2,'children':[{'type':'text','text':'摘要'}]},
            {'type':'paragraph','children':[{'type':'text','text':'这是论文正式内容，读请求仍然受一致性限制，不能随意转移刚完成写入的查询。'}]},
        ]
        plan = build_narration_plan(event)
        self.assertIn('2026-12-01', plan.text)
        self.assertIn('论文正式内容', plan.text)
        self.assertNotIn('推荐理由', plan.text)
        self.assertEqual(plan.mode, 'full')

    def test_ai_summary_without_clear_boundary_does_not_swallow_body(self):
        event = event_fixture()
        event['content_blocks'] = [
            {'type':'paragraph','children':[{'type':'text','text':'AI摘要'}]},
            {'type':'paragraph','children':[{'type':'text','text':'这里没有可靠的摘要结束标记，因此必须保守保留正文，不能把接下来的内容全部删除。'}]},
        ]
        self.assertIn('必须保守保留正文', build_narration_plan(event).text)

    def test_failed_english_uses_chinese_summary_and_complete_end(self):
        event = event_fixture(); event['translation_status'] = 'failed'
        event['content_blocks'] = [{'type':'paragraph','children':[{'type':'text','text':'Since the launch of ChatGPT, employers, students, and institutions navigated a changed market.'}]}]
        plan = build_narration_plan(event)
        self.assertEqual(plan.mode, 'summary')
        self.assertNotIn('Since', plan.text)
        self.assertTrue(plan.text.endswith('。'))

    def test_section_balancing_preserves_late_conclusion_and_source_order(self):
        event = event_fixture(); rows=[]
        for section in range(8):
            rows.append({'type':'heading','level':2,'children':[{'type':'text','text':f'第{section}节'}]})
            for paragraph in range(12):
                text=f'第{section}节第{paragraph}段。'+('实验说明这些结论需要在具体条件下验证，读写隔离不能解决所有一致性要求。'*2)
                rows.append({'type':'paragraph','children':[{'type':'text','text':text}]})
        event['content_blocks']=rows
        plan=build_narration_plan(event,1200)
        self.assertEqual(plan.mode,'excerpt')
        self.assertIn('第7节第11段',plan.text)
        ids=[r['block'] for r in plan.selected]
        self.assertEqual(ids,sorted(ids))
        self.assertTrue(all(section['selected_blocks'] for section in plan.sections))
        self.assertEqual(plan.source_hash,build_narration_plan(event,2000).source_hash)

    def test_chunks_preserve_all_words_numbers_and_punctuation(self):
        text=('计算层运行 Postgres，使用 Safekeeper 接收 WAL；1 TB 主库加 3 个副本仍共享持久存储。'*7)+'\n'+('abcdefghij '*30)+'完成。'
        chunks=narration_chunks(text,60)
        self.assertTrue(all(len(chunk)<=60 for chunk in chunks))
        self.assertEqual(''.join(text.split()),''.join(''.join(chunks).split()))
        self.assertTrue(all('abcdefghij' not in chunk or not chunk.endswith('abc') for chunk in chunks))
        with self.assertRaises(ValueError):narration_chunks('a'*140,60)
        text='记录 1,000 个请求，在 12:30 结束，存储使用 1 TB。'
        for cut in safe_narration_cuts(text):
            self.assertFalse(text[cut-1:cut+1] in {',0',':3',' T'})

    def test_interview_keeps_whole_answers_conditions_and_pronoun_context(self):
        event=event_fixture();rows=[]
        for chapter in range(3):
            rows.append({'type':'heading','level':2,'children':[{'type':'text','text':f'章节{chapter}'}]})
            for unit in range(6):
                question=['这个框架如何验证？','有哪些技术选择？','预算体制容易接受吗？','如何采集信息？','如何整理信息？','这个框架会不会限制自己？'][unit]
                rows.append({'type':'paragraph','children':[{'type':'text','text':f'记者：{question}'}]})
                rows.append({'type':'paragraph','children':[{'type':'text','text':f'受访者：章节{chapter}答复{unit}的开头。'}]})
                rows.append({'type':'paragraph','children':[{'type':'text','text':f'章节{chapter}答复{unit}的证据。'+('需要把条件和前提解释清楚，才能进行实际验证。'*12)}]})
                rows.append({'type':'paragraph','children':[{'type':'text','text':f'章节{chapter}答复{unit}的框架定义。'}]})
        event['content_blocks']=rows
        plan=build_narration_plan(event,1200)
        selected={row['block'] for row in plan.selected}
        for index,row in enumerate(rows):
            text=row['children'][0]['text']
            if text.startswith('记者：') and index in selected:self.assertIn(index+1,selected)
            if '预算体制容易接受吗' in text:self.assertIn(index,selected)
        self.assertIn('答复4的框架定义',plan.text)

    def test_script_is_bounded_deterministic_and_excludes_non_narrative_blocks(self):
        event = event_fixture()
        first = build_tts_script(event, maximum=220)
        second = build_tts_script(event, maximum=220)
        self.assertEqual(first, second)
        self.assertLessEqual(len(first), 220)
        self.assertIn(event["zh_title"], first)
        self.assertIn("企业开始让数据智能体", first)
        self.assertIn("推荐理由：这代表", first)
        self.assertNotIn("推荐理由：推荐理由", first)
        self.assertNotIn("SELECT", first)
        self.assertNotIn("不朗读表格", first)
        self.assertNotIn("https://", first)

    def test_hash_changes_with_voice_or_text(self):
        self.assertEqual(narration_hash("正文", "v1"), narration_hash("正文", "v1"))
        self.assertNotEqual(narration_hash("正文", "v1"), narration_hash("正文", "v2"))
        self.assertNotEqual(narration_hash("正文", "v1"), narration_hash("正文变化", "v1"))

    def test_script_does_not_end_with_a_hard_cut_fragment(self):
        event = event_fixture()
        event["zh_summary"] = "这是一段很长且没有结束标点的说明" * 20
        script = build_tts_script(event, maximum=140)
        self.assertNotIn("没有结束标点的说。", script)
        self.assertTrue(script.endswith(("。", "！", "？", "；")))


class TTSManifestTests(unittest.TestCase):
    def test_failed_translation_does_not_replace_v2_body_with_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);event=event_fixture();event['translation_status']='failed'
            event['content_blocks']=[{'type':'paragraph','children':[{'type':'text','text':'Since the launch of this product, students and institutions have changed the way they work with data.'}]}]
            relative='audio/2026/08/0123456789ab-aaaaaaaaaaaa.mp3';audio=root/relative;audio.parent.mkdir(parents=True);audio.write_bytes(b'existing-playable-asset')
            manifest=empty_manifest('v1');ready={'status':'ready','text_version':'tts-source-v2','narration_mode':'full','content_hash':'existing-full','audio_path':relative}
            manifest['items'][event['event_id']]=dict(ready)
            for translation in ('failed',None):
                event['translation_status']=translation
                self.assertEqual(select_jobs([event],manifest,root,'v1',3000,profile='source-v2'),[])
                self.assertEqual(select_jobs([event],manifest,root,'v1',3000,profile='source-v2',event_ids=(event['event_id'],)),[])
            self.assertEqual(manifest['items'][event['event_id']],ready)
            self.assertEqual(audio.read_bytes(),b'existing-playable-asset')

    def test_unverified_rss_body_cannot_become_a_new_deep_narration(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);event=event_fixture()
            event['content_parse']['strategy']='rss_document_fallback'
            manifest=empty_manifest('v1');legacy={'status':'ready','content_hash':'legacy','audio_path':'legacy.mp3'}
            manifest['items'][event['event_id']]=dict(legacy)
            self.assertEqual(select_jobs([event],manifest,root,'v1',profile='source-v2',event_ids=(event['event_id'],)),[])
            self.assertEqual(manifest['items'][event['event_id']],legacy)

    def test_version_migration_retains_legacy_ready_but_refreshes_changed_v2(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);path=root/'manifest.json';event=event_fixture()
            event['content_blocks'][1]['children'][0]['text'] *= 8
            job=select_jobs([event],empty_manifest('v1'),root,'v1')[0]
            audio=root/job.audio_path;audio.parent.mkdir(parents=True);audio.write_bytes(b'old')
            manifest=empty_manifest('v1');manifest['items'][job.event_id]={'status':'ready','audio_path':job.audio_path,'content_hash':job.content_hash}
            write_manifest(path,manifest);loaded=load_manifest(path,'v1')
            self.assertEqual(loaded['items'][job.event_id]['narration_mode'],'legacy-summary')
            self.assertEqual(select_jobs([event],loaded,root,'v1',profile='source-v2'),[])
            new=select_jobs([event],loaded,root,'v1',profile='source-v2',event_ids=(job.event_id,),synthesis_signature='model-v2')[0]
            new_audio=root/new.audio_path;new_audio.parent.mkdir(parents=True,exist_ok=True);new_audio.write_bytes(b'new')
            loaded['items'][job.event_id].update(content_hash=new.content_hash,audio_path=new.audio_path,text_version=new.text_version)
            self.assertEqual(select_jobs([event],loaded,root,'v1',profile='source-v2',synthesis_signature='model-v2'),[])
            self.assertEqual(len(select_jobs([event],loaded,root,'v1',profile='source-v2',synthesis_signature='model-v3')),1)
            event['zh_title']+='新数据'
            self.assertEqual(len(select_jobs([event],loaded,root,'v1',profile='source-v2',synthesis_signature='model-v2')),1)

    def test_resume_queue_prioritizes_valid_old_job_and_rejects_changed_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);cache=root/'cache';cache.mkdir()
            old=event_fixture();new=event_fixture();new['event_id']='bbbbbbbbbbbb';new['published']='2026-12-02T00:00:00+00:00'
            for event in (old,new):event['content_blocks'][1]['children'][0]['text'] *= 8
            manifest=empty_manifest('v1');jobs=select_jobs([old],manifest,root,'v1',3000,1,profile='source-v2',synthesis_signature='sig')
            job=jobs[0];write_manifest(cache/'pending'/f'{job.event_id}.json',{'event_id':job.event_id,'source_hash':job.source_hash,'content_hash':job.content_hash,'synthesis_signature':'sig','started_at':'2026-12-01'})
            pending=tts_generate.resumable_job_ids(cache,[old,new],manifest,root,'v1',3000,'sig')
            self.assertEqual(pending,(old['event_id'],))
            self.assertEqual(select_jobs([old,new],manifest,root,'v1',3000,1,profile='source-v2',synthesis_signature='sig',pending_ids=pending)[0].event_id,old['event_id'])
            old['zh_title']+='变化'
            self.assertEqual(tts_generate.resumable_job_ids(cache,[old,new],manifest,root,'v1',3000,'sig'),())
            self.assertEqual(tts_generate.resumable_job_ids(cache,[new],manifest,root,'v1',3000,'sig'),())
    def test_manifest_round_trip_and_cache_hit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "data" / "tts-manifest.json"
            manifest = empty_manifest("datahot-anchor-v1")
            jobs = select_jobs([event_fixture()], manifest, root, "datahot-anchor-v1")
            self.assertEqual(len(jobs), 1)
            job = jobs[0]
            audio = root / job.audio_path
            audio.parent.mkdir(parents=True)
            audio.write_bytes(b"ID3-test")
            manifest["items"][job.event_id] = {
                "status": "ready",
                "content_hash": job.content_hash,
                "audio_path": job.audio_path,
                "duration_seconds": 58,
                "generated_at": "2026-08-12T00:00:00+00:00",
            }
            write_manifest(manifest_path, manifest)
            loaded = load_manifest(manifest_path, "datahot-anchor-v1")
            self.assertEqual(select_jobs([event_fixture()], loaded, root, "datahot-anchor-v1"), [])
            self.assertEqual(json.loads(manifest_path.read_text())["version"], 1)

    def test_voice_version_invalidates_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            write_manifest(path, empty_manifest("v1"))
            self.assertEqual(load_manifest(path, "v2")["items"], {})
            self.assertEqual(load_manifest(path, "v2")["voice_version"], "v2")

    def test_prune_only_removes_valid_expired_audio_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            relative = "audio/2026/07/0123456789ab-aaaaaaaaaaaa.mp3"
            audio = root / relative
            audio.parent.mkdir(parents=True)
            audio.write_bytes(b"old")
            manifest = empty_manifest("v1")
            manifest["items"] = {
                "0123456789ab": {
                    "audio_path": relative,
                    "generated_at": "2026-07-01T00:00:00+00:00",
                },
                "badbadbadbad": {
                    "audio_path": "../../outside.mp3",
                    "generated_at": "2026-07-01T00:00:00+00:00",
                },
            }
            removed = prune_expired(
                manifest, root, 30, now=datetime(2026, 8, 12, tzinfo=timezone.utc),
            )
            self.assertEqual(set(removed), {"0123456789ab", "badbadbadbad"})
            self.assertFalse(audio.exists())


class TTSMemoryGuardTests(unittest.TestCase):
    def test_identical_segment_reuses_cache_after_chunker_change_but_not_voice_change(self):
        with tempfile.TemporaryDirectory() as directory:
            args=SimpleNamespace(cache_dir=Path(directory),model_source='local',reference_audio=Path('voice.wav'),reference_text_file=Path('voice.txt'),device='mps')
            identity={'worker_code_sha256':tts_generate.worker_code_hash(),'voice':'same','chunker_code_sha256':'old','mps_high_watermark':'.65','mps_low_watermark':'.50'}
            first=tts_generate.CachedChunkBackend(args,identity,time.monotonic()+300)
            text='这段完整文字没有变化，已经完成的音频应当复用。'
            wav,meta,expected=first._cache_paths(text)
            with wave.open(str(wav),'wb') as output:output.setparams((1,2,24000,2400,'NONE','not compressed'));output.writeframes(b'\0'*4800)
            digest=tts_generate.file_hash(wav);write_manifest(meta,{**expected,'audio_sha256':digest,'worker_metrics':{'characters':len(text)}})
            second=tts_generate.CachedChunkBackend(args,{**identity,'chunker_code_sha256':'new'},time.monotonic()+300)
            with patch.object(tts_generate,'audio_info',return_value={'duration_seconds':.1}),patch.object(tts_generate.subprocess,'Popen',side_effect=AssertionError('must not repeat GPU')):
                reused=second._part(text)
            self.assertEqual(tts_generate.file_hash(reused),digest);self.assertEqual(second.hits,1);self.assertEqual(second.generated,0)
            changed=tts_generate.CachedChunkBackend(args,{**identity,'voice':'changed'},time.monotonic()+300)
            with patch.object(tts_generate.subprocess,'Popen',side_effect=RuntimeError('generation required')):
                with self.assertRaisesRegex(RuntimeError,'generation required'):changed._part(text)

    def test_oversized_article_does_not_poison_the_resume_queue(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);backend=tts_generate.CachedChunkBackend(SimpleNamespace(cache_dir=root/'cache'),{},time.monotonic()+300)
            event=event_fixture();manifest=empty_manifest('v1');job=select_jobs([event],manifest,root,'v1')[0]
            manifest['items'][job.event_id]={'status':'ready','content_hash':'legacy','audio_path':'old'}
            with patch.object(backend,'synthesize',side_effect=tts_generate.ItemCapacityExceeded()):
                self.assertEqual(tts_generate.process_jobs([job],manifest,root,backend,'v1'),(0,0))
            self.assertFalse((backend.cache_dir/'pending'/f'{job.event_id}.json').exists())
            self.assertTrue((backend.cache_dir/'deferred'/f'{job.event_id}.json').exists())
            self.assertEqual(select_jobs([event],manifest,root,'v1',deferred_ids=(job.event_id,)),[])
            self.assertEqual(manifest['items'][job.event_id]['content_hash'],'legacy')

    def test_oom_fallback_never_bisects_a_formatted_number(self):
        with tempfile.TemporaryDirectory() as directory:
            args=SimpleNamespace(cache_dir=Path(directory),model_source='local',reference_audio=Path('voice.wav'),reference_text_file=Path('voice.txt'),device='mps')
            backend=tts_generate.CachedChunkBackend(args,{'mps_high_watermark':'.65','mps_low_watermark':'.50'},time.monotonic()+300)
            process=SimpleNamespace(pid=54321,wait=lambda timeout:75,poll=lambda:75)
            text='说明'*10+'1,000'+'结果'*10+'。'
            with patch.object(tts_generate.subprocess,'Popen',return_value=process),patch.object(backend,'_part') as retry:
                with self.assertRaises(RuntimeError):tts_generate.CachedChunkBackend._part(backend,text)
                retry.assert_not_called()
            self.assertFalse(tts_generate._legacy_retry_boundaries_match(text))

    def test_wall_clock_limit_covers_work_outside_model_subprocess(self):
        with self.assertRaises(tts_generate.GenerationDeadline):
            with tts_generate.generation_time_limit(.02):time.sleep(.1)

    def test_frozen_worker_is_standalone_and_rejects_wrong_identity_before_model_load(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);backend=tts_generate.CachedChunkBackend(SimpleNamespace(cache_dir=root),{},time.monotonic()+300)
            source=backend.worker_path.read_text()
            self.assertNotIn('from tts_text import',source)
            self.assertNotIn('from lite_data import',source)
            request=root/'request.json';request.write_text(json.dumps({'expected_worker_sha256':'wrong'}))
            result=subprocess.run([sys.executable,str(backend.worker_path),'--chunk-worker',str(request),'--chunk-output',str(root/'out.wav')],capture_output=True,timeout=10)
            self.assertEqual(result.returncode,76)
            self.assertFalse((root/'out.wav').exists())

    def test_corrupt_final_cache_is_rebuilt_from_segments(self):
        for broken in ('not-json',json.dumps({'source_hash':'wrong','audio_sha256':'wrong'})):
            with self.subTest(broken=broken),tempfile.TemporaryDirectory() as directory:
                root=Path(directory);args=SimpleNamespace(cache_dir=root/'cache')
                backend=tts_generate.CachedChunkBackend(args,{},time.monotonic()+300)
                job=select_jobs([event_fixture()],empty_manifest('v1'),root,'v1')[0]
                final=backend.cache_dir/'final'/f'{job.content_hash}.mp3';final.parent.mkdir();final.write_bytes(b'broken')
                final.with_suffix('.json').write_text(broken)
                def encode(_input,output,**_kwargs):output.write_bytes(b'valid mp3 fixture')
                info={'duration_seconds':45,'bytes':17,'sha256':'validated-fixture'}
                manifest=empty_manifest('v1')
                with patch.object(backend,'synthesize',return_value=45) as synthesize,patch.object(tts_generate,'encode_mp3',side_effect=encode),patch.object(tts_generate,'audio_info',return_value=info):
                    self.assertEqual(tts_generate.process_jobs([job],manifest,root,backend,'v1'),(1,0))
                    synthesize.assert_called_once()
                self.assertEqual(manifest['items'][job.event_id]['status'],'ready')
                self.assertEqual((root/job.audio_path).read_bytes(),b'valid mp3 fixture')

    def test_published_capacity_uses_published_baseline_not_partial_checkout(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'audio').mkdir();(root/'audio'/'new.mp3').write_bytes(b'new')
            listing='100644 blob abc 400\tdata/latest.json\n100644 blob def 900\tmedia/full.png\n100644 blob ghi 200\taudio/orphan.mp3\n'
            with patch.object(tts_generate.subprocess,'run',return_value=SimpleNamespace(stdout=listing)):
                capacity=tts_generate.published_capacity(root,'origin/gh-pages')
            self.assertEqual(capacity['site_bytes'],1503)
            self.assertEqual(capacity['audio_bytes'],203)

    def test_capacity_defers_without_removing_existing_ready_or_calling_backend(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);event=event_fixture();manifest=empty_manifest('v1')
            job=select_jobs([event],manifest,root,'v1')[0]
            manifest['items'][job.event_id]={'status':'ready','content_hash':'legacy','audio_path':'old'}
            backend=SimpleNamespace(synthesize=lambda *_:self.fail('must not generate past capacity'))
            result=tts_generate.process_jobs([job],manifest,root,backend,'v1',capacity={'audio_bytes':tts_generate.MAX_AUDIO_BYTES,'site_bytes':1,'files':{}})
            self.assertEqual(result,(0,0));self.assertEqual(manifest['items'][job.event_id]['content_hash'],'legacy')

    def test_failed_replacement_preserves_playable_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);manifest=empty_manifest('v1');job=select_jobs([event_fixture()],manifest,root,'v1')[0]
            legacy={'status':'ready','content_hash':'old','audio_path':'old.mp3'};manifest['items'][job.event_id]=dict(legacy)
            def fail(*_):raise RuntimeError('synthesis stopped')
            result=tts_generate.process_jobs([job],manifest,root,SimpleNamespace(synthesize=fail),'v1')
            self.assertEqual(result,(0,1));self.assertEqual(manifest['items'][job.event_id],legacy)

    def test_interrupted_worker_is_killed_before_lock_release(self):
        with tempfile.TemporaryDirectory() as directory:
            args=SimpleNamespace(cache_dir=Path(directory),model_source='local',reference_audio=Path('voice.wav'),reference_text_file=Path('voice.txt'),device='mps')
            backend=tts_generate.CachedChunkBackend(args,{'mps_high_watermark':'.65','mps_low_watermark':'.50'},time.monotonic()+300)
            class Process:
                pid=54321
                calls=0
                def wait(self,timeout):
                    self.calls+=1
                    if self.calls==1:raise KeyboardInterrupt()
                    return -9
                def poll(self):return None
            with patch.object(tts_generate.subprocess,'Popen',return_value=Process()),patch.object(tts_generate.os,'killpg') as kill:
                with self.assertRaises(KeyboardInterrupt):backend._part('这是一段需要安全取消的完整测试句子。')
                kill.assert_called_once_with(54321,tts_generate.signal.SIGKILL)

    def test_default_batch_is_one_event(self):
        self.assertEqual(DEFAULT_MAX_EVENTS_PER_RUN, 1)
        events = []
        for index in range(3):
            event = event_fixture()
            event["event_id"] = f"{index:012x}"
            event["published"] = f"2026-08-{12 + index:02d}T09:00:00+08:00"
            events.append(event)
        with tempfile.TemporaryDirectory() as directory:
            jobs = select_jobs(
                events, empty_manifest("v1"), Path(directory), "v1",
            )
            disabled = select_jobs(
                events, empty_manifest("v1"), Path(directory), "v1", max_events=0,
            )
        self.assertEqual(len(jobs), 1)
        self.assertEqual(disabled, [])

    def test_process_lock_rejects_a_second_local_generator(self):
        with tempfile.TemporaryDirectory() as directory:
            lock_file = Path(directory) / "tts.lock"
            with tts_process_lock(lock_file):
                with self.assertRaises(TTSAlreadyRunningError):
                    with tts_process_lock(lock_file):
                        self.fail("second process lock must not be acquired")

    def test_mps_cache_is_released_after_each_synthesis_and_close(self):
        class FakeMPS:
            def __init__(self):
                self.synchronized = 0
                self.emptied = 0

            def synchronize(self):
                self.synchronized += 1

            def empty_cache(self):
                self.emptied += 1

        class FakeTorch:
            def __init__(self):
                self.mps = FakeMPS()

        fake_torch = FakeTorch()
        with patch.object(tts_generate.gc, "collect") as collect:
            _release_accelerator_memory(fake_torch, "mps")
        collect.assert_called_once_with()
        self.assertEqual(fake_torch.mps.synchronized, 1)
        self.assertEqual(fake_torch.mps.emptied, 1)

        class FakeModel:
            def generate_voice_clone(self, **_kwargs):
                return [[0.0, 0.25, -0.25]], 3

        class FakeSoundFile:
            @staticmethod
            def write(_path, _audio, _sample_rate):
                return None

        backend = QwenVoiceCloneBackend.__new__(QwenVoiceCloneBackend)
        backend._sf = FakeSoundFile()
        backend._torch = fake_torch
        backend.device = "mps"
        backend.model = FakeModel()
        backend.prompt = object()
        with patch.object(tts_generate, "_release_accelerator_memory") as release:
            duration = backend.synthesize("测试", Path("unused.wav"))
            backend.close()
        self.assertEqual(duration, 1.0)
        self.assertEqual(release.call_count, 2)
        self.assertIsNone(backend.model)
        self.assertIsNone(backend.prompt)

    def test_main_closes_backend_when_processing_raises(self):
        class FakeBackend:
            def __init__(self):
                self.closed = False

            def close(self):
                self.closed = True

        backend = FakeBackend()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / "latest.json"
            manifest = root / "tts-manifest.json"
            reference_audio = root / "reference.wav"
            reference_text = root / "reference.txt"
            data.write_text('{"events": []}', encoding="utf-8")
            reference_audio.write_bytes(b"RIFF")
            reference_text.write_text("参考音频文本", encoding="utf-8")
            args = SimpleNamespace(
                data=data,
                manifest=manifest,
                site_root=root,
                voice_version="v1",
                max_characters=350,
                max_events=1,
                retention_days=30,
                bitrate="64k",
                model_source="model",
                reference_audio=reference_audio,
                reference_text_file=reference_text,
                device="mps",
                lock_file=root / "tts.lock",
                dry_run=False,
                no_cleanup=False,
            )
            job = tts_generate.NarrationJob(
                event_id="0123456789ab",
                text="足够长的测试文本",
                content_hash="a" * 64,
                audio_path="audio/2026/08/0123456789ab-aaaaaaaaaaaa.mp3",
                published="2026-08-24T00:00:00+08:00",
            )
            with (
                patch.object(tts_generate, "parse_args", return_value=args),
                patch.object(tts_generate, "ResourceGuard"),
                patch.object(tts_generate, "select_jobs", return_value=[job]),
                patch.object(tts_generate, "QwenVoiceCloneBackend", return_value=backend),
                patch.object(tts_generate, "process_jobs", side_effect=RuntimeError("boom")),
            ):
                with self.assertRaisesRegex(RuntimeError, "boom"):
                    tts_generate.main()

        self.assertTrue(backend.closed)


class TTSDetailRenderingTests(unittest.TestCase):
    def test_content_identity_is_explicit_and_audio_remains_lazy(self):
        for mode,label in [('full','正文朗读'),('excerpt','原文选读'),('summary','摘要朗读'),('legacy-summary','摘要朗读')]:
            with self.subTest(mode=mode):
                _,player,_=build_site.render_tts_ui({'status':'ready','audio_path':'audio/2026/08/0123456789ab-aaaaaaaaaaaa.mp3','duration_seconds':900,'narration_mode':mode})
                self.assertIn(f'<b>{label}</b>',player)
                self.assertIn('preload="none"',player)
                self.assertIn('约 15 分钟',player)
                self.assertNotIn('精华朗读',player)

    def test_ready_audio_renders_accessible_player(self):
        item = {
            "status": "ready",
            "audio_path": "audio/2026/08/0123456789ab-aaaaaaaaaaaa.mp3",
            "duration_seconds": 58,
        }
        page = build_site.render_detail(event_fixture(), [event_fixture()], "", tts_item=item)
        self.assertIn("data-tts-open", page)
        self.assertIn("data-tts-player", page)
        self.assertIn("../audio/2026/08/0123456789ab-aaaaaaaaaaaa.mp3", page)
        self.assertRegex(page, r'src="\.\./tts-player\.js\?v=[a-f0-9]{12}"')
        self.assertIn("data-tts-open data-tts-toggle", page)
        self.assertIn("data-tts-open data-tts-toggle disabled", page)
        self.assertIn(".tts-open:disabled{visibility:hidden}", page)
        self.assertLess(page.index("listening.js?v="), page.index("tts-player.js?v="))
        for script in ("detail.js?v=", "favorites.js?v=", "content-feedback.js", "reading-profile.js?v="):
            self.assertLess(page.index("tts-player.js?v="), page.index(script))
        self.assertEqual(page.count("data-tts-toggle"), 1)
        self.assertIn('<option value="2">2×</option>', page)
        self.assertIn("aria-label=\"摘要朗读\"", page)
        self.assertIn('aria-label="朗读" title="朗读"', page)
        self.assertIn('class="sbtn-label" data-tts-open-label>朗读</span>', page)
        self.assertNotIn("听这篇", page)

    def test_missing_or_unsafe_audio_hides_player(self):
        page = build_site.render_detail(event_fixture(), [event_fixture()], "")
        self.assertNotIn("data-tts-open", page)
        unsafe = {"status": "ready", "audio_path": "../../secret.mp3", "duration_seconds": 10}
        page = build_site.render_detail(event_fixture(), [event_fixture()], "", tts_item=unsafe)
        self.assertNotIn("data-tts-open", page)

    def test_detail_actions_are_consistent_and_mobile_toolbar_stays_single_line(self):
        item = {
            "status": "ready",
            "audio_path": "audio/2026/08/0123456789ab-aaaaaaaaaaaa.mp3",
            "duration_seconds": 58,
        }
        page = build_site.render_detail(event_fixture(), [event_fixture()], "", tts_item=item)
        self.assertIn(".topbar .back{flex:0 0 auto;white-space:nowrap}", page)
        self.assertIn("flex:0 0 auto;white-space:nowrap", page)
        self.assertIn(".sharebtns .sbtn{min-width:76px}", page)
        self.assertIn(".topbar{align-items:center;flex-direction:row;gap:8px}", page)
        self.assertIn(".sharebtns{width:auto;gap:4px;overflow:visible;padding-bottom:0}", page)
        self.assertIn(".sharebtns .sbtn{width:56px;min-width:56px;height:44px;padding:0 6px;font-size:12px}", page)
        self.assertIn(".sharebtns .sbtn-label{display:inline}", page)
        self.assertNotIn(".sharebtns::-webkit-scrollbar", page)
        self.assertIn('aria-label="收藏" aria-pressed="false"', page)
        self.assertIn('class="sbtn-label">收藏</span>', page)
        self.assertIn('aria-label="海报"', page)
        self.assertIn('class="sbtn-label">海报</span>', page)
        self.assertIn('aria-label="分享"', page)
        self.assertIn('class="sbtn-label">分享</span>', page)
        self.assertEqual(page.count('class="sbtn-label"'), 4)
        self.assertNotIn('aria-label="原文"', page)
        self.assertIn('class="meta-source-link" href="https://example.com/article"', page)
        self.assertNotIn('<span>查看原文</span>', page)
        self.assertNotIn('class="meta-original"', page)
        self.assertIn("@media(max-width:359px)", page)
        self.assertIn(".topbar.detail-context .back-label{display:none}", page)


class TTSWorkflowTests(unittest.TestCase):
    def test_generated_audio_retries_push_and_calls_reusable_publish(self):
        tts_workflow = (ROOT / ".github" / "workflows" / "tts.yml").read_text()
        deploy_workflow = (ROOT / ".github" / "workflows" / "deploy.yml").read_text()
        self.assertIn("for attempt in 1 2 3", tts_workflow)
        self.assertIn('echo "changed=true" >> "$GITHUB_OUTPUT"', tts_workflow)
        self.assertIn("feat: update DataHot narration audio [skip ci]", tts_workflow)
        self.assertIn("uses: ./.github/workflows/deploy.yml", tts_workflow)
        self.assertIn("workflow_call:", deploy_workflow)
        self.assertIn("ref: main", deploy_workflow)
        self.assertIn("TTS_MAX_EVENTS_PER_RUN: ${{ vars.TTS_MAX_EVENTS_PER_RUN || '1' }}", tts_workflow)


if __name__ == "__main__":
    unittest.main()
