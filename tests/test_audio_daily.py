"""No production writes, external requests, voice runtime, or secrets."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import tts_freshness as watch
import tts_generate as g
import tts_mirror as mirror
import tts_publication as pub
from test_tts import event_fixture

ARTICLE_ID = "0123456789ab"
NAME = ARTICLE_ID + "-aaaaaaaaaaaaaaaa.mp3"
PATH = "audio/2026/12/" + NAME
NOW = datetime(2026, 12, 29, 2, 41, tzinfo=timezone.utc)
ITEM = dict(status="ready", audio_path=PATH, generated_at=NOW.isoformat())


class MirrorTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.site = Path(d.name)/'site'
        self.target = self.site / PATH
        self.target.parent.mkdir(parents=True)
        self.data = b'ID3' + b'a' * 6000
        self.target.write_bytes(self.data)
        self.files = {"audio/" + NAME: dict(bytes=len(self.data),sha256=hashlib.sha256(self.data).hexdigest(),
                                            etag=hashlib.md5(self.data, usedforsecurity=False).hexdigest())}

    def test_mirror_requires_live_hash_and_size_and_etag(self):
        self.assertEqual(mirror.verified_paths(self.site, self.files), {PATH})
        for key,value in [('bytes',1),('sha256','f'*64),('etag','wrong')]:
            with patch.dict(self.files["audio/" + NAME], {key:value}):
                self.assertEqual(mirror.verified_paths(self.site, self.files), set())
        self.target.write_bytes(self.data[::-1])
        self.assertEqual(mirror.verified_paths(self.site, self.files), set())

    @patch.object(mirror.time,'sleep')
    def test_retry_and_outage_keep_all_unverified_files(self, sleep):
        info = (200, {}, json.dumps({'files':self.files}))
        media = (206, {'Content-Range':f'bytes 0-1023/{len(self.data)}'}, self.data[:1024])
        with patch.object(mirror,'_read',side_effect=[TimeoutError(),info,media]):
            self.assertEqual(mirror.mirrored_paths(self.site), {PATH})
        with patch.object(mirror,'_read',side_effect=[info,(404,{},b'')]*3):
            self.assertEqual(mirror.mirrored_paths(self.site), set())
        with patch.object(mirror,'_read',side_effect=TimeoutError()):
            dest=self.site.parent/'out'
            pub.stage_site(self.site,dest,mirror=True)
            self.assertEqual((dest/PATH).read_bytes(),self.data)

    def test_stage_and_preflight_agree_no_source_or_manifest_loss(self):
        (self.site/'data').mkdir()
        (self.site/'data/latest.json').write_text('{}')
        (self.site/pub.MANIFEST).write_text(json.dumps({'items':{ARTICLE_ID:ITEM}}))
        other=self.target.with_name('old.mp3')
        other.write_bytes(b'other')
        dest=self.site.parent/'output'
        listing=f'100644 blob aabbcc 2\tdata/latest.json\n100644 blob defaaa {len(self.data)}\t{PATH}\n'
        with patch.object(pub, 'mirrored_paths', return_value={PATH}), patch.object(
                g,'mirrored_paths',return_value={PATH}), patch.object(
                g.subprocess,'run',return_value=SimpleNamespace(stdout=listing)):
            pub.stage_site(self.site,dest,mirror=True)
            cap=g.published_capacity(self.site,'fixture',mirror=True)
        self.assertEqual(cap['audio_bytes'],5)
        self.assertEqual(self.target.read_bytes(),self.data)
        self.assertFalse((dest/PATH).exists())
        self.assertEqual((dest/pub.MANIFEST).read_bytes(),(self.site/pub.MANIFEST).read_bytes())
        self.assertGreaterEqual(cap['site_bytes'],sum(f.stat().st_size for f in dest.rglob('*') if f.is_file()))
        pins=json.loads((dest/'data/tts-mirrors.json').read_bytes())
        self.assertEqual(pins,{PATH:[len(self.data),self.files["audio/"+NAME]["etag"]]})


class DailyTest(unittest.TestCase):
    def test_beijing_midnight_rerecord_and_late_cron(self):
        row=dict(ITEM, generated_at="2026-12-28T16:00:00Z")
        self.assertEqual(watch.first_today({ARTICLE_ID:row},NOW),{ARTICLE_ID:row})
        self.assertFalse(watch.first_today({ARTICLE_ID:dict(row,first_generated_at='2026-12-28T15:59:59Z')},NOW))
        self.assertFalse(watch.first_today({ARTICLE_ID:row},NOW-timedelta(days=1)))
        self.assertEqual(watch.audit({},NOW)[0],'generate')
        self.assertEqual(watch.audit({},NOW+timedelta(hours=11))[0],'generate')
        self.assertEqual(watch.audit({},NOW+timedelta(hours=13))[0],'missing')

    def test_delayed_monitor_does_not_require_a_specific_hour(self):
        for hour in range(24):
            when = NOW.astimezone(watch.TZ).replace(hour=hour,minute=28)
            expected = 'waiting' if hour < 6 else 'missing' if hour >= 23 else 'generate'
            self.assertEqual(watch.audit({},when)[0],expected)
            if expected == 'generate':
                item = dict(ITEM,generated_at=(when-timedelta(minutes=80)).isoformat())
                self.assertEqual(watch.audit({ARTICLE_ID:item},when,
                    lambda _: b'<script id="audioCatalog">[]</script>')[0], 'publish')

    def test_publish_retry_downstream_lag_and_playback(self):
        rows=[]
        hub=[]
        def request(url,audio=False):
            if audio:return b'ID3'
            if 'audio.html' in url:return ('<script id="audioCatalog">'+json.dumps(rows)+'</script>').encode()
            if 'catalog.json' in url:return json.dumps(hub).encode()
            return json.dumps({'id':ARTICLE_ID,'blocks':[{'text':'正文'}]}).encode()
        state=lambda:watch.audit({ARTICLE_ID:ITEM},NOW,request)[0]
        self.assertEqual(state(),'publish')
        rows.append(dict(id=ARTICLE_ID,audio=PATH))
        self.assertEqual(state(),'sync')
        hub.append(dict(id=ARTICLE_ID, audio='/audio/'+NAME,article='/articles/'+ARTICLE_ID+'.json'))
        self.assertEqual(state(),'verified')
        self.assertEqual(state(),'verified')
        hub[0]['archived']=True
        self.assertEqual(state(),'sync')

    def test_older_eligible_articles_replace_failed_first_without_repeating_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'site'
            (root/PATH).parent.mkdir(parents=True)
            (root/PATH).write_bytes(b'old')
            events=[]
            for ident in (ARTICLE_ID,'a'*12,'b'*12,'c'*12):
                event=event_fixture()
                event['event_id']=ident
                event['content_blocks'][1]['children'][0]['text'] *= 50
                events.append(event)
            events[-1]['translation_status']='failed'
            opts=dict(maximum=3000,max_events=1,profile='source-v2',cooling_ids=())
            manifest={'items':{ARTICLE_ID:dict(ITEM,generated_at='2026-08-15T12:00:00Z')}}
            jobs=g.daily_selection(events,manifest,root,'B',opts,rescue=True)
            self.assertEqual([job.event_id for job in jobs],['a'*12,'b'*12])
            backend=SimpleNamespace(synthesize=unittest.mock.Mock(side_effect=[ValueError(),None]))
            def encode(_,dest,**kw):dest.write_bytes(b'ID3test')
            info=dict(duration_seconds=10,bytes=7,sha256='0'*64)
            with patch.object(g,'encode_mp3',encode),patch.object(g,'audio_info',return_value=info):
                result=g.process_jobs(jobs,manifest,root,backend,'B',completion_limit=1)
            self.assertEqual(result,(1,1))
            self.assertEqual((root/PATH).read_bytes(),b'old')
            self.assertEqual(g.daily_selection(events,manifest,root,'B',opts,rescue=True),[])
            self.assertNotIn('a'*12,manifest['items'])
