'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');


async function checkFavoriteEditing(browser, base, out, viewport, colorScheme) {
  const context=await browser.newContext({viewport,colorScheme,acceptDownloads:true});
  await context.addInitScript(()=>localStorage.setItem('dh_analytics_optout_v1','1'));
  const origin=new URL(base).origin;
  await context.route('**/*',route=>new URL(route.request().url()).origin===origin?route.continue():route.abort());
  const page=await context.newPage();
  const id='aaaaaaaaaaaa',other='bbbbbbbbbbbb';
  try {
    await page.goto(new URL('favorites.html',base).href,{waitUntil:'domcontentloaded'});
    await page.locator('.favorites-empty').waitFor();
    assert(!await page.locator('#projectExport').isVisible(), 'Nothing to export from an empty library');
    assert(!await page.locator('#projectFilter').isVisible(), 'Empty library has no projects to filter');
    assert(await page.locator('.project-manager summary').isVisible(), 'Project creation stays accessible');
    await page.evaluate(({id,other})=>{
      DataHotFavorites.writeRecords(localStorage,[id,other].map((event_id,index)=>({
        event_id,title:index?'另一篇资料':'核心论据资料',summary:'收藏编辑连续性',source:'测试信源',
        original_url:'https://example.com/article/'+event_id,category:'agent',topics:['Data Agent'],
        published:'2026-12-01T00:00:00Z',saved_at:'2026-12-02T00:00:00Z'
      })));
      DataHotFavorites.writeLibrary(localStorage,{projects:[{id:'p_project1',name:'项目一'},{id:'p_project2',name:'项目二'}],entries:{}});
    },{id,other});
    await page.reload({waitUntil:'domcontentloaded'});
    const select=page.locator(`[data-project-for="${id}"]`);
    const note=page.locator(`[data-project-note="${id}"]`);
    const editor=page.locator('.project-editor').filter({has:select});
    await editor.locator('summary').click();
    await select.focus();await select.selectOption('p_project1');
    assert(await editor.evaluate(el=>el.open),'Choosing a project keeps the current editor open');
    assert(await select.evaluate(el=>document.activeElement===el),'Choosing a project retains keyboard focus');
    await page.keyboard.press('Tab');
    assert(await note.evaluate(el=>document.activeElement===el),'Tab continues directly to the note');
    const text='保留关键论据\n下一步验证';await note.fill(text);
    await page.screenshot({path:path.join(out,`favorites-${viewport.width}-${colorScheme}-editing.png`)});
    await page.locator('#favoritesSearch').fill('核心论据');
    await editor.locator('summary').click();
    await select.focus();await select.selectOption('');
    assert.equal(await page.locator('#favoritesSearch').inputValue(),'核心论据','Reclassification keeps the active search');
    assert(await editor.evaluate(el=>el.open),'Unassigning in all favorites keeps the editor open');
    assert.equal(await note.inputValue(),text,'Unassigning preserves the personal note');
    await select.selectOption('p_project1');
    await page.locator('#favoritesSearch').fill('');
    await page.locator('#projectFilter').selectOption('p_project1');
    await editor.locator('summary').click();
    await select.focus();await select.selectOption('p_project2');
    assert.equal(await select.count(),0,'An item moved out of the current project leaves the filtered list');
    assert(await page.locator('#projectFilter').evaluate(el=>document.activeElement===el),'Focus returns to the filter when the edited card leaves');
    await page.locator('#projectFilter').selectOption('');
    await page.reload({waitUntil:'domcontentloaded'});
    await editor.locator('summary').click();
    assert.equal(await select.inputValue(),'p_project2','Project selection persists after reload');
    assert.equal(await note.inputValue(),text,'Note persists after reload');
    const downloadPromise=page.waitForEvent('download');await page.locator('#projectExport').click();
    const download=await downloadPromise;
    const filename=path.join(out,`favorites-${viewport.width}-${colorScheme}.md`);
    await download.saveAs(filename);const exported=await fs.readFile(filename,'utf8');
    assert(exported.includes('项目：项目二')&&exported.includes('保留关键论据')&&exported.includes('下一步验证'),'Actual downloaded Markdown contains the saved project and note');
    assert(exported.includes(`https://example.com/article/${id}`),'Actual export preserves the original source URL');
    await select.selectOption('');
    await page.locator('#projectFilter').selectOption('unassigned');
    await editor.locator('summary').click();await select.focus();await select.selectOption('p_project1');
    assert.equal(await select.count(),0,'Assigning from unassigned removes only that filtered card');
    assert.equal(await page.locator(`[data-project-for="${other}"]`).count(),1,'Other unassigned content remains');
    assert(await page.locator('#projectFilter').evaluate(el=>document.activeElement===el));
    const saved=await page.evaluate(id=>({records:DataHotFavorites.readRecords(localStorage),entry:DataHotFavorites.readLibrary(localStorage).entries[id]}),id);
    assert.equal(saved.records.length,2);assert.equal(saved.entry.project_id,'p_project1');assert.equal(saved.entry.note,text);
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    await page.screenshot({path:path.join(out,`favorites-${viewport.width}-${colorScheme}.png`)});
    return {check:'favorite project edit keeps focus, notes, filters and real Markdown export',...viewport,colorScheme,status:'PASS'};
  } finally { await context.close(); }
}

// Shared-shell checks are separate from the suites exercising each module's
// actual reading, search, recommendation and saved-state journeys.
module.exports = async function(browser, base, out) {
  const result = {status:'RUNNING', loads:[], interactions:[]};
  const routes = ['index.html','hot.html','for-me.html','cases.html',
    'audio.html','favorites.html','agent.html','privacy.html'];
  const views = [{width:320,height:720},{width:390,height:844},
    {width:844,height:390},{width:1440,height:900},{width:1440,height:390}];
  const origin = new URL(base).origin;
  for (const colorScheme of ['light','dark']) for (const viewport of views) {
    const context = await browser.newContext({viewport,colorScheme,extraHTTPHeaders:{DNT:'1','Sec-GPC':'1'}});
    await context.addInitScript(() => localStorage.setItem('dh_analytics_optout_v1','1'));
    await context.route('**/*', route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror',error=>errors.push(error.message));
    try {
      for (const route of routes) {
        const response = await page.goto(new URL(route,base).href,{waitUntil:'domcontentloaded'});
        assert.equal(response.status(),200,route);
        const state = await page.evaluate(() => ({
          retiredLinks:[...document.links].filter(link => link.origin === location.origin &&
            /\/(?:weekly\/|topics\/|(?:topics|sources|weekly|daily)\.html$)/.test(link.pathname)).length,
          overflow:document.documentElement.scrollWidth>innerWidth+1,
          chrome:[...document.querySelectorAll('.sidebar,.logo,.more-sheet')].map(n=>n.textContent).join('\n'),
          sidebar:document.querySelector('.sfoot')?.textContent||'',
          main:document.querySelectorAll('main').length,
          h1:document.querySelectorAll('h1').length,
          footer:[...document.querySelectorAll('.site-footer a')].map(n=>n.getAttribute('href'))
        }));
        assert.equal(state.retiredLinks,0,`${route}: no links to retired pages`);
        assert(!state.overflow,`${route} ${viewport.width}x${viewport.height} ${colorScheme}: horizontal overflow`);
        assert(!/每\s*6\s*小时/.test(state.chrome),`${route}: schedule promise in reading chrome`);
        assert(!/GitHub|Bluesky|资讯分享/.test(state.sidebar),`${route}: operational footer in fixed navigation`);
        assert(state.footer.includes('privacy.html')&&state.footer.some(href=>href.startsWith('https://github.com/')),`${route}: public secondary routes remain discoverable`);
        if (route==='privacy.html') {
          assert.equal(state.main,1,`${route}: one main landmark`);
          assert.equal(state.h1,1,`${route}: one page headline`);
        }
        result.loads.push({route,...viewport,colorScheme,status:'PASS'});
      }
      await page.goto(new URL('index.html',base).href,{waitUntil:'networkidle'});
      const updated = page.locator('.content-updated').filter({visible:true});
      assert.equal(await updated.count(),1,'One visible content timestamp per viewport');
      assert(await updated.evaluate(el=>!el.closest('a,button,[role="link"],[tabindex]')&&
        !!el.querySelector('time[datetime]')&&el.textContent.includes('内容更新')), 'Read-only update time');
      await updated.scrollIntoViewIfNeeded();
      const readable = await updated.locator('time').evaluate(section => {
        const walker=document.createTreeWalker(section,NodeFilter.SHOW_TEXT), lines=[];
        while(walker.nextNode()) {
          const node=walker.currentNode;if(!node.textContent.trim())continue;
          const range=document.createRange();range.selectNodeContents(node);
          for(const r of range.getClientRects()) {
            if(r.width<1||r.height<1)continue;
            const x=(r.left+r.right)/2,y=(r.top+r.bottom)/2;
            const hit=document.elementFromPoint(x,y);
            lines.push({top:r.top,bottom:r.bottom,readable:!!hit&&section.contains(hit)});
          }
        }
        return lines;
      });
      assert(readable.length>=1&&readable.every(line=>line.readable),
        `Update timestamp must be unobscured: ${JSON.stringify(readable)}`);
      await page.screenshot({path:path.join(out,`${viewport.width}x${viewport.height}-${colorScheme}-updates.png`)});
      result.interactions.push({check:'readable content time without a retired link',...viewport,colorScheme});

      if (viewport.width===390 && colorScheme==='light') {
        for (const legacy of ['topics.html','topics/data-agent.html','sources.html#updates']) {
          await page.goto(new URL(legacy,base).href,{waitUntil:'commit'});
          await page.waitForURL(new URL('index.html',base).href,{waitUntil:'domcontentloaded'});
          await page.locator('#timeline .item h3 a').first().waitFor();
          result.interactions.push({check:'bookmark opens latest feed',legacy});
        }
      }
      if (viewport.width===1440 && viewport.height===390) {
        // Keep the keyboard/scroll stress test even with two fewer menu items.
        await page.setViewportSize({width:viewport.width,height:300});
        await page.goto(new URL('index.html',base).href,{waitUntil:'networkidle'});
        const sidebar = page.locator('.sidebar');
        await page.locator('.slogo a').focus();
        const links = await sidebar.locator('a.mi').count();
        for (let index=0;index<links;index++) {
          await page.keyboard.press('Tab');
          const focus = await page.evaluate(() => {
            const el=document.activeElement,r=el.getBoundingClientRect();
            return {inSidebar:!!el.closest('.sidebar'),top:r.top,bottom:r.bottom,
              hit:document.elementFromPoint((r.left+r.right)/2,(r.top+r.bottom)/2)?.closest('a')===el};
          });
          assert(focus.inSidebar&&focus.top>=0&&focus.bottom<=300&&focus.hit,
            'Every sidebar link stays visible and hit-testable during keyboard navigation');
        }
        assert((await sidebar.evaluate(el=>el.scrollTop))>0,'Keyboard focus scrolls short sidebar');
        await page.screenshot({path:path.join(out,`1440x300-${colorScheme}-sidebar-focus.png`)});
        await sidebar.evaluate(el=>{el.scrollTop=0;});
        const bodyBefore=await page.evaluate(()=>scrollY);
        await page.mouse.move(100,200);await page.mouse.wheel(0,400);
        await page.waitForFunction(()=>document.querySelector('.sidebar').scrollTop>0);
        assert.equal(await page.evaluate(()=>scrollY),bodyBefore,'Sidebar scroll does not move the reading surface');
        const sidebarBefore=await sidebar.evaluate(el=>el.scrollTop);
        await page.mouse.move(700,200);await page.mouse.wheel(0,400);
        await page.waitForFunction(y=>scrollY>y,bodyBefore);
        assert.equal(await sidebar.evaluate(el=>el.scrollTop),sidebarBefore,'Reading surface scroll does not move sidebar');
        result.interactions.push({check:'short desktop sidebar keyboard and independent native scrolling',colorScheme});
      }
      if (viewport.width===320) {
        // Advance wall-clock age only; keep native animation/navigation clocks.
        await context.addInitScript(()=>{const now=Date.now;Date.now=()=>now()+3*86400000;});
        await page.goto(new URL('index.html',base).href,{waitUntil:'networkidle'});
        const warning=page.locator('[data-content-freshness]').filter({visible:true});
        assert.equal(await warning.count(),1,'Stale-content warning remains visible');
        assert((await warning.innerText()).includes('天未更新'));
        assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Stale date must fit the narrow header');
        await page.screenshot({path:path.join(out,`320-${colorScheme}-stale-update.png`)});
        result.interactions.push({check:'stale-content warning remains readable at 320px',colorScheme});
      }
      assert.deepEqual(errors,[],'No browser runtime errors in shared-shell checks');
    } finally { await context.close(); }
  }
  for (const colorScheme of ['light','dark']) for (const viewport of [{width:320,height:720},{width:390,height:844},{width:1440,height:900}]) {
    result.interactions.push(await checkFavoriteEditing(browser,base,out,viewport,colorScheme));
  }
  result.status='PASS';
  await fs.writeFile(path.join(out,'shared-shell.json'),JSON.stringify(result,null,2));
  return result;
};

module.exports.checkFavoriteEditing=checkFavoriteEditing;
