'use strict';

const assert = require('node:assert/strict');

async function holdScript(page, script, exercise) {
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const delay = async route => {
    await gate;
    // Going back while loading can already have canceled this request.
    if (!route.request().failure()) await route.fallback();
  };
  await page.context().route(script, delay, {times:1});
  try {
    await exercise(script);
  } finally {
    release();
  }
}

// Exercise real media, not just the changing transport label. Play, read,
// navigate, and continue from both standalone starting points.
module.exports = async function checkListening(page, base) {
  const errors = [];
  const observe = e => errors.push(e.message);
  page.on('pageerror', observe);
  const frame = page.frameLocator('#listeningPage');
  const audio = page.locator('audio');
  const ids = () => page.locator('.audio-row').evaluateAll(rows => rows.map(row => row.dataset.audioId));
  async function playingAfter(t, path) {
    await page.waitForFunction(([seconds, path]) => {
      const media = document.querySelector('audio');
      return !media.paused && media.currentTime > seconds && media.currentSrc.endsWith(path);
    }, [t, path]);
  }
  await page.goto(base + 'audio.html');
  const catalog = JSON.parse(await page.locator('#audioCatalog').textContent());
  const week = (await page.locator('#audioHome').getAttribute('data-week')).split(',').filter(Boolean);
  if (week.length) {
    await page.locator('#audioWeek').click();
    assert.deepEqual(await ids(), week);
    assert.equal(new URL(page.url()).searchParams.get('list'), 'week');
    await page.locator('#audioResetSelection').click();
  }
  const sample = catalog.find(t => t.category === 'business' && t.scenes.length);
  if (sample) {
    await page.locator('[data-audio-category="business"]').click();
    const scene = sample.scenes[0];
    await page.locator('[data-scene="' + scene + '"]').click();
    assert.deepEqual(await ids(), catalog.filter(t => t.category === 'business' && t.scenes.includes(scene)).slice(0,20).map(t => t.id));
    await page.locator('#audioResetSelection').click();
    await page.locator('[data-audio-category="all"]').click();
  }
  if (catalog.filter(t => !t.preview).length < 2) return;
  await page.locator('#audioDaily').click();
  const daily = await ids();
  assert(daily.length >= 1 && daily.length <= 3);
  const start = catalog.find(t => t.id === daily[0]);
  assert(start && !start.preview);
  await page.locator('#audioPlaySelection').click();
  await playingAfter(.15, start.audio);
  const t0 = await audio.evaluate(a => {
    window.originalAudio = a;
    a.addEventListener('loadstart', () => {window.reloaded = true;});
    return a.currentTime;
  });
  await page.locator('.audio-row h2 a').first().click();
  await frame.locator('html.listening-child [data-smart-back]').waitFor();
  assert.equal(page.url(), base + start.href);
  await playingAfter(t0 + .2, start.audio);
  assert(await audio.evaluate(a => a === window.originalAudio && !window.reloaded));
  assert(await frame.locator('.tabbar').isHidden(), 'Only one navigation bar');
  assert(await frame.locator('audio').evaluate(a => a.paused && !a.currentSrc), 'No duplicate audio');
  await frame.locator('[data-smart-back]').click();
  await page.locator('#audioPlaySelection').waitFor();
  assert.deepEqual(await ids(), daily);
  await page.locator('.tabbar a[href="favorites.html"]').click();
  await frame.locator('html.listening-child body').waitFor();
  await page.waitForURL(base + 'favorites.html');
  await page.goBack();
  await page.locator('#audioPlaySelection').waitFor();
  await playingAfter(t0 + .3, start.audio);
  assert(await audio.evaluate(a => a === window.originalAudio && !window.reloaded));

  // Hold the real deferred script until the article markup is present. The
  // standalone Back link and second tab bar must never become interactive.
  const listURL = page.url();
  await holdScript(page, /\/detail\.js(?:\?|$)/, async detailScript => {
    const [held] = await Promise.all([
      page.waitForRequest(detailScript),
      page.locator('.audio-row h2 a').first().click()
    ]);
    await frame.locator('[data-smart-back]').waitFor({state:'attached'});
    assert(await page.locator('#listeningPage').isHidden(), 'Never expose the standalone page before routing is ready');
    assert(await page.locator('.tabbar').isVisible());
    if (daily.length > 1) {
      await page.locator('#audioNext').click();
      await playingAfter(.1, catalog.find(t => t.id === daily[1]).audio);
    }
    await Promise.all([
      page.waitForEvent('requestfailed', request => request === held),
      page.locator('.listening-back').click()
    ]);
    await page.locator('#audioPlaySelection').waitFor();
    assert.equal(page.url(), listURL);
  });
  await page.goForward();
  await frame.locator('html.listening-child [data-smart-back]').waitFor();
  assert.equal(page.url(), base + start.href);
  assert(await frame.locator('.tabbar').isHidden());
  assert.equal(await frame.locator('[data-tts-open]').getAttribute('aria-label'), daily.length > 1 ? '朗读' : '暂停');
  await frame.locator('[data-smart-back]').click();
  await page.locator('#audioPlaySelection').waitFor();
  assert.equal(page.url(), listURL);
  assert.deepEqual(await ids(), daily);
  await playingAfter(.2, catalog.find(t => t.id === (daily[1] || daily[0])).audio);
  await page.locator('#audioToggle').click();

  // A reader starting from a deep link also has one active media element.
  // The first visible tap must work even while the rest of the page waits.
  await holdScript(page, /\/detail\.js(?:\?|$)/, async script => {
    await Promise.all([
      page.waitForRequest(script),
      page.goto(base + catalog[0].href, {waitUntil:'commit'})
    ]);
    await page.locator('[data-tts-open]').click();
    await playingAfter(.1, catalog[0].audio);
    assert.equal(await page.evaluate(() => document.readyState), 'interactive');
  });
  await page.waitForLoadState('domcontentloaded');
  await page.locator('.tabbar a[href$="audio.html"]').click();
  await frame.locator('html.listening-child #audioDaily').waitFor();
  await playingAfter(.2, catalog[0].audio);
  assert(await frame.locator('audio').evaluate(a => a.paused && !a.currentSrc));
  const next = await frame.locator('.audio-row').nth(1).getAttribute('data-audio-id');
  await page.locator('.story-next').click();
  await playingAfter(.1, catalog.find(t => t.id === next).audio);
  await page.locator('.story-toggle').click();
  assert(await audio.evaluate(a => a.paused));
  assert.match(await page.locator('.story-transport span').textContent(), /\d+:\d{2} \/ \d+:\d{2}/);
  assert.deepEqual(errors, []);
  page.off('pageerror', observe);
};

// Opening an article before pressing Play creates a different document.
// Return should reconstitute the originating view without a second player.
module.exports.checkOrigin = async function checkOrigin(page, base, width) {
  const frame = page.frameLocator('#listeningPage');
  const errors = [];
  const observe = e => errors.push(e.message);
  page.on('pageerror', observe);
  await page.goto(base + 'audio.html');
  const catalog = JSON.parse(await page.locator('#audioCatalog').textContent());
  const business = catalog.filter(track => track.category === 'business');
  // Playback can reflow a title within its row. The audio list restores the row itself.
  const anchorTop = (link, row) => (row ? link.closest(row) : link).getBoundingClientRect().top;
  async function open(link, row) {
    await link.evaluate(el => el.scrollIntoView({block:'center',behavior:'instant'}));
    const top = await link.evaluate(anchorTop, row);
    const url = page.url();
    const historySize = await page.evaluate(() => history.length);
    await link.click();
    await page.locator('[data-tts-open]').click();
    await page.waitForFunction(() => {
      const a = document.querySelector('[data-tts-audio]');
      return a && !a.paused && a.currentTime > .1;
    });
    assert.equal(await page.evaluate(() => history.length), historySize + 1, 'Play never traps browser Back');
    return {top, url, row};
  }
  async function siteBack(origin, selector) {
    const start = await page.locator('audio').evaluate(a => a.currentTime);
    // Let the list finish rendering before releasing the last deferred script.
    // On a slow connection, hidden frames can run layout callbacks at width 0.
    await holdScript(page, /\/navigation\.js(?:\?|$)/, async script => {
      await Promise.all([
        page.waitForRequest(script),
        page.locator('[data-smart-back]').click()
      ]);
      await page.waitForURL(origin.url);
      await page.waitForFunction(selector => {
        const reader = document.querySelector('#listeningPage');
        return Boolean(reader?.contentWindow?.DataHotCaptureView && reader.contentDocument.querySelector(selector));
      }, selector);
      await page.waitForTimeout(500);
      assert(await page.locator('#listeningPage').isHidden());
    });
    await frame.locator('html.listening-child ' + selector).waitFor();
    await page.waitForFunction(([selector,row,top,start]) => {
      const a = document.querySelector('[data-tts-audio]');
      const link = document.querySelector('#listeningPage')?.contentDocument?.querySelector(selector);
      const anchor = row ? link?.closest(row) : link;
      return a && !a.paused && a.currentTime > start + .15 && anchor &&
        Math.abs(anchor.getBoundingClientRect().top - top) <= 5;
    }, [selector, origin.row, origin.top, start]);
    // Recheck after card transitions, not just the first matching frame.
    await page.waitForTimeout(200);
    const finalTop = await frame.locator(selector).evaluate(anchorTop, origin.row);
    assert(Math.abs(finalTop - origin.top) <= 5, 'Returned row must remain at its original position');
  }
  const first = business.find(track => track.scenes.length);
  if (first) {
    await page.locator('[data-audio-category="business"]').click();
    const scene = '[data-scene="' + first.scenes[0] + '"]';
    await page.locator(scene).click();
    if (width === 390) await page.locator('#audioSearchToggle').click();
    const term = first.title.slice(0,2);
    await page.locator('#audioSearch').fill(term);
    const id = await page.locator('.audio-row').first().getAttribute('data-audio-id');
    const row = '.audio-row[data-audio-id="' + id + '"]';
    const selector = row + ' h2 a';
    const origin = await open(page.locator(selector), row);
    await siteBack(origin, selector);
    assert.equal(await frame.locator(scene).getAttribute('aria-pressed'), 'true');
    assert.equal(await frame.locator('#audioSearch').inputValue(), term);
  }
  const order = (await (await page.context().request.get(base+'data/latest-lite.json')).json()).home_event_ids;
  const match = order.slice(23,37).find(id => catalog.some(t => t.id === id));
  if (match) {
    await page.goto(base + 'index.html');
    await page.locator('#loadMore').click();
    const selector = '.item[data-event-id="' + match + '"] h3 a';
    const origin = await open(page.locator(selector));
    await siteBack(origin, selector);
    assert.equal(await frame.locator('#timeline .item').count(), Math.min(order.length,40));
  }
  if (business.length > 1) {
    await page.goto(base + 'audio.html');
    await page.locator('[data-audio-category="business"]').click();
    const views = await page.locator('.audio-row').count();
    const chosen = business[Math.min(14,Math.floor(views * .7))];
    const row = '.audio-row[data-audio-id="' + chosen.id + '"]';
    const selector = row + ' h2 a';
    const origin = await open(page.locator(selector), row);
    await siteBack(origin, selector);
    assert.equal(await frame.locator('.audio-row').count(), views);
    assert.equal(await frame.locator('[data-audio-category="business"]').getAttribute('aria-pressed'), 'true');
    assert(await frame.locator('audio').evaluate(a => a.paused && !a.currentSrc));
    if (width !== 390) {
      await page.goto(base + 'audio.html');
      await page.locator('[data-audio-category="business"]').click();
      await open(page.locator(selector), row);
      const position = Math.min(20, Math.floor(chosen.duration / 2));
      await page.locator('[data-tts-progress]').fill(String(position));
      await page.goBack();
      await page.locator(selector).waitFor();
      assert.equal(await page.locator('.audio-row').count(), views);
      assert(await page.locator('#audioElement').evaluate(a => a.paused), 'Cross-document Back never autoplays');
      assert(Math.abs(Number(await page.locator('#audioProgress').inputValue()) - position) < 3);
      await page.locator('#audioToggle').click();
      await page.waitForFunction(t => document.querySelector('audio').currentTime > t, position);
      await page.locator('#audioToggle').click();
    }
  }
  assert.deepEqual(errors, []);
  page.off('pageerror', observe);
};
