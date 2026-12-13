'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');

// Exercise the reported long article with actual TOC clicks and wheel scrolling.
// Document coordinates catch a notice that follows the viewport even when a
// screenshot happens to miss the moment it covers a heading.
module.exports = async function(browser, base, out, widths = [390, 320, 1440]) {
  await fs.mkdir(out, {recursive:true});
  const origin = new URL(base).origin, results = [];
  for (const width of widths) for (const colorScheme of ['light', 'dark']) {
    const context = await browser.newContext({viewport:{width,height:844}, colorScheme,
      reducedMotion:'reduce', extraHTTPHeaders:{DNT:'1'}});
    await context.route('**/*', route => new URL(route.request().url()).origin === origin
      ? route.continue() : route.abort());
    await context.addInitScript(() => localStorage.setItem('dh_analytics_optout_v1', '1'));
    const page = await context.newPage(), errors = [], samples = [];
    const prefix = `${width}-${colorScheme}-article-layout`;
    page.on('pageerror', error => errors.push(error.message));
    async function sample(label, target) {
      const state = await page.evaluate(({label,target}) => {
        const rect = el => {
          if (!el) return null;
          const r = el.getBoundingClientRect();
          return {x:r.x,y:r.y,width:r.width,height:r.height,top:r.top,bottom:r.bottom,left:r.left,right:r.right};
        };
        return {label,url:location.href,scrollY,
          notes:Array.from(document.querySelectorAll('.article-review-note')).map(el => ({
            rect:rect(el),documentY:el.getBoundingClientRect().top+scrollY,
            position:getComputedStyle(el).position})),
          heading:rect(document.getElementById(target)),
          body:rect(document.querySelector('.fulltext')),
          rail:rect(document.querySelector('.article-toc-rail')),
          header:rect(document.querySelector('.detail-context')),
          horizontalOverflow:document.documentElement.scrollWidth>innerWidth+1};
      }, {label,target});
      samples.push(state);
      return state;
    }
    try {
      // The previous fixture was a long verified RSS fallback. It no longer
      // shows a false completeness notice. This article still has a real gap
      // and a sixth section, so the notice stays in document flow.
      await page.goto(new URL('e/16934756bbd8.html',base).href, {waitUntil:'networkidle'});
      await page.evaluate(() => document.fonts.ready);
      assert(await page.locator('.article-review-note').count(), 'Keep the reported content-status notice');
      const initial = await sample('before-scroll', 'article-section-6');
      assert(initial.heading, 'Keep the reported long-article fixture and its sixth section');
      const toc = width<1200 ? '.article-toc-mobile' : '.article-toc-rail';
      for (const target of ['article-section-6', 'article-section-1', 'article-section-3']) {
        if (width<1200 && !await page.locator(toc).evaluate(el=>el.open)) {
          await page.locator(toc+'>summary').click();
        }
        await page.locator(`${toc} [data-toc-target="${target}"]`).click();
        await page.waitForURL(url=>url.hash==='#'+target);
        await page.waitForTimeout(200);
        const jumped = await sample(target+'-200ms', target);
        await page.screenshot({path:path.join(out,`${prefix}-${target}.png`)});
        function assertReadingClear(state) {
          assert(!state.horizontalOverflow, 'Reading must fit the viewport');
          state.notes.forEach((note,index) => {
            assert(Math.abs(note.documentY-initial.notes[index].documentY)<2,
              `${width}/${colorScheme}/${state.label}: status notice moved with the viewport`);
            assert(note.rect.bottom<=0, `${state.label}: status notice must have scrolled above the article`);
          });
          if (width>=1200) {
            assert(state.rail.height>0 && state.rail.top>=0 && state.rail.top<120,
              'Desktop TOC remains visible in its sticky rail');
            assert(state.rail.left>=state.body.right-1, 'Desktop TOC must not cover article text');
          }
        }
        assert(jumped.heading.top>=jumped.header.bottom-1 && jumped.heading.top<400,
          'TOC jump must reveal the selected heading below the reading toolbar');
        assertReadingClear(jumped);
        if (target==='article-section-6') {
          for (const [delay,label] of [[800,'1000ms'],[1000,'2000ms']]) {
            await page.waitForTimeout(delay);
            assertReadingClear(await sample(target+'-'+label,target));
          }
        }
        for (let step=1;step<=4;step++) {
          const before = await page.evaluate(()=>scrollY);
          await page.mouse.move(width<1200 ? width/2 : jumped.body.left+100, 500);
          await page.mouse.wheel(0,200);
          await page.waitForFunction(y=>scrollY>y+50,before);
          await page.waitForTimeout(100);
          assertReadingClear(await sample(`${target}-wheel-${step}`,target));
        }
        await page.screenshot({path:path.join(out,`${prefix}-${target}-scrolled.png`)});
      }
      assert.deepEqual(errors,[]);
      results.push({width,colorScheme,status:'PASS',samples,errors});
    } catch(error) {
      await page.screenshot({path:path.join(out,`${prefix}-failure.png`)});
      await fs.writeFile(path.join(out,`${prefix}.json`),JSON.stringify({width,colorScheme,status:'FAIL',error:error.message,samples,errors},null,2));
      throw error;
    } finally {
      const result = results.find(x=>x.width===width && x.colorScheme===colorScheme);
      if (result) await fs.writeFile(path.join(out,`${prefix}.json`),JSON.stringify(result,null,2));
      await context.close();
    }
  }
  return {status:'PASS',cases:results.map(({width,colorScheme,status})=>({width,colorScheme,status})),
    checks:['real TOC jumps across three sections','notice remains in document flow',
      'continuous wheel scrolling','200ms/1s/2s geometry','desktop TOC remains visible outside the text','no horizontal overflow']};
};
