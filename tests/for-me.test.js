"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const forMe = require("../pipeline/assets/for-me.js");

test("newly collected references preserve their old publication date without claiming recent news", () => {
  const now = Date.parse("2026-10-29T12:00:00Z");
  const old = { published: "2024-12-09T00:00:00Z", first_seen: "2026-10-28T00:00:00Z" };
  const view = forMe.readerContext(old, "2026-10-27T00:00:00Z", now);
  assert.equal(view.badge, "新收录");
  assert.equal(view.dateLabel, "发布 2024-12-09");
  assert.equal(view.reason, "");
  assert.equal(forMe.readerContext(old, null, now).badge, "");
  const recent = forMe.readerContext({...old, published: "2026-10-28"}, null, now);
  assert.equal(recent.dateLabel, "发布 2026-10-28");
  assert.equal(recent.reason, "");
  assert.doesNotMatch(forMe.readerContext({...old, published: "2026-11-20"}, null, now).reason, /近 7 天/);
  assert.equal(forMe.readerContext({first_seen: old.first_seen}, null, now).dateLabel, "收录 2026-10-28");
  assert.equal(forMe.readerContext({published: "bad"}, null, now).dateLabel, "日期未注明");
  assert.match(forMe.readerContext({...old, body_gap: "全文没有取到或只有很短的片段，阅读时请打开来源核对。"}, null, now).reason, /全文没有取到/);
  assert.doesNotMatch(forMe.readerContext({...old, body_review_required: true}, null, now).reason, /正文不完整/);
});

test("recent picks prioritize readable bodies while unverified records stay discoverable", () => {
  const now = Date.parse("2026-10-29T12:00:00Z");
  const pending = {...event("aaaaaaaaaaaa", {published:"2026-10-28",firstSeen:"2026-10-28",topics:["Data Agent"],importance:99}), body_review_required:true};
  const ready = event("bbbbbbbbbbbb", {published:"2026-10-27",firstSeen:"2026-10-27",topics:["Data Agent"],importance:50});
  for (const prefs of [{}, {topics:["Data Agent"]}]) {
    const state = forMe.normalizeState(prefs);
    const result = forMe.sections([pending, ready], state, now, "2026-10-26");
    assert.deepEqual(result.must.map(e=>e.event_id), [ready.event_id]);
    assert.ok(result.ranked.some(e=>e.event_id===pending.event_id));
    assert.ok(result.updates.some(e=>e.event_id===pending.event_id));
    assert.equal(forMe.sections([pending],state,now,null).must.length,0);
  }
});

test("first-screen picks require an introduction without removing incomplete articles from ranking", () => {
  const now = Date.parse("2026-11-02T01:00:00Z");
  const ready = event("bbbbbbbbbbbb", {published:"2026-11-01", topics:["Data Agent"]});
  for (const field of ["zh_summary"]) {
    for (const value of [undefined, "", " \n\t "]) {
      const incomplete = {...ready, event_id:"aaaaaaaaaaaa", importance:99, [field]:value};
      for (const prefs of [{}, {topics:["Data Agent"]}]) {
        const state = forMe.normalizeState(prefs);
        const result = forMe.sections([incomplete, ready], state, now, null);
        assert.deepEqual(result.must.map(e=>e.event_id), [ready.event_id]);
        assert.ok(result.ranked.some(e=>e.event_id===incomplete.event_id));
        assert.equal(incomplete[field],value);
        state.affinity = {matches:{[incomplete.event_id]:{score:100,value:"具体工作",sourceId:ready.event_id}}};
        assert.equal(forMe.sections([incomplete],state,now,null).must.length,0);
      }
    }
  }
  const noEditorialReason = {...ready,reason:""};
  assert.equal(forMe.sections([noEditorialReason],forMe.normalizeState({}),now,null).must.length,1);
});

function event(id, options = {}) {
  return {
    event_id: id,
    zh_title: options.title || id,
    zh_summary: "摘要",
    reason: "为什么重要",
    topics: options.topics || [],
    vendors: options.vendors || [],
    importance: options.importance || 50,
    heat: options.heat || 50,
    published: options.published || "2026-08-21T12:00:00+08:00",
    first_seen: options.firstSeen || "2026-08-21T13:00:00+08:00",
    items: [{ source: "Source" }],
  };
}

test("personal scoring overrides fixed global direction priority while dismissals remain authoritative", () => {
  const rows = [0, 1, 2, 3, 4, 5].map(priority => ({
    ...event(String(priority + 1).repeat(12), { vendors: ["Vendor"], heat: priority * 19 }),
    focus: { priority, practical: false },
  }));
  const state = forMe.normalizeState({ vendors: ["Vendor"], dismissed: [rows[0].event_id] });
  const unrelated = { ...rows[0], event_id: "ffffffffffff", vendors: ["Other"] };
  const ranked = forMe.rankEvents([unrelated, ...rows.slice().reverse()], state, Date.now(), true);
  assert.deepEqual(ranked.map(e => e.focus.priority), [5, 4, 3, 2, 1]);
});

test("state is local, bounded and de-duplicated", () => {
  const state = forMe.normalizeState({
    topics: ["Data Agent", "Data Agent", " 语义层 "],
    vendors: ["Snowflake", "Snowflake"],
    dismissed: ["aaaaaaaaaaaa", "aaaaaaaaaaaa"],
    read: { aaaaaaaaaaaa: "2026-08-22T00:00:00Z", "unsafe/id": "x" },
    lastVisit: "not-a-date",
  });
  assert.deepEqual(state.topics, ["Data Agent", "语义层"]);
  assert.deepEqual(state.vendors, ["Snowflake"]);
  assert.deepEqual(state.dismissed, ["aaaaaaaaaaaa"]);
  assert.deepEqual(Object.keys(state.read), ["aaaaaaaaaaaa"]);
  assert.equal(state.lastVisit, "");
});

test("one product provides an exact feed while old topic preferences survive", () => {
  const old = forMe.normalizeState({ topics: ["语义层"], vendors: ["Snowflake"] });
  assert.deepEqual(old.products, []);
  assert.deepEqual(old.topics, ["语义层"]);
  const state = forMe.normalizeState({ products: ["hex", "hex", "../bad"] });
  assert.deepEqual(state.products, ["hex"]);
  const target = { ...event("aaaaaaaaaaaa"), product_ids: ["hex"] };
  const unrelated = event("bbbbbbbbbbbb", { vendors: ["Hex"] });
  assert.deepEqual(forMe.rankEvents([unrelated, target], state, Date.now(), true).map(e => e.event_id), ["aaaaaaaaaaaa"]);
  assert.deepEqual(forMe.matchReasons(target, state), [{ kind: "product", value: "hex" }]);
  assert.deepEqual(forMe.buildSuggestions([], [{id:"hex",name:"Hex"}])[0], {kind:"product",value:"hex",label:"Hex"});
});

test("explicit follows outrank global popularity and explain the match", () => {
  const state = forMe.normalizeState({ topics: ["语义层"], vendors: [] });
  const matching = event("aaaaaaaaaaaa", { topics: ["语义层"], importance: 55, heat: 30 });
  const popular = event("bbbbbbbbbbbb", { topics: ["Data Agent"], importance: 99, heat: 99 });
  const ranked = forMe.rankEvents([popular, matching], state, Date.parse("2026-08-22T00:00:00Z"), true);
  assert.deepEqual(ranked.map((item) => item.event_id), ["aaaaaaaaaaaa"]);
  assert.deepEqual(forMe.matchReasons(matching, state), [{ kind: "topic", value: "语义层" }]);
});

test("quality, trend and personal fit remain independent ranking inputs", () => {
  const state = forMe.normalizeState({ topics: ["语义层"], vendors: [] });
  state.feedback = forMe.normalizeFeedbackStore({ entries: {
    aaaaaaaaaaaa: {
      value: "not_useful", reason: "irrelevant", topics: ["语义层"], vendors: [], source: "Source"
    }
  }});
  const rejected = event("aaaaaaaaaaaa", { topics: ["语义层"], importance: 99, heat: 99 });
  rejected.quality_score = 99; rejected.trend_score = 99;
  const useful = event("bbbbbbbbbbbb", { topics: ["语义层"], importance: 55, heat: 30 });
  useful.quality_score = 55; useful.trend_score = 30;
  const ranked = forMe.rankEvents([rejected, useful], state, Date.parse("2026-08-22T00:00:00Z"), true);
  assert.deepEqual(ranked.map((item) => item.event_id), ["bbbbbbbbbbbb", "aaaaaaaaaaaa"]);
  assert.equal(forMe.fitScore(rejected, state, state.feedback), 0);
  assert.ok(forMe.fitScore(useful, state, state.feedback) > 0);
});

test("new count uses ingestion time rather than an old publication date", () => {
  const olderArticleAddedToday = event("aaaaaaaaaaaa", {
    published: "2026-07-01T00:00:00Z",
    firstSeen: "2026-08-22T09:00:00Z",
  });
  assert.equal(forMe.isNewSince(olderArticleAddedToday, "2026-08-22T08:00:00Z"), true);
  assert.equal(forMe.isNewSince(olderArticleAddedToday, "2026-08-22T10:00:00Z"), false);
});

test("suggestions contain both topics and vendors with stable topic priority", () => {
  const suggestions = forMe.buildSuggestions([
    event("aaaaaaaaaaaa", { topics: ["语义层"], vendors: ["Snowflake"] }),
    event("bbbbbbbbbbbb", { topics: ["Data Agent"], vendors: ["Databricks"] }),
    event("cccccccccccc", { topics: ["Data Agent"], vendors: ["Snowflake"] }),
  ]);
  assert.deepEqual(suggestions.slice(0, 2).map((item) => item.value), ["Data Agent", "语义层"]);
  assert.ok(suggestions.some((item) => item.kind === "vendor" && item.value === "Snowflake"));
});

test("ranking computes each score once without mutating events", () => {
  let calls = 0;
  const rows = Array.from({length: 80}, (_, i) => {
    const row = event(String(i).padStart(12, "0"));
    Object.defineProperty(row, "quality_score", {get() { calls++; return 50; }});
    return row;
  });
  const original = rows.slice();
  const ranked = forMe.rankEvents(rows, forMe.normalizeState({}), Date.now(), false);
  assert.equal(calls, rows.length);
  assert.equal(ranked.length, rows.length);
  assert.deepEqual(rows, original);
});

const today = Date.parse("2026-10-18T07:00:00Z");
test("work choices produce different leading recommendations and bounded migrated state", () => {
  const agent = event("aaaaaaaaaaaa", {title: "Agent 工具调用评测", published: "2026-10-18T00:00:00Z"});
  const platform = event("bbbbbbbbbbbb", {title: "湖仓成本与迁移", published: "2026-10-18T00:00:00Z"});
  for (const [task, expected] of [["agent", agent], ["platform", platform]]) {
    const state = forMe.normalizeState({tasks: [task, task, "invalid"], topics: ["语义层"]});
    assert.deepEqual(state.tasks, [task]);
    assert.deepEqual(state.topics, ["语义层"]);
    assert.equal(forMe.rankEvents([agent, platform], state, today, true)[0], expected);
    assert.equal(forMe.matchReasons(expected, state)[0].kind, "task");
  }
});
test("sections keep read and stale stories out of today's picks and do not duplicate cards", () => {
  const state = forMe.normalizeState({tasks:["agent"], read:{aaaaaaaaaaaa:"2026-10-18"}});
  const read = event("aaaaaaaaaaaa", {title:"Agent tools", published:"2026-10-18T00:00:00Z"});
  const old = event("bbbbbbbbbbbb", {title:"Agent实践", published:"2026-08-01T00:00:00Z"});
  const fresh = event("cccccccccccc", {title:"Agent评测", published:"2026-10-17T00:00:00Z"});
  const result = forMe.sections([read, old, fresh], state, today, "2026-10-18T00:00:00Z");
  assert.deepEqual(result.must, [fresh]); assert.deepEqual(result.work, [old]);
  const ids = [...result.must,...result.updates,...result.work,...result.discovery].map(e=>e.event_id);
  assert.equal(new Set(ids).size, ids.length);
  assert.equal(forMe.sections([read, old],state,today, "2026-10-18T00:00:00Z").must.length,0);
});

test("generic engineering design tradeoffs do not imply product design relevance", () => {
  const state = forMe.normalizeState({tasks:["design"]});
  const training = {...event("aaaaaaaaaaaa", {title:"Qwen训练性能优化"}),zh_summary:"讨论性能测量、实现细节与设计权衡",reason:"对产品设计有启发"};
  assert.deepEqual(forMe.taskReasons(training,state),[]);
  assert.equal(forMe.taskReasons({...training,zh_title:"AI产品设计中的交互与界面"},state).length,1);
});

test('section ranking equals the public ranking filtered by relevance, with one stable personalization decision', () => {
  const events = require('./fixtures/reading-intents.json');
  const affinity = require('../pipeline/assets/content-affinity');
  const now = Date.parse('2026-10-18T08:00:00Z');
  for (const options of [{}, {topics:['Data Agent'], tasks:['agent']}, {reading:{enabled:true,entries:{'64843a2454f2':[now],'7175222a4aa1':[now]}}}]) {
    const state = forMe.normalizeState(options);
    state.reading = options.reading || {enabled:true,entries:{}};
    state.affinity = affinity.profile(events,state,now);
    const personalized = state.topics.length > 0 || Object.keys(state.affinity.matches).length > 0;
    const expected = forMe.rankEvents(events,state,now,personalized);
    const grouped = forMe.sections(events,state,now,null);
    assert.deepEqual(grouped.ranked,expected);
  }
});

test('exhausted follows keep discovery unread, recent and distinct without changing preferences', () => {
  const now = Date.parse('2026-10-20T00:00:00Z');
  const matched = event('aaaaaaaaaaaa',{vendors:['Cube'],published:'2026-10-19T00:00:00Z'});
  const discovery = event('bbbbbbbbbbbb',{vendors:['Other'],published:'2026-10-19T00:00:00Z'});
  const hidden = {...discovery,event_id:'cccccccccccc'};
  const old = {...discovery,event_id:'dddddddddddd',published:'2020-01-01T00:00:00Z'};
  const state = forMe.normalizeState({vendors:['Cube'],read:{[matched.event_id]:'2026-10-20'},dismissed:[hidden.event_id]});
  const before = JSON.stringify(state);
  const grouped = forMe.sections([matched,discovery,hidden,old],state,now,null);
  assert.equal(grouped.must.length + grouped.updates.length + grouped.work.length,0);
  assert.deepEqual(grouped.discovery,[discovery]);
  assert.equal(JSON.stringify(state),before);
  const exhausted = forMe.sections([matched,hidden,old],state,now,null);
  assert.equal(exhausted.discovery.length,0);
});

test("server promotion decisions suppress thin announcements while legacy and insufficient-body records stay available", () => {
  const low = { ...event("low"), promotion_suppressed: true };
  const legacy = event("legacy");
  const insufficient = { ...event("partial"), promotion_suppressed: false, information_value: { status: "insufficient_body" } };
  const state = forMe.normalizeState({});
  assert.deepEqual(new Set(forMe.rankEvents([low, legacy, insufficient], state, Date.now(), false).map(e => e.event_id)), new Set(["legacy", "partial"]));
  assert.equal(forMe.rankEvents([{ ...low, promotion_suppressed: false }], state, Date.now(), false).length, 1);
});

test('platform selection requires data context alongside generic selection terms', () => {
  const state = forMe.normalizeState({tasks:['platform']});
  const security = {...event('1e5d7bc25ab3', {title:'AWS Ships Continuum for Code Vulnerabilities'}), topics:[], category:'platform', zh_summary:'The service proves exploitability in a sandbox. Published pricing charges per finding and per line of code.'};
  assert.deepEqual(forMe.taskReasons(security,state), [], 'Broad category and pricing are insufficient');
  assert.deepEqual(forMe.rankEvents([security],state,Date.now(),true), []);
  assert.equal(forMe.rankEvents([security],state,Date.now(),false).length,1, 'Keep the article discoverable');
  for (const title of ['数据库性能比较','湖仓迁移成本','BigQuery pricing changes','SQL engine benchmark','data warehouse pricing']) {
    assert.equal(forMe.taskReasons({...security,zh_title:title},state).length,1,title);
  }
  assert.deepEqual(forMe.taskReasons({...security,zh_title:'手机性能与迁移',zh_summary:'软件兼容成本'},state),[]);
  assert.equal(forMe.taskReasons({...security,topics:['湖仓']},state).length,1,'Explicit data topic still works');
});

test("pending originals stay labeled discovery items and rejected records disappear", () => {
  const now = Date.parse("2026-11-07T12:00:00Z");
  const pending = {...event("aaaaaaaaaaaa", {published:"2026-11-06", firstSeen:"2026-11-06"}), enrichment_status:"pending"};
  const rejected = {...pending, event_id:"bbbbbbbbbbbb", enrichment_status:"rejected"};
  const result = forMe.sections([pending,rejected], forMe.normalizeState({}), now, "2026-11-05");
  assert.equal(result.must.length,0);
  assert.deepEqual(result.ranked.map(e=>e.event_id),[pending.event_id]);
  assert.match(forMe.readerContext(pending,null,now).reason,/中文摘要与推荐理由尚未生成/);
});

test('state deltas preserve another tab and propagate cancellation without resurrecting stale values', () => {
  const original=forMe.normalizeState({topics:['Data Agent'],read:{a:'old'},dismissed:['b']});
  const latest=forMe.normalizeState({topics:[],read:{c:'new'},dismissed:[]});
  const after=forMe.normalizeState({...original,dismissed:['b','d']});
  assert.deepEqual(forMe.mergeStateChange(original,after,latest),forMe.normalizeState({topics:[],read:{c:'new'},dismissed:['d']}));
  const beforeUndo=forMe.normalizeState({read:{a:'one',b:'two'},dismissed:['a','b'],topics:['Data Agent','语义层']});
  const undo=forMe.normalizeState({read:{b:'two'},dismissed:['b'],topics:['语义层']});
  const other=forMe.normalizeState({read:{a:'one',b:'two',c:'three'},dismissed:['a','b','c'],topics:['Data Agent','语义层','ChatBI']});
  assert.deepEqual(forMe.mergeStateChange(beforeUndo,undo,other),forMe.normalizeState({read:{b:'two',c:'three'},dismissed:['b','c'],topics:['语义层','ChatBI']}));
});

test('visits deduplicate reloads, cross-tab entry and history return but separate inactivity and local days', () => {
  const now=new Date(2026,10,2,12).getTime();
  const first=forMe.visitState({},now,false);
  assert.equal(forMe.visitState(first,now+29*60000,false).id,first.id);
  const second=forMe.visitState(first,now+30*60000,false);
  assert.notEqual(second.id,first.id);assert.deepEqual(second.previous,[first.id]);
  const third=forMe.visitState(second,now+61*60000,false);
  assert.deepEqual(third.previous,[first.id,second.id]);
  assert.equal(forMe.visitState(first,now+86400000,true).id,first.id,'History return preserves the reading round');
  const midnight=new Date(2026,10,2,23,59).getTime();
  assert.notEqual(forMe.visitState(forMe.visitState({},midnight,false),midnight+120000,false).id,midnight);
});

test('exposure needs uninterrupted half-visible foreground dwell and is private, deduplicated and bounded', () => {
  const eligible={visible:true,focused:true,ratio:.5,elapsed:.25};
  let seconds=0;for(let i=0;i<11;i++) seconds=forMe.exposureSeconds(seconds,eligible);
  assert(seconds<3);assert.equal(forMe.exposureSeconds(seconds,eligible),3);
  for(const change of [{ratio:.49},{visible:false},{focused:false}]) assert.equal(forMe.exposureSeconds(2.9,{...eligible,...change}),0);
  assert.equal(forMe.exposureSeconds(0,{...eligible,elapsed:100}),1,'A suspended timer cannot invent three seconds');
  const now=Date.now();let exposure=forMe.recordExposure({},'a',now,true,now);
  exposure=forMe.recordExposure(exposure,'a',now,true,now);
  assert.deepEqual(exposure.entries.a,{seen:[now],lead:[now]});
  for(let i=0;i<220;i++) exposure=forMe.recordExposure(exposure,'a'+i,now,false,now);
  assert.equal(Object.keys(exposure.entries).length,200);
  assert.equal(Object.keys(forMe.normalizeExposure(exposure,now+15*86400000).entries).length,0);
  assert.deepEqual(Object.keys(exposure).sort(),['entries','version']);
});

test('two qualified prior lead exposures rotate only a close relevant reviewed alternative, including old inventory', () => {
  const now=Date.parse('2026-12-03T12:00:00Z');
  const a=event('a',{topics:['Data Agent'],published:'2026-12-02',importance:85});
  const b=event('b',{topics:['Data Agent'],published:'2026-12-02',importance:80});
  const state=forMe.normalizeState({topics:['Data Agent']});state.visit={id:now,previous:[now-7200000,now-3600000]};
  state.exposure={entries:{a:{seen:state.visit.previous,lead:state.visit.previous}}};
  assert.deepEqual(forMe.rotateLead([a,b],state,now).map(e=>e.event_id),['b','a']);
  for(const alternate of [{...b,topics:[]},{...b,quality_score:50},{...b,enrichment_status:'pending'},{...b,body_review_required:true},{...b,zh_summary:''}]) {
    assert.equal(forMe.rotateLead([a,alternate],state,now)[0].event_id,'a');
  }
  state.reading={enabled:false,entries:{}};assert.equal(forMe.rotateLead([a,b],state,now)[0].event_id,'a');
  delete state.reading;state.exposure.entries.a.lead=[state.visit.previous[1]];
  assert.equal(forMe.rotateLead([a,b],state,now)[0].event_id,'a','One prior lead visit is insufficient');
  state.exposure.entries.a.lead=state.visit.previous;
  const old=[a,b].map(e=>({...e,published:'2026-01-01',first_seen:'2026-01-01'}));
  const generic={...state,topics:[]};const groups=forMe.sections(old,generic,now,null);
  assert.equal(groups.must.length,0);assert.equal(groups.feed[0].event_id,'b');
});

test('a fixed editorial direction is bounded and cannot outrank every stronger fresh article', () => {
  const now=Date.parse('2026-12-03T12:00:00Z');
  const old={...event('old',{published:'2026-10-01',importance:75}),focus:{priority:0,practical:true}};
  const fresh={...event('fresh',{published:'2026-12-03',importance:90}),focus:{priority:5}};
  assert.equal(forMe.rankEvents([old,fresh],forMe.normalizeState({}),now,false)[0].event_id,'fresh');
});

test('stable snapshots remove only acted-on cards, retain relative order and restore undo in place', () => {
  const now=Date.parse('2026-12-03T12:00:00Z'),state=forMe.normalizeState({});
  const events=['a','b','c','d'].map(id=>event(id,{published:'2026-12-02'}));
  const snapshot=forMe.snapshotGroups(forMe.sections(events,state,now,null));
  const original=snapshot.must.slice();state.read[original[0]]='manual';state.dismissed=[original[1]];
  const result=forMe.restoreGroups(snapshot,[...events,event('new',{importance:100})],state);
  assert.deepEqual(result.must.map(e=>e.event_id),original.slice(2));
  state.dismissed=[];
  assert.deepEqual(forMe.restoreGroups(snapshot,events,state).must.map(e=>e.event_id),original.slice(1));
});

test('frozen full queues replenish beyond fifteen actions without moving survivors or taking new data', () => {
  const now=Date.parse('2026-12-03T12:00:00Z'),state=forMe.normalizeState({});
  const events=Array.from({length:38},(_,i)=>({...event('queue_'+i,{published:'2026-12-02',firstSeen:'2026-12-02',importance:95-i}),focus:{practical:true}}));
  const grouped=forMe.sections(events,state,now,null),snapshot=forMe.snapshotGroups(grouped);
  assert.equal(snapshot.work.length,0,'A hidden generic work group cannot reserve candidates');
  assert.deepEqual(snapshot.feed.slice(0,12),grouped.feed.map(e=>e.event_id),'Must reserves cannot steal the initial feed');
  const assigned=['must','feed','work','discovery'].flatMap(key=>snapshot[key]);
  assert.equal(assigned.length,events.length);assert.equal(new Set(assigned).size,events.length);
  const catalog=events.concat(event('new_after_snapshot',{published:'2026-12-03',importance:100}));
  const visible=()=>{const g=forMe.restoreGroups(snapshot,catalog,state);return [...g.must.slice(0,3),...g.feed.slice(0,12),...g.work.slice(0,6),...g.discovery.slice(0,2)].map(e=>e.event_id);};
  let seen=new Set();
  for(let i=0;i<events.length;i++) {
    const before=visible();assert(before.length>0,'No false empty state while an eligible frozen candidate remains');
    assert(!before.includes('new_after_snapshot'));
    const removed=before[0];seen.add(removed);
    if(i%2) state.dismissed.push(removed);else state.read[removed]='manual';
    const after=visible();
    assert.deepEqual(after.filter(id=>before.includes(id)),before.filter(id=>id!==removed),'Survivors keep their relative order across groups');
    if(i===15) assert(after.length>0,'The seventeenth operation remains possible');
  }
  assert.equal(seen.size,events.length);assert.deepEqual(visible(),[],'Actual exhaustion has no invented fallback');
});

test('personal reserve queues keep original relevance, age and review gates without duplicates', () => {
  const now=Date.parse('2026-12-03T12:00:00Z'),state=forMe.normalizeState({topics:['Data Agent']});
  const events=Array.from({length:30},(_,i)=>event('match_'+i,{topics:['Data Agent'],published:'2026-12-02',firstSeen:'2026-12-02',importance:90-i}));
  events.push({...events[0],event_id:'pending_reserve',enrichment_status:'pending',importance:20},
    {...events[0],event_id:'review_reserve',body_review_required:true,importance:19},
    {...events[0],event_id:'incomplete_reserve',zh_summary:'',importance:18},
    {...events[0],event_id:'unrelated',topics:['湖仓'],importance:95},
    {...events[0],event_id:'old_ineligible',published:'2020-01-01',first_seen:'2020-01-01',importance:5});
  const g=forMe.sections(events,state,now,null),q=g.queues;
  assert(q.must.every(e=>e.topics.includes('Data Agent')&&!e.body_review_required&&e.enrichment_status!=='pending'&&e.zh_summary));
  assert(q.feed.every(e=>e.topics.includes('Data Agent')&&Date.parse(e.first_seen)>=now-7*86400000));
  assert(q.discovery.every(e=>!e.topics.includes('Data Agent')&&Date.parse(e.published)>=now-7*86400000));
  const all=['must','feed','work','discovery'].flatMap(key=>q[key].map(e=>e.event_id));
  assert.equal(all.length,new Set(all).size);assert(!all.includes('old_ineligible'));
  assert(all.includes('pending_reserve')&&all.includes('review_reserve')&&all.includes('incomplete_reserve'),'Incomplete material remains discoverable outside the curated picks');
});
