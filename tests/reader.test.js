'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const audio = require('../pipeline/assets/audio-home.js');
const forMe = require('../pipeline/assets/for-me.js');

test('the daily queue rotates distinct complete tracks, with finished files and previews demoted', () => {
  const items = Array.from({length:8}, (_,i)=>({
    id:String(i),audio:i+'.mp3',source:'source '+i,duration:450,
    category:i%2 ? 'business':'technology',date:'2026-12-21',preview:i===1
  }));
  const heard = new Set(['0.mp3']);
  const today = audio.dailyList(items,heard,20800);
  const tomorrow = audio.dailyList(items,heard,20801);
  for (const list of [today,tomorrow]) {
    assert.equal(list.reduce((n,t)=>n+t.duration,0),900);
    assert(list.every(t=>!t.preview && !heard.has(t.audio)));
    assert(list.some(t=>t.category==='business'));
  }
  assert.notDeepEqual(new Set(today),new Set(tomorrow));
  assert.deepEqual(audio.dailyList([],heard,20800),[]);
  assert.deepEqual(audio.dailyList([items[1]],heard,20800),[]);
  assert.deepEqual(audio.dailyList([items[0]],heard,20800),[items[0]]);
});

test('cold recommendations can explain different choices and preserve the original pool', () => {
  const now = Date.parse('2026-12-26T01:00:00Z');
  const articles = Array.from({length:12},(_,i)=>({
    event_id:String(i),zh_summary:'独立摘要 '+i,published:'2026-12-25',
    topics:i===7?['供应链']:['语义层'],items:[{source:'from'+(i%3)}]
  }));
  const state={frontPage:['0','1','2','3','4']};
  const ranked=forMe.readingOrder(articles,state,now,false,null);
  assert.equal(ranked[0].event_id,'7');
  assert.equal(ranked.slice(0,5).filter(e=>state.frontPage.includes(e.event_id)).length,2);
  assert.equal(new Set(ranked).size,articles.length);
  articles[5].published='2026-12-26';
  assert.equal(forMe.readingOrder(articles,state,now,true,'2026-12-25T20:00Z')[0].event_id,'5');
  const suggestions=forMe.buildSuggestions(articles,[]);
  assert(suggestions.some(f=>f.value==='供应链'));
});

test('only a completed file is demoted and resume progress stays separate', () => {
  const tts = require('../pipeline/assets/tts-player.js');
  const storage = new Map(), listeners = {};
  const win = {
    localStorage:{getItem:key=>storage.get(key), setItem:(key,value)=>storage.set(key,value)},
    addEventListener() {}
  };
  const media = {
    addEventListener:(k,fn)=>{listeners[k]=fn;}, hasAttribute:()=>false,
    currentTime:0, play:()=>Promise.resolve(), pause() {}
  };
  const field = {addEventListener() {}, setAttribute() {}, style:{setProperty(){}}};
  const controller = tts.controller(win,media,field,field,()=>{});
  const entry = {id:'abcdef012345',audio:'audio/v1.mp3',duration:500};
  controller.select(entry); controller.play(); controller.pause();
  assert.deepEqual(tts.finished(win),[]);
  controller.play(); listeners.ended();
  assert.deepEqual(tts.finished(win),[entry.audio]);
  assert.equal(JSON.parse(storage.get('dh_audio_resume_v1')).position,0);
  controller.play(); listeners.ended();
  assert.deepEqual(tts.finished(win),[entry.audio]);
  const other = {...entry,audio:'audio/v2.mp3'};
  assert.deepEqual(audio.dailyList([entry,other],new Set(tts.finished(win)),20800),[other]);
});
