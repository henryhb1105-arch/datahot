'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');

// Isolated browser state: exercise real links without modifying another suite's
// reading profile or saved items. No production API writes or analytics.
module.exports = async function(parentContext, base, out, width) {
  const context = await parentContext.browser().newContext({viewport:{width,height:844}, extraHTTPHeaders:{DNT:'1'}, reducedMotion:'reduce'});
  const origin = new URL(base).origin;
  await context.route('**/*', route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
  await context.addInitScript(() => localStorage.setItem('dh_analytics_optout_v1','1'));
  const page = await context.newPage(), errors = [], checks = [];
  page.on('pageerror', error => errors.push(error.message));
  async function enter(source, selector, index = 0) {
    await page.goto(new URL(source,base).href, {waitUntil:'networkidle'});
    const link = page.locator(selector).nth(index);
    await link.waitFor();
    await link.scrollIntoViewIfNeeded();
    const sourceUrl = page.url(), scroll = await page.evaluate(() => scrollY);
    await link.click();
    await page.waitForURL(/\/e\/[^/]+\.html$/);
    await page.locator('[data-smart-back]').waitFor();
    return {sourceUrl,scroll};
  }
  async function jumpAndRevisitHash() {
    const jump = page.locator('.jump-to-body');
    await jump.focus();
    assert((await jump.boundingBox()).height >= 44, 'Keyboard focus reveals the body shortcut');
    await jump.press('Enter');
    await page.waitForURL(/#articleBodyTitle$/);
    let hash = '#articleBodyTitle';
    const toc = page.locator(width<1200?'.article-toc-mobile [data-toc-link]':'.article-toc-rail [data-toc-link]').first();
    if (await toc.count()) {
      if (width<1200) await page.locator('.article-toc-mobile>summary').click();
      hash = new URL(await toc.getAttribute('href'),page.url()).hash;
      await toc.click();
      await page.waitForURL(url=>url.hash===hash);
    }
    await page.goBack();
    assert.notEqual(new URL(page.url()).hash,hash,'Browser back traverses the article hash');
    await page.goForward();
    assert.equal(new URL(page.url()).hash,hash);
  }
  async function returnTo(source, selector = '[data-smart-back]', restoreScroll = false) {
    await page.locator(selector).filter({visible:true}).first().click();
    await page.waitForURL(source.sourceUrl, {waitUntil:'domcontentloaded'});
    assert.equal(page.url(),source.sourceUrl);
    if (restoreScroll) await page.waitForFunction(y => Math.abs(scrollY-y)<80, source.scroll);
  }
  try {
    const ranked = await enter('hot.html','.rank-story h3 a',2);
    await returnTo(ranked,'[data-smart-back]',true);
    checks.push('ranking returns with native scroll restoration');

    const hotHash = await enter('hot.html','.rank-story h3 a');
    const source = page.locator('.meta-source-link');
    if (await source.count()) {
      assert(await source.locator('h1').isVisible());
      assert(await source.locator('.meta-source-text').isVisible());
      assert.match(await source.getAttribute('href'), /^https?:\/\//);
      assert.equal(await source.getAttribute('target'), '_blank');
      assert.equal(await source.getAttribute('rel'), 'noopener noreferrer');
      assert.equal(await page.locator('.meta a').count(), 1, 'Only one publisher tab stop');
      await source.focus();
      await page.keyboard.press('Tab');
      assert(await page.locator('.jump-to-body').evaluate(el => document.activeElement === el));
    }
    await jumpAndRevisitHash();
    await returnTo(hotHash);
    checks.push('ranking returns across hash back and forward');

    const personal = await enter('for-me.html','.fm-signal-title');
    await returnTo(personal);
    checks.push('personal feed returns to its own context');

    await page.goto(base+'hot.html',{waitUntil:'networkidle'});
    const savedCard = page.locator('.rank-story .item').first();
    const eventId = await savedCard.getAttribute('data-event-id');
    await savedCard.locator('[data-fav]').click();
    const favorites = await enter('favorites.html','.favorite-card-main');
    await returnTo(favorites);
    assert.equal(await page.locator('.favorite-card[data-event-id="'+eventId+'"]').count(),1);
    await page.locator('.favorite-card[data-event-id="'+eventId+'"] [data-fav]').click();
    checks.push('saved article returns to favorites without changing its record');

    const data = await (await context.request.get(base+'data/latest-lite.json')).json();
    const event = data.events.find(item => item.event_id === eventId);
    assert(event);
    const search = 'index.html?q='+encodeURIComponent(event.zh_title)+'&category='+encodeURIComponent(event.category);
    const filtered = await enter(search,'#timeline .item h3 a');
    await jumpAndRevisitHash();
    await returnTo(filtered);
    checks.push('filtered home survives hash back and forward with query and category');

    const latest = await enter(search,'#timeline .item h3 a');
    await jumpAndRevisitHash();
    await returnTo(latest,width<1200?'.tabbar [data-home-top]':'.sidebar .mi[data-smart-home-return]');
    checks.push('latest home intent crosses article hashes');

    await enter('hot.html','.rank-story h3 a');
    await jumpAndRevisitHash();
    await page.locator(width<1200?'.tabbar [data-home-top]':'.sidebar .mi[data-smart-home-return]').click();
    await page.waitForURL(base+'index.html');
    checks.push('latest from ranking opens home instead of ranking');

    await page.goto(base+'hot.html',{waitUntil:'networkidle'});
    const [newTab] = await Promise.all([
      context.waitForEvent('page'),
      page.locator('.rank-story h3 a').first().click({button:'middle'})
    ]);
    await newTab.locator('.jump-to-body').press('Enter');
    await newTab.waitForURL(/#articleBodyTitle$/);
    await newTab.locator('[data-smart-back]').click();
    await newTab.waitForURL(base+'hot.html',{timeout:10000});
    await newTab.close();
    checks.push('new tab with fragment history falls back to its verified ranking');

    const direct = await context.newPage();
    await direct.goto(base+'e/'+eventId+'.html',{waitUntil:'networkidle'});
    assert.equal(await direct.evaluate(()=>document.referrer),'');
    await direct.locator('[data-smart-back]').click();
    await direct.waitForURL(base+'index.html');
    await direct.close();
    checks.push('direct detail without a source retains the static home fallback');

    await page.screenshot({path:path.join(out,width+'-reading-return.png')});
    assert.deepEqual(errors,[]);
    const result = {width,status:'PASS',checks,errors};
    await fs.writeFile(path.join(out,width+'-reading-return.json'),JSON.stringify(result,null,2));
    return result;
  } finally { await context.close(); }
};
