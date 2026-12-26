'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const api = require('../pipeline/assets/audio-home.js');
const items = [
  {id:'a',audio:'audio/a.mp3',title:'Lakebase 读副本',summary:'共享存储',source:'Databricks',mode:'excerpt',duration:1026},
  {id:'b',audio:'audio/b.mp3',title:'Agent 实践',summary:'延迟与目录',source:'InfoQ',mode:'full',duration:225},
  {id:'c',audio:'audio/c.mp3',title:'AI 数据摘要',summary:'本周变化',source:'DataHot',mode:'summary',duration:45},
];
test('audio search intersects words with truthful narration modes', () => {
  assert.deepEqual(api.filtered(items,'databricks 存储','source').map(x=>x.id),['a']);
  assert.deepEqual(api.filtered(items,'','source').map(x=>x.id),['a','b']);
  assert.deepEqual(api.filtered(items,'','summary').map(x=>x.id),['c']);
  assert.deepEqual(api.filtered(items,'不存在','all'),[]);
});
test('resume binds position to exact published media and bounds untrusted state', () => {
  assert.equal(api.restored('{',items),null);
  assert.equal(api.restored(JSON.stringify({id:'a',audio:'audio/old.mp3'}),items),null);
  assert.deepEqual(api.restored(JSON.stringify({id:'a',audio:'audio/a.mp3',position:99999,rate:1.5}),items),{item:items[0],position:0,rate:1.5});
  assert.equal(api.restored(JSON.stringify({id:'b',audio:'audio/b.mp3',position:-20,rate:9}),items).rate,1);
});
test('time and row remain readable and injection safe', () => {
  assert.equal(api.time(1363.7),'22:43');
  assert.equal(api.time(0),'0:00');
  assert(!api.row({...items[0],title:'<script>x</script>',href:'e/a.html',modeLabel:'原文选读',dateLabel:'原文 2026-12-01'}).includes('<script>'));
});

test('round total duration consistently without rounding elapsed media position', () => {
  assert.equal(api.durationLabel(368.94), '6:09');
  assert.equal(api.durationLabel(776, 776.92), '12:56');
  assert.equal(api.durationLabel(266, 266.84), '4:26');
  assert.equal(api.durationLabel(0, 368.94), '6:09');
  assert.equal(api.durationLabel(368.49), '6:08');
  assert.equal(api.durationLabel(359.51), '6:00');
  assert.equal(api.time(368.94), '6:08');
  const row = api.row({...items[0], category:'technology',duration:368.94}, 0, true);
  assert.match(row, /class="audio-duration">6:09<\/span>/);
  assert.match(row, /<span>技术实现<\/span><span>6:09<\/span>/);
});

test('category intersects search and narration mode without changing order', () => {
  const catalog = items.map((item,i) => ({...item, category:i ? 'business' : 'technology'}));
  assert.deepEqual(api.filtered(catalog, '', 'all', 'business').map(x=>x.id), ['b','c']);
  assert.deepEqual(api.filtered(catalog, 'infoq', 'source', 'business').map(x=>x.id), ['b']);
  assert.deepEqual(api.filtered(catalog, '', 'summary', 'technology'), []);
  assert.deepEqual(api.filtered(catalog, '', 'all', 'all'), catalog);
});

test("client-rendered audio rows separate narration type from untranslated article status", () => {
  const entry = {id:"012345abcdef", title:"测试文章", summary:"中文速览", duration:30,
    modeLabel:"摘要朗读", source:"原始信源", dateLabel:"原文 2026-12-12", href:"e/012345abcdef.html"};
  assert.match(api.row({...entry, untranslated:true}), /<span>摘要朗读<\/span><span>正文未翻译<\/span>/);
  assert.doesNotMatch(api.row({...entry, untranslated:false}), /正文未翻译/);
});

test('filtered audio links keep detail navigation and identify the publication date', () => {
  const entry = {...items[0], category:'technology', original:'https://example.org/story?a=1&b=2',
    date:'2026-12-12', displayDate:'12/12 发布', dateInfo:'发布于 2026-12-12', href:'e/a.html'};
  for (const feature of [false, true]) {
    const markup = api.row(entry, 0, feature);
    assert.equal(markup.split('href="e/a.html"').length - 1, 1);
    assert.match(markup, /<h2><a href="e\/a.html"/);
    assert.match(markup, /class="audio-original"[^>]*><span class="audio-source">Databricks<\/span>/);
    assert.match(markup, /href="https:\/\/example.org\/story\?a=1&amp;b=2" target="_blank" rel="noopener noreferrer"/);
    assert.match(markup, /datetime="2026-12-12"[^>]*>12\/12 发布<\/time>/);
    assert.match(markup, /class="audio-row-meta".*12\/12 发布<\/time><a class="audio-original"/);
    assert.equal(markup.includes('<strong>今日精选</strong><span>技术实现</span><span>17:06</span>'), feature);
    assert.equal(markup.includes('href="#radio-dial"'), feature);
    assert.match(markup, /href="#art-technology"/);
  }
  for (const original of ['javascript:alert(1)', '//example.org', 'https://a:b@example.org', '']) {
    assert.doesNotMatch(api.row({...entry, original}), /class="audio-original"/);
  }
});

test('one shared store keeps exact-media checkpoints, drops completed files and survives denied writes', () => {
  const {resumeStore} = require('../pipeline/assets/tts-player.js');
  const [a,b,c] = items;
  for (const blocked of ['none','read','write']) {
    const data = new Map([['dh_audio_resume_v1',JSON.stringify({id:a.id,audio:a.audio,position:20,rate:1.2})]]);
    const win = {localStorage:{
      getItem(key) { if (blocked === 'read') throw Error('denied'); return data.get(key); },
      setItem(key,value) { if (blocked === 'write') throw Error('quota'); data.set(key,value); }
    }};
    const store = resumeStore(win);
    if (blocked === 'read') store.save(a,20,1.2);
    assert.equal(store.rate(),1.2);
    store.save(b,30,2);
    assert.equal(store.position(a),20);
    assert.equal(store.position({...a,audio:'audio/new.mp3'}),0);
    store.save(a,35,2);
    store.save(c,44.95,2);
    const again = blocked === 'none' ? resumeStore(win) : store;
    assert.deepEqual(items.map(again.position),[35,30,0]);
    assert.equal(again.rate(),2);
    again.save(b,0,2);
    assert.equal(again.position(b),0);
  }
});

test('row illustrations are local, stable when filtered and include agent technology', () => {
  const cases = [['business', '业务', 'business'], ['industry','行业','industry'],
    ['technology','数据平台','technology'], ['technology','Agent 框架','agents'], ['technology','智能体','agents'],
    ['technology','数据平台','ribbons','b43210afe765'], ['technology','智能体','agents','b43210afe765']];
  for (const [category, title, art, id = items[0].id] of cases) {
    const item = {...items[0], id, category, title};
    for (const i of [0, 1, 23]) {
      const row = api.row(item, i, true);
      assert(row.includes('<use href="#art-' + art + '"'));
      assert.equal(row.includes('audio-lead'), !i);
      assert.equal((row.match(/data-audio-play=/g) || []).length, 1);
    }
  }
});
