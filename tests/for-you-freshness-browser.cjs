'use strict';
// Disposable, same-origin browser fixtures. Real visibility/dwell; only the
// thirty-minute visit boundary uses a clock jump. Never writes server data.
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const CARDS='#fmMustList .fm-signal:visible, #fmFeedList .fm-signal:visible, #fmWorkList .fm-signal:visible, #fmDiscoveryList .fm-signal:visible';
module.exports=async function(parent,base,out,width){
  const context=await parent.browser().newContext({viewport:{width,height:900},extraHTTPHeaders:{DNT:'1'}});
  const errors=[],requests=[];let fail=false,version=1;
  const originTime=Date.now();
  const fixture=(id,quality,extra={})=>({event_id:id,zh_title:`${id}：数据平台的查询与验证实践`,zh_summary:'一篇有完整介绍的数据工作实践，说明查询验证方法及适用边界。',reason:'帮助判断查询是否可靠，并保留可复查的技术依据。',quality_score:quality,trend_score:50,topics:['Data Agent'],vendors:[],published:new Date(originTime-86400000).toISOString(),first_seen:new Date(originTime-86400000).toISOString(),enrichment_status:'complete',focus:{priority:4,practical:true},items:[{source:'Browser fixture'}],...extra});
  let articles=[fixture('lead_a',85),fixture('close_b',80),fixture('close_c',76),fixture('weak_d',45),fixture('pending_e',100,{enrichment_status:'pending'}),fixture('unverified_f',100,{body_review_required:true})];
  await context.route('**/data/latest-lite*.json*',async route=>{
    requests.push({url:route.request().url(),headers:route.request().headers(),version,time:Date.now()});
    if(fail) return route.fulfill({status:503,body:'temporary test failure'});
    if(route.request().headers()['if-none-match']===`"fixture-${version}"`) return route.fulfill({status:304,headers:{ETag:`"fixture-${version}"`}});
    return route.fulfill({status:200,contentType:'application/json',headers:{ETag:`"fixture-${version}"`},body:JSON.stringify({events:articles,products:[],generated_at:new Date(originTime).toISOString()})});
  });
  await context.route('**/e/lead_a.html',route=>route.fulfill({contentType:'text/html',body:'<!doctype html><title>Short visit</title><main>Article fixture</main>'}));
  await context.addInitScript(()=>{
    // Advance Date only. Playwright's clock also replaces performance entries,
    // which would erase the real back_forward navigation signal under test.
    const NativeDate=Date,offset=()=>Number(localStorage.getItem('_test_visit_offset'))||0;
    window.Date=class extends NativeDate {
      constructor(...args){super(...(args.length?args:[NativeDate.now()+offset()]));}
      static now(){return NativeDate.now()+offset();}
    };
    window.advanceVisitTime=()=>localStorage.setItem('_test_visit_offset',String(offset()+31*60000));
  });
  const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
  const ids=()=>page.locator(CARDS).evaluateAll(nodes=>nodes.map(n=>n.dataset.eventId));
  const first=()=>page.locator(CARDS).first();
  const load=async()=>{await page.goto(base+'for-me.html',{waitUntil:'domcontentloaded'});await page.locator('#fmContent').waitFor();await page.bringToFront();};
  const exposure=()=>page.evaluate(()=>JSON.parse(localStorage.getItem('dh_for_me_exposure_v1')||'{"entries":{}}'));
  let clock=originTime;
  async function newVisit(){
    await page.goto(base+'about.html',{waitUntil:'domcontentloaded'});
    clock+=31*60000;await page.evaluate(()=>window.advanceVisitTime());
    await load();
  }
  await load();
  const initial=await ids();assert.equal(initial[0],'lead_a');
  // A brief detail visit does not create either manual or effective reading.
  await first().locator('.fm-signal-title').click();
  await page.goBack({waitUntil:'domcontentloaded'});await page.locator('#fmContent').waitFor();
  assert.equal(await page.evaluate(()=>JSON.parse(localStorage.getItem('dh_for_me_v1')||'{}').read?.lead_a),undefined);
  assert.equal(await page.evaluate(()=>JSON.parse(localStorage.getItem('dh_reading_v1')||'{}').entries?.lead_a),undefined);
  assert.deepEqual(await ids(),initial,'Detail history return preserves the snapshot');
  // Offscreen and quick scrolling cannot produce an exposure.
  await page.evaluate(()=>scrollTo(0,document.documentElement.scrollHeight));await page.waitForTimeout(3300);
  assert.equal((await exposure()).entries.lead_a,undefined);
  await page.evaluate(()=>scrollTo(0,0));await page.waitForTimeout(350);await page.evaluate(()=>scrollTo(0,document.documentElement.scrollHeight));
  assert.equal((await exposure()).entries.lead_a,undefined);
  await page.evaluate(()=>scrollTo(0,0));
  const background=await context.newPage();await background.goto('about:blank');await background.bringToFront();
  // Playwright forces focus on every headless page; disable that browser-level
  // emulation while testing loss of focus, rather than replacing document APIs.
  const focusSession=await context.newCDPSession(page);await focusSession.send('Emulation.setFocusEmulationEnabled',{enabled:false});
  assert.equal(await page.evaluate(()=>document.hasFocus()),false);await page.waitForTimeout(3300);
  assert.equal((await exposure()).entries.lead_a,undefined,'Background cards do not count');
  await focusSession.send('Emulation.setFocusEmulationEnabled',{enabled:true});
  await page.bringToFront();await first().scrollIntoViewIfNeeded();
  const box=await first().boundingBox();
  assert(box.height>0 && Math.min(900,box.y+box.height)-Math.max(0,box.y)>=box.height*.5,'At least half the real lead card is visible');
  await page.waitForFunction(()=>JSON.parse(localStorage.getItem('dh_for_me_exposure_v1')||'{}').entries?.lead_a?.lead?.length===1,null,{timeout:7000});
  assert.deepEqual(await ids(),initial,'Recording exposure must not reorder the current visit');
  const firstVisit=await exposure();
  await page.reload({waitUntil:'domcontentloaded'});await page.locator('#fmContent').waitFor();await page.waitForTimeout(3300);
  assert.equal((await exposure()).entries.lead_a.lead.length,1,'Reload within the same visit is deduplicated');
  await page.screenshot({path:path.join(out,`${width}-freshness-visit-one.png`)});
  await newVisit();assert.equal((await ids())[0],'lead_a','One previous exposure cannot rotate the lead');
  await first().scrollIntoViewIfNeeded();
  await page.waitForFunction(()=>JSON.parse(localStorage.getItem('dh_for_me_exposure_v1')||'{}').entries?.lead_a?.lead?.length===2,null,{timeout:7000});
  await newVisit();
  const rotated=await ids();assert.equal(rotated[0],'close_b');assert(rotated.includes('lead_a'),'Original lead remains readable');
  assert(!['weak_d','pending_e','unverified_f'].includes(rotated[0]),'Fatigue cannot promote an unqualified alternative');
  await page.screenshot({path:path.join(out,`${width}-freshness-visit-three.png`)});
  const beforeFocus=requests.length;
  await background.bringToFront();await page.bringToFront();await page.waitForTimeout(300);
  assert.equal(requests.length,beforeFocus,'Short focus performs no fetch');assert.deepEqual(await ids(),rotated);
  await background.close();
  const roundBeforeHistory=await page.evaluate(()=>JSON.parse(sessionStorage.getItem('dh_for_me_round_v1')).visit.id);
  await page.locator('[data-event-id="lead_a"] .fm-signal-title').first().click();
  clock+=31*60000;await page.evaluate(()=>window.advanceVisitTime());
  await page.goBack({waitUntil:'domcontentloaded'});await page.locator('#fmContent').waitFor();
  assert.deepEqual(await ids(),rotated,'Long detail history return preserves the same round');
  assert.equal(await page.evaluate(()=>JSON.parse(sessionStorage.getItem('dh_for_me_round_v1')).visit.id),roundBeforeHistory);
  // Another tab marks read; old state must not overwrite it on a different action.
  const other=await context.newPage();other.on('pageerror',e=>errors.push(e.message));
  await other.goto(base+'for-me.html',{waitUntil:'domcontentloaded'});await other.locator('#fmContent').waitFor();
  await other.locator('[data-event-id="close_b"] [data-action="read"]').first().click();
  await page.waitForFunction(()=>!document.querySelector('#fmMustList [data-event-id="close_b"]'));
  assert.deepEqual(await ids(),rotated.filter(id=>id!=='close_b'),'Cross-tab read removes only that item');
  await page.bringToFront();await page.locator('[data-event-id="lead_a"] [data-action="dismiss"]').first().click();
  assert(await page.evaluate(()=>JSON.parse(localStorage.getItem('dh_for_me_v1')).read.close_b),'Unrelated action preserves another tab read');
  const history=other.locator('details:has(#fmReadList)');await other.bringToFront();await history.locator(':scope > summary').click();
  await other.locator('#fmReadList [data-event-id="close_b"] [data-action="read"]').click();
  await page.waitForFunction(()=>!JSON.parse(localStorage.getItem('dh_for_me_v1')).read.close_b);
  await page.bringToFront();await page.locator('#fmNotice button').click();
  assert.deepEqual(await ids(),rotated,'Unread and undo return items to their snapshot positions');
  assert.equal(await page.evaluate(()=>JSON.parse(localStorage.getItem('dh_for_me_v1')).read.close_b),undefined,'Undo must not resurrect a removed read flag');
  await other.close();
  await page.evaluate(()=>window.dispatchEvent(new Event('blur')));clock+=31*60000;await page.evaluate(()=>window.advanceVisitTime());
  const unchangedVisit=await page.evaluate(()=>JSON.parse(sessionStorage.getItem('dh_for_me_round_v1')).visit.id);
  await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
  await page.waitForFunction(id=>JSON.parse(sessionStorage.getItem('dh_for_me_round_v1')).visit.id!==id,unchangedVisit);
  assert.equal(requests.at(-1).headers['if-none-match'],'"fixture-1"','Unchanged catalog still gets a conditional revalidation');
  const unchangedOrder=await ids();
  // A new catalog is absorbed only in a new round, with conditional GET and failure retention.
  articles=[fixture('fresh_new',100,{published:new Date(clock).toISOString(),first_seen:new Date(clock).toISOString(),trend_score:90,focus:{priority:5}}),...articles];version=2;
  await page.evaluate(()=>window.dispatchEvent(new Event('focus')));await page.waitForTimeout(150);
  assert.deepEqual(await ids(),unchangedOrder);
  await page.evaluate(()=>window.dispatchEvent(new Event('blur')));
  clock+=31*60000;await page.evaluate(()=>window.advanceVisitTime());
  await page.evaluate(()=>{window.dispatchEvent(new Event('focus'));window.dispatchEvent(new Event('focus'));});
  await page.waitForFunction(()=>document.querySelector('#fmMustList .fm-signal')?.dataset.eventId==='fresh_new');
  assert.equal(requests.at(-1).headers['if-none-match'],'"fixture-1"');
  assert.equal(new URL(requests.at(-1).url).searchParams.has('v'),false,'Revalidation uses the stable catalog URL');
  const newOrder=await ids();fail=true;
  await page.evaluate(()=>window.dispatchEvent(new Event('blur')));clock+=31*60000;await page.evaluate(()=>window.advanceVisitTime());
  const beforeFail=requests.length;
  await page.evaluate(()=>{window.dispatchEvent(new Event('focus'));window.dispatchEvent(new Event('focus'));});await page.waitForTimeout(500);
  assert.equal(requests.length,beforeFail+1,'New-round revalidation is single-flight');assert.deepEqual(await ids(),newOrder,'Failed revalidation retains current content');
  await page.evaluate(()=>window.dispatchEvent(new Event('focus')));await page.waitForTimeout(100);
  assert.equal(requests.length,beforeFail+1,'Failure does not cause a focus request loop');
  fail=false;
  await page.locator('#fmCustomize').click();await page.locator('#reading-settings summary').click();
  await page.locator('#fmBehaviorEnabled').uncheck();
  assert(Object.keys((await exposure()).entries).length>0);
  await page.evaluate(()=>{
    const setItem=Storage.prototype.setItem;
    Storage.prototype.setItem=function(key,value){if(key==='dh_for_me_exposure_v1') throw new Error('Exposure storage denied');return setItem.call(this,key,value);};
    window.restoreExposureWrites=()=>{Storage.prototype.setItem=setItem;};
  });
  await page.locator('#fmClearReading').click();
  assert.match(await page.locator('#fmNotice').innerText(),/未允许清除曝光记录/,'Partial storage failure must not claim complete clearance');
  assert(Object.keys((await exposure()).entries).length>0,'Denied exposure key really remains stored');
  assert.equal(await page.evaluate(()=>Object.keys(JSON.parse(localStorage.getItem('dh_reading_v1')).entries).length),0);
  await page.evaluate(()=>window.restoreExposureWrites());await page.locator('#fmClearReading').click();
  assert.equal(Object.keys((await exposure()).entries).length,0);await page.locator('#fmCloseSettings').click();await page.waitForTimeout(3300);
  assert.equal(Object.keys((await exposure()).entries).length,0,'Paused exposure stays cleared');
  assert.equal(await page.evaluate(()=>JSON.parse(localStorage.getItem('dh_reading_v1')).enabled),false);
  // The same mechanism works when every article is older than the recent-picks window.
  articles=[fixture('lead_a',85),fixture('close_b',80),fixture('close_c',76)].map(event=>({...event,published:'2026-01-01',first_seen:'2026-01-01'}));version=3;
  await page.goto(base+'about.html',{waitUntil:'domcontentloaded'});
  await page.evaluate(()=>{localStorage.clear();sessionStorage.clear();});await load();
  assert.equal(await page.locator('#fmMust').isVisible(),false);assert.equal((await ids())[0],'lead_a');
  await page.waitForFunction(()=>JSON.parse(localStorage.getItem('dh_for_me_exposure_v1')||'{}').entries?.lead_a?.lead?.length===1,null,{timeout:7000});
  await newVisit();assert.equal((await ids())[0],'lead_a');
  await page.waitForFunction(()=>JSON.parse(localStorage.getItem('dh_for_me_exposure_v1')||'{}').entries?.lead_a?.lead?.length===2,null,{timeout:7000});
  await newVisit();assert.equal((await ids())[0],'close_b','Old-inventory continuation rotates under the same quality gates');
  await page.screenshot({path:path.join(out,`${width}-freshness-old-inventory.png`)});
  // Missing observer and denied browser storage both degrade to a readable feed.
  for(const mode of ['no-observer','no-storage','early-settings']) {
    const fallback=await parent.browser().newContext({viewport:{width,height:900},extraHTTPHeaders:{DNT:'1'}});
    await fallback.addInitScript(mode=>{
      if(mode==='no-observer') {delete window.IntersectionObserver;localStorage.setItem('dh_for_me_exposure_v1',JSON.stringify({version:1,entries:{expired:{seen:[Date.now()-15*86400000],lead:[]}}}));}
      else if(mode==='no-storage') {Object.defineProperty(window,'localStorage',{get(){throw new Error('Storage denied');}});Object.defineProperty(window,'sessionStorage',{get(){throw new Error('Storage denied');}});}
    },mode);
    if(mode==='early-settings') await fallback.route('**/data/latest-lite*.json*',async route=>{await new Promise(resolve=>setTimeout(resolve,700));await route.continue();});
    const target=await fallback.newPage();target.on('pageerror',e=>errors.push(e.message));
    await target.goto(base+'for-me.html',{waitUntil:'domcontentloaded'});
    if(mode==='early-settings') await target.locator('#fmCustomize').click();
    await target.locator('#fmContent').waitFor();
    if(mode==='early-settings') {await target.locator('#fmSettings').waitFor({state:'visible'});await target.locator('#fmCloseSettings').click();}
    assert(await target.locator(CARDS).count()>0,mode+' keeps the feed readable');
    if(mode==='no-observer') assert.equal(await target.evaluate(()=>Object.keys(JSON.parse(localStorage.getItem('dh_for_me_exposure_v1')).entries).length),0,'Expired exposure is removed from storage even without a new exposure');
    await fallback.close();
  }
  assert.deepEqual(errors,[]);
  const result={status:'PASS',width,firstVisibleBox:box,firstVisit,initial,rotated,newOrder,requests:requests.map(r=>({url:r.url,conditional:r.headers['if-none-match']||null,version:r.version})),checks:['real half-visible foreground 3s','background/offscreen/quick-scroll exclusion','same-visit deduplication and order','third-visit qualified lead rotation','old-inventory rotation','long detail history preservation','304 next round','short click not read','cross-tab read/unread and undo','stale-write protection','new-round fresh data','single-flight/throttle/failure retention','pause/clear exposure','partial exposure-clear failure and retry','storage/observer fallback','settings during initial load']};
  await fs.writeFile(path.join(out,`${width}-freshness.json`),JSON.stringify(result,null,2));
  await context.close();
  result.nativeHistory=await nativeHistory(parent.browser().browserType(),base,out,width);
  await fs.writeFile(path.join(out,`${width}-freshness.json`),JSON.stringify(result,null,2));
  return result;
};


async function nativeHistory(browserType,base,out,width) {
  // The normal Playwright launch disables BFCache. Exercise the native restore
  // path explicitly, without request interception or a mocked performance API.
  const proxy=base.startsWith('https:')&&(process.env.HTTPS_PROXY||process.env.HTTP_PROXY);
  const browser=await browserType.launch({headless:true,ignoreDefaultArgs:['--disable-back-forward-cache'],
    ...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{channel:"chromium"}),
    ...(proxy?{proxy:{server:proxy}}:{})});
  try {
    const context=await browser.newContext({viewport:{width,height:900},extraHTTPHeaders:{DNT:'1'}});
    await context.addInitScript(()=>{
      const NativeDate=Date,offset=()=>Number(localStorage.getItem('_test_history_offset'))||0;
      window.Date=class extends NativeDate{constructor(...args){super(...(args.length?args:[NativeDate.now()+offset()]));}static now(){return NativeDate.now()+offset();}};
      window.nativeHistoryEvents=[];
      ['focus','visibilitychange','pagehide','pageshow'].forEach(name=>addEventListener(name,event=>{
        nativeHistoryEvents.push({name,persisted:event.persisted===true,time:Date.now(),visibility:document.visibilityState});
      }));
    });
    const page=await context.newPage(),errors=[];page.on('pageerror',error=>errors.push(error.message));
    await page.goto(base+'for-me.html',{waitUntil:'domcontentloaded'});await page.locator('#fmContent').waitFor();
    const before=await page.evaluate(()=>JSON.parse(sessionStorage.getItem('dh_for_me_round_v1')));
    await page.locator(CARDS).first().locator('.fm-signal-title').click();
    await page.waitForURL('**/e/*.html',{waitUntil:'domcontentloaded'});
    await page.evaluate(()=>localStorage.setItem('_test_history_offset',String(31*60000)));
    await page.goBack({waitUntil:'commit'});await page.locator('#fmContent').waitFor();await page.waitForTimeout(300);
    const after=await page.evaluate(()=>({round:JSON.parse(sessionStorage.getItem('dh_for_me_round_v1')),events:nativeHistoryEvents,nav:performance.getEntriesByType('navigation').map(entry=>entry.type)}));
    const evidence={beforeVisit:before.visit.id,afterVisit:after.round.visit.id,events:after.events,navigation:after.nav,
      beforeOrder:before.groups.must,afterOrder:after.round.groups.must,bfcache:after.events.some(event=>event.name==='pageshow'&&event.persisted)};
    await fs.writeFile(path.join(out,`${width}-native-history.json`),JSON.stringify(evidence,null,2));
    assert(evidence.bfcache,'Native BFCache must actually be observed, not inferred from a goBack call');
    assert.equal(after.round.visit.id,before.visit.id,'BFCache history return after 31 minutes keeps its round');
    assert.deepEqual(after.round.groups,before.groups,'Focus/visibility before pageshow must not reorder BFCache history');
    assert.deepEqual(errors,[]);
    return {status:'PASS',...evidence};
  } finally {await browser.close();}
}
