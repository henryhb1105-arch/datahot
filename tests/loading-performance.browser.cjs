/* Run against a built local site served with HTTP caching, gzip, and audio Range support.
 * NODE_PATH=<playwright installation> node tests/loading-performance.browser.cjs
 * DATAHOT_TEST_BASE defaults to http://127.0.0.1:7204/; production is rejected.
 */
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const base = process.env.DATAHOT_TEST_BASE || 'http://127.0.0.1:7204/';
assert(['127.0.0.1', 'localhost'].includes(new URL(base).hostname));
(async () => {
  const browser = await chromium.launch({headless:true, executablePath:process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
  try {
    const context = await browser.newContext({viewport:{width:390,height:844}});
    await context.addInitScript(() => localStorage.setItem('dh_analytics_optout_v1','1'));
    const page = await context.newPage(), requests = [], errors = [];
    page.on('request', r => requests.push(r.url()));
    page.on('pageerror', e => errors.push(e.message));
    const home = base + 'index.html';
    const liteRequests = () => requests.filter(url => new URL(url).pathname.endsWith('/data/latest-lite.json'));
    await page.goto(home, {waitUntil:'domcontentloaded'});
    await page.goto(base + 'audio.html');
    assert.deepEqual(liteRequests(), [], 'Leaving the static list immediately must not race a data request');
    const detail = await page.locator('[data-audio-id] h2 a').first().getAttribute('href');
    assert.match(detail, /^e\/[a-f0-9]{12}\.html$/);
    const loadPageTwo = async () => {
      const before = liteRequests().length;
      await page.goto(home);
      assert.equal(await page.locator('#timeline .item').count(), 20);
      await page.waitForTimeout(1600); // Beyond both the old idle deadline and the 500 ms fallback.
      assert.equal(liteRequests().length, before, 'An idle first page must not request the index');
      const url = new URL(await page.locator('#homeDataConfig').getAttribute('data-lite-url'), home).href;
      await page.locator('#loadMore').click();
      await page.waitForFunction(() => document.querySelectorAll('#timeline .item').length === 40);
      await page.waitForFunction(url => performance.getEntriesByName(url).length === 1, url);
      return page.evaluate(url => performance.getEntriesByName(url)[0].toJSON(), url);
    };
    const first = await loadPageTwo();
    assert.match(first.name, /latest-lite\.json\?v=[a-f0-9]{12}$/);
    assert(first.transferSize > 0, 'cold data must be fetched');
    await page.locator('#q').fill('ClickHouse');
    await page.waitForFunction(() => location.search.includes('ClickHouse') && document.querySelectorAll('#timeline .item').length > 0);
    assert((await page.locator('#timeline').innerText()).includes('ClickHouse'));
    assert.deepEqual(liteRequests(), [first.name], 'Subsequent search reuses the loaded index');
    await page.goto(base + detail);
    const second = await loadPageTwo();
    assert.equal(second.name, first.name);
    assert.equal(second.transferSize, 0, 'same data version must come from browser cache');
    const next = first.name.replace(/v=[a-f0-9]+$/, 'v=000000000000');
    assert(await page.evaluate(async url => {
      const response = await fetch(url);
      await response.text();
      return response.ok;
    }, next));
    await page.waitForFunction(url => performance.getEntriesByName(url).length > 0, next);
    const changedVersionTransfer = await page.evaluate(url => performance.getEntriesByName(url).at(-1).transferSize, next);
    assert(changedVersionTransfer > 0, 'different data version must fetch independently');
    requests.length = 0;
    await page.goto(base + detail, {waitUntil:'networkidle'});
    assert.equal(requests.filter(u => u.endsWith('.mp3')).length, 0, 'no audio before playback');
    await page.locator('[data-tts-open]').click();
    await page.waitForFunction(() => {const a=document.querySelector('audio');return !a.paused && a.currentTime > 0;});
    assert(requests.some(u => u.endsWith('.mp3')), 'playback must load audio');
    await page.locator('[data-tts-toggle]').click();
    assert(await page.locator('audio').evaluate(a => a.paused));
    await page.waitForFunction(() => Number.isFinite(document.querySelector('audio').duration));
    await page.locator('[data-tts-progress]').evaluate(e => {e.value='10';e.dispatchEvent(new Event('input'));});
    await page.waitForFunction(() => document.querySelector('audio').currentTime >= 9);
    await page.goto(base + 'cases.html', {waitUntil:'networkidle'});
    const images = page.locator('.case-card-media img');
    const expectedCases = require('../pipeline/product_cases.json').cases.length +
      require('../pipeline/design_studies.json').studies.filter(study => !study.event_id).length;
    assert(expectedCases > 0);
    assert.equal(await images.count(), expectedCases);
    assert.equal(await page.locator('.case-card').count(), expectedCases);
    assert.equal(await images.first().getAttribute('loading'), 'eager');
    assert.equal(await images.first().getAttribute('fetchpriority'), 'high');
    for (const width of [390,1440]) {
      await page.setViewportSize({width,height:900});
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      const image = images.first();
      await image.evaluate(i => i.decode());
      assert((await image.evaluate(i => i.currentSrc)).includes('/derived-media/'));
    }
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({status:'PASS',detail,expectedCases,coldDataBytes:first.transferSize,warmDataBytes:second.transferSize,changedVersionTransfer,
      checks:['quick exit and idle: no index','20/40 item pagination','search','versioned data cache','audio on-demand/play/pause/seek','all responsive cases','mobile/desktop overflow','no page errors']},null,2));
  } finally {await browser.close();}
})().catch(e => {console.error(e);process.exitCode=1;});
