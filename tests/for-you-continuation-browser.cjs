'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const {assertPriorityState}=require('./for-you-assertions.cjs');
module.exports = async function(context, base, out, width) {
  const page = await context.newPage(), errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(base + 'for-me.html', {waitUntil:'networkidle'});
  const data = await (await context.request.get(base + 'data/latest-lite.json')).json();
  const readIds = data.events.filter(event => (event.vendors || []).includes('Cube')).map(event => event.event_id);
  assert(readIds.length > 0 && readIds.length < 500, 'Need a bounded real followed collection');
  async function setState(options) {
    // Leave the old round before replacing this independent comparison fixture.
    await page.goto(base + 'about.html', {waitUntil:'domcontentloaded'});
    await page.evaluate(options => {
      for (const key of ['dh_reading_v1','dh_for_me_v1','dh_favs','dh_favs_v2','dh_content_feedback_v1','dh_default_home_v1']) localStorage.removeItem(key);
      localStorage.setItem('dh_for_me_v1', JSON.stringify({setupDone:true,...options}));
      sessionStorage.clear();
    }, options);
    await page.goto(base + 'for-me.html', {waitUntil:'networkidle'});
    await page.locator('#fmContent').waitFor();
  }
  await setState({vendors:['Cube'],read:Object.fromEntries(readIds.map(id => [id,new Date().toISOString()]))});
  await assertPriorityState(page, data.events);
  assert.equal(await page.locator('#fmDiscoveryTitle').textContent(), '继续发现');
  assert(!(await page.locator('#fmMust').isVisible()));
  assert(!(await page.locator('#fmEmpty').isVisible()));
  assert(!(await page.locator('#fmWork').isVisible()));
  const first = page.locator('#fmDiscoveryList .fm-signal').first();
  await first.waitFor();
  const top = (await first.boundingBox()).y;
  assert(top < 220, `After reading, next article starts at ${top}px`);
  assert((await page.locator('#fmDiscovery .fm-section-head p').innerText()).includes('关注范围外'));
  assert.doesNotMatch(await first.innerText(), /关注范围之外|发现新方向/);
  const badges = await first.locator('.fm-signal-badge').allTextContents();
  assert(badges.length > 0);
  for (const badge of badges) assert(!badge.includes('优先推荐'));
  await page.screenshot({path:path.join(out, `${width}-for-you-continuation.png`)});
  const id = await first.getAttribute('data-event-id');
  await first.locator('[data-action="read"]').click();
  assert.equal(await page.locator(`#fmDiscoveryList [data-event-id="${id}"]`).count(),0);
  const second = await first.getAttribute('data-event-id');
  await first.locator('[data-action="dismiss"]').click();
  assert.equal(await page.locator(`#fmDiscoveryList [data-event-id="${second}"]`).count(),0);
  await page.locator('#fmNotice button').click();
  assert.equal(await page.locator(`#fmDiscoveryList [data-event-id="${second}"]`).count(),1);
  const saved = await page.evaluate(()=>JSON.parse(localStorage.getItem('dh_for_me_v1')));
  assert.deepEqual(saved.vendors,['Cube']);
  for (const readId of readIds) assert(saved.read[readId], 'Original reading history retained');
  assert(saved.read[id]);
  await assertPriorityState(page, data.events);

  // Small deterministic response tests reference-only and genuinely exhausted states.
  // It stays inside this disposable browser; production data is never changed.
  const reference = {enrichment_status:'complete',promotion_suppressed:false,body_review_required:false,zh_title:'Synthetic durable reference',zh_summary:'Local browser reference-only fixture',reason:'Reference-only discovery acceptance',event_id:'aaaaaaaaaaaa',vendors:['Cube'],topics:[],published:'2020-01-01T00:00:00Z',first_seen:'2020-01-01T00:00:00Z',shelf:'reference',focus:{practical:true}};
  await page.route('**/data/latest-lite-columns.json*', route => route.fulfill({contentType:'application/json',body:JSON.stringify({events:[reference],products:[]})}));
  await setState({vendors:['Cube']});
  await assertPriorityState(page, [reference]);
  assert(await page.locator('#fmWork').isVisible());
  assert(!(await page.locator('#fmEmpty').isVisible()));
  assert((await page.locator('#fmWork .fm-signal').first().boundingBox()).y < 220);
  await page.locator('#fmWork [data-action="read"]').click();
  await assertPriorityState(page, [reference]);
  assert(await page.locator('#fmEmpty').isVisible(), 'Show honest empty state when nothing remains');
  assert.equal(await page.locator('.fm-signal:visible').count(),0);
  await page.unroute('**/data/latest-lite-columns.json*');
  // A full frozen queue must remain reachable after the original 15 cards.
  // Practical rows also exercise the hidden generic work-group reservation edge.
  const queueDate=new Date(Date.now()-86400000).toISOString();
  const queue=Array.from({length:38},(_,i)=>({event_id:(i+1).toString(16).padStart(12,'0'),zh_title:`Queue ${i+1}: query validation`,zh_summary:'A complete reviewed introduction.',reason:'Concrete verification for data work.',quality_score:95-i,trend_score:50,published:queueDate,first_seen:queueDate,enrichment_status:'complete',body_review_required:false,topics:['Data Agent'],vendors:[],focus:{practical:true},items:[{source:'Queue fixture'}]}));
  let servedQueue=queue;
  await page.route('**/data/latest-lite-columns.json*',route=>route.fulfill({contentType:'application/json',body:JSON.stringify({events:servedQueue,products:[]})}));
  await setState({});
  const visibleIds=()=>page.locator('#fmMustList .fm-signal:visible, #fmFeedList .fm-signal:visible, #fmWorkList .fm-signal:visible, #fmDiscoveryList .fm-signal:visible').evaluateAll(nodes=>nodes.map(node=>node.dataset.eventId));
  assert.equal((await visibleIds()).length,15);
  const consumed=new Set(),steps=[];
  for(let i=0;i<queue.length;i++) {
    const before=await visibleIds();assert(before.length>0,'Do not show a false empty state while the frozen queue has eligible rows');
    assert.equal(new Set(before).size,before.length,'Visible groups cannot duplicate an article');
    const removed=before[0];assert(!consumed.has(removed));consumed.add(removed);
    await page.locator(`[data-event-id="${removed}"] [data-action="${i%2?'dismiss':'read'}"]`).first().click();
    const after=await visibleIds();
    assert.deepEqual(after.filter(id=>before.includes(id)),before.slice(1),'Appending reserves cannot reorder or evict surviving visible cards');
    steps.push({operation:i+1,remainingVisible:after.length,empty:await page.locator('#fmEmpty').isVisible()});
    if(i===15) {
      assert(after.length>0,'The 17th operation must be possible without waiting for a new visit');
      servedQueue=[{...queue[0],event_id:'ffffffffffff',quality_score:100},...queue];
      await page.reload({waitUntil:'networkidle'});await page.locator('#fmContent').waitFor();
      assert.deepEqual(await visibleIds(),after,'Reload keeps the replenished round order');
    }
    assert(!(await visibleIds()).includes('ffffffffffff'),'Fresh server data cannot enter an existing round through refill');
  }
  assert.equal(consumed.size,38);assert.deepEqual(await visibleIds(),[]);
  assert(await page.locator('#fmEmpty').isVisible(),'A truly exhausted frozen queue has an honest empty state');
  require('node:fs').writeFileSync(path.join(out,`${width}-for-you-full-queue.json`),JSON.stringify({status:'PASS',consumed:consumed.size,steps},null,2));
  await page.unroute('**/data/latest-lite-columns.json*');
  await setState({vendors:['No matching vendor in this index']});
  await assertPriorityState(page, data.events);
  assert.equal(await page.locator('#fmDiscoveryTitle').textContent(),'继续发现');
  assert(!(await page.locator('#fmDiscovery .fm-section-head p').textContent()).includes('已读完'), 'No match must not imply reading completion');
  assert.deepEqual(errors,[]);
  await page.close();
  return {readIds:readIds.length,firstArticleTop:top,historyPreserved:true,readDismissUndo:true,referenceAndEmptyStates:true,fullFrozenQueue:38,survivorOrderPreserved:true,newDataExcluded:true};
};
