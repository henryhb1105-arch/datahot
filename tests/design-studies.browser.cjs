/* Against a freshly built, local preview only. The browser profile is disposable.
 * DATAHOT_TEST_BASE=http://127.0.0.1:7204/ NODE_PATH=<playwright runtime> node tests/design-studies.browser.cjs [local-cdp-url]
 * Set DATAHOT_ARTIFACT_DIR to retain the mobile, desktop and dark screenshots.
 */
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const manifest = require('../pipeline/design_studies.json');
const cases = require('../pipeline/product_cases.json').cases;
const base = new URL(process.env.DATAHOT_TEST_BASE || 'http://127.0.0.1:7204/');
const cdp = process.argv[2];
const artifacts = process.env.DATAHOT_ARTIFACT_DIR;
assert(['localhost', '127.0.0.1'].includes(base.hostname) && base.protocol === 'http:' &&
  !base.username && !base.password && base.href === base.origin + '/', 'Use an HTTP loopback preview root');
if (cdp) {
  const endpoint = new URL(cdp);
  assert.equal(endpoint.protocol, 'ws:');
  assert.equal(endpoint.hostname, '127.0.0.1');
  assert(endpoint.port && !endpoint.username && !endpoint.password, 'Use local Chromium CDP only');
}

const upgraded = new Set(manifest.studies.map(s => s.event_id));
const references = cases.filter(c => !upgraded.has(c.event_id));
const expected = references.length + manifest.studies.length;
const fleet = 'cases/case-80834225a78b.html';
const notebook = 'cases/case-29e0b8236c7e.html';

async function run(browser) {
  const context = await browser.newContext({
    viewport: {width:390, height:844}, colorScheme:'light', serviceWorkers:'block'
  });
  context.setDefaultTimeout(6000);
  await context.addInitScript(() => localStorage.setItem('dh_analytics_optout_v1', '1'));
  const errors = [], external = [], broken = [], unversioned = [];
  context.on('request', request => {
    const url = new URL(request.url());
    if (/\/(?:cases\.js|design-studies\.js|case-library\.css|case-categories\.webp)$/.test(url.pathname)
      && !/^\?v=[a-f0-9]{12}$/.test(url.search)) unversioned.push(url.href);
  });
  context.on('response', r => { if (r.status() >= 400) broken.push(r.url() + ' ' + r.status()); });
  await context.route('**/*', route => {
    const url = route.request().url();
    if (new URL(url).origin === base.origin) return route.continue();
    external.push(url);
    return route.abort();
  });
  const page = await context.newPage();
  page.on('pageerror', e => errors.push(e.message));
  const open = async target => {
    const response = await page.goto(new URL(target, base).href);
    if (response) assert(response.ok(), target + ' HTTP ' + response.status());
  };
  const follow = async (link, target) => {
    await Promise.all([page.waitForURL(new URL(target, base).href), link.click()]);
  };
  const noOverflow = async () => assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), page.url() + ' overflow');
  const imageReady = async locator => {
    await locator.scrollIntoViewIfNeeded();
    await locator.evaluate(img => img.decode());
    assert(await locator.evaluate(img => img.naturalWidth > 0));
  };
  const screenshot = async name => {
    if (!artifacts) return;
    await fs.mkdir(artifacts, {recursive:true});
    await page.screenshot({path:path.join(artifacts, 'datahot-' + name + '.png')});
  };
  const names = () => page.locator('.piece:visible .meta span:first-child').allTextContents();
  const active = page.locator('[data-study-step]:not([hidden])');
  const dialog = page.locator('[data-image-dialog]');
  const step = async number => {
    const button = page.locator('.thumb[data-step-select="' + number + '"]');
    await button.click();
    assert.equal(await active.count(), 1);
    assert.equal(await active.getAttribute('id'), 'step-' + number);
    assert.equal(await button.getAttribute('aria-pressed'), 'true');
    assert.equal(await page.locator('.thumb[aria-pressed=true]').count(), 1);
    assert.equal(new URL(page.url()).hash, '#step-' + number);
    assert((await page.locator('[data-step-status]').textContent()).includes(await active.locator('.steps-copy h3').textContent()));
    await imageReady(active.locator('.bigview img'));
    await noOverflow();
  };
  const favoriteRoundTrip = async target => {
    const save = page.locator('.case-view [data-fav]');
    assert.equal(await save.getAttribute('aria-pressed'), 'false');
    await save.click();
    assert.equal(await save.getAttribute('aria-pressed'), 'true');
    await open('favorites.html');
    await follow(page.locator('a[href="' + target + '"]').first(), target);
    assert.equal(await save.getAttribute('aria-pressed'), 'true');
    await save.click();
    assert.equal(await save.getAttribute('aria-pressed'), 'false');
  };

  await open('cases.html');
  assert.equal(await page.locator('.case-card').count(), expected);
  await noOverflow();
  assert.deepEqual(await names(), ['Dashtera', 'ThoughtSpot', 'Hex Threads']);
  assert.deepEqual(await page.locator('.category small').allTextContents(), ['10 个案例', '5 个案例', '2 个案例', '4 个案例']);
  const lead = page.locator('.headline');
  assert((await lead.boundingBox()).y < 380, 'the lead case must be on the first screen');
  assert.equal(await lead.getAttribute('href'), 'cases/case-83357b7d65a2.html');
  await imageReady(lead.locator('.sheet img'));
  await imageReady(lead.locator('.autosheet img'));
  await screenshot('cases-mobile');

  await page.locator('.icon-search').click();
  const query = page.locator('[data-case-search]');
  for (const [keyword, product] of [['修改 SQL','Metabase Metabot'], ['结果不对','Wren GenBI Classic'], ['指标口径','Aloudata']]) {
    await query.fill(keyword);
    assert((await names()).includes(product), keyword + ' should find ' + product);
  }
  await query.fill('no-such-case-204');
  assert(await page.locator('[data-case-empty]').isVisible());
  await page.locator('[data-case-reset]').click();
  assert(await lead.isVisible());
  for (const [slug, count] of [['agent',10], ['platform',5], ['bi',2], ['business',4]]) {
    await follow(page.locator('[data-category-link="' + slug + '"]'), 'cases.html?category=' + slug);
    assert.equal((await names()).length, count);
    await noOverflow();
    if (slug !== 'business') await follow(page.locator('.bread .back'), 'cases.html');
  }
  assert.deepEqual(await names(), ['Dashtera', 'SCOUT', 'Amazon QuickSight', 'Trackunit IrisX']);
  assert.deepEqual(await page.locator('.chooser button:visible').allTextContents(), ['全部','运营管理','财务管理','设备管理']);
  await screenshot('business-mobile');
  await page.locator('[data-tag="运营管理"]').click();
  assert.deepEqual(await names(), ['Dashtera', 'SCOUT']);
  const businessUrl = page.url();
  const dashtera = page.locator('.piece.id8');
  await dashtera.locator('[data-fav]').click();
  await follow(dashtera.locator('.case-card-title'), fleet);
  assert.equal(await page.locator('.case-view [data-fav]').getAttribute('aria-pressed'), 'true');
  await page.locator('.case-view [data-fav]').click();
  assert.deepEqual(await page.locator('[data-step-nav] .thumb').evaluateAll(buttons => buttons.map(b => Number(b.dataset.stepSelect))), [1, 11, 9, 12]);
  await screenshot('fleet-mobile');
  for (const n of [1, 11, 9, 12]) await step(n);
  await page.locator('[data-originals] summary').click();
  await step(2);
  await follow(page.locator('[data-case-back]'), businessUrl);
  assert.deepEqual(await names(), ['Dashtera', 'SCOUT']);
  assert.equal(await dashtera.locator('[data-fav]').getAttribute('aria-pressed'), 'false');
  await page.locator('[data-tag="财务管理"]').click();
  assert.deepEqual(await names(), ['Amazon QuickSight']);
  await page.locator('[data-tag="设备管理"]').click();
  assert.deepEqual(await names(), ['Trackunit IrisX']);
  await open(fleet + '#step-2');
  assert.equal(await active.getAttribute('id'), 'step-2');
  assert(await page.locator('[data-originals]').evaluate(el => el.open));
  await follow(page.locator('[data-case-back]'), 'cases.html?category=business');
  await follow(page.locator('.bread .back'), 'cases.html');
  await follow(page.locator('.sh a'), 'cases.html?category=all');
  assert.equal((await names()).length, expected);
  const cardImage = page.locator('.case-card [data-case-image]').first();
  await imageReady(page.locator('.case-card-media img').first());
  await cardImage.click();
  assert(await dialog.evaluate(d => d.open));
  await dialog.locator('[data-image-next]').click();
  assert.equal(await dialog.locator('[data-image-count]').innerText(), '2 / ' + expected);
  await dialog.locator('[data-image-zoom]').click();
  assert.equal(await dialog.locator('[data-image-zoom]').getAttribute('aria-pressed'), 'true');
  await page.keyboard.press('Escape');
  assert(!await dialog.evaluate(d => d.open));
  assert(await cardImage.evaluate(el => document.activeElement === el));
  for (const [kind, value] of [['product','数据平台'], ['task','管任务']]) {
    await page.locator('[data-case-more-filters] summary').click();
    await page.locator('[data-case-filter-kind="' + kind + '"][data-case-filter-value="' + value + '"]').click();
  }
  assert.deepEqual(await names(), ['Snowflake Notebooks','Snowflake Openflow']);
  await open('cases.html?question=' + encodeURIComponent('结果表达'));
  assert((await names()).length < expected && (await names()).length >= 3);
  await page.locator('.icon-search').click();
  await query.fill('no-such-case-204');
  assert.equal((await names()).length, 0);
  await page.locator('.cases-reset').click();
  assert.equal((await names()).length, expected);
  const middle = page.locator('.piece .case-card-title').nth(12);
  await middle.scrollIntoViewIfNeeded();
  const scrollY = await page.evaluate(() => window.scrollY);
  const allUrl = page.url();
  await follow(middle, await middle.getAttribute('href'));
  await follow(page.locator('[data-case-back]'), allUrl);
  await page.waitForFunction(y => Math.abs(scrollY - y) <= 3, scrollY);

  assert.equal(references.length, 15);
  for (const reference of references) {
    await open('cases/case-' + reference.event_id + '.html');
    await noOverflow();
    assert((await active.locator('.bigview').boundingBox()).y < 600, reference.product + ' first-screen image');
    await imageReady(active.locator('.bigview img'));
    assert.equal(await active.count(), 1);
    assert(await page.locator('a[href="../e/' + reference.event_id + '.html"]').count());
    assert.match(await page.locator('[data-step-status]').textContent(), /^配图/);
    const count = await page.locator('[data-study-step]').count();
    assert.equal(await page.locator('.thumb[data-step-select]').count(), count);
    if (count > 1) {
      const n = Number(await page.locator('[data-step-nav] .thumb').nth(1).getAttribute('data-step-select'));
      await step(n);
    }
  }
  await open(notebook);
  await screenshot('reference-mobile');
  assert(await page.locator('.study-focus-region').first().isVisible());
  await active.locator('.bigview').click();
  assert.equal(await dialog.locator('.study-focus-region').count(), 0, 'viewer preserves untouched image');
  await imageReady(dialog.locator('img'));
  await page.keyboard.press('Escape');
  await favoriteRoundTrip(notebook);

  await open('cases.html?category=all');
  for (let i = 0; i < 4; i++) await page.locator('[data-case-compare-toggle]').nth(i).click();
  assert.equal(await page.locator('[data-case-compare-toggle][aria-pressed=true]').count(), 3);
  await page.locator('[data-case-compare-open]').click();
  const compare = page.locator('[data-case-compare-dialog]');
  assert(await compare.evaluate(d => d.open));
  const dialogBox = await compare.boundingBox();
  assert(Math.abs(dialogBox.x * 2 + dialogBox.width - 390) < 2, 'dialog centered on phone');
  assert.equal(await compare.locator('tbody tr').count(), 5);
  assert.equal(await compare.locator('.case-compare-product:visible').count(), 15);
  assert(await compare.locator('.case-compare-scroll').evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  await screenshot('custom-compare-mobile');
  await compare.locator('[data-case-compare-close]').click();
  await page.locator('[data-case-compare-clear]').click();

  for (const study of manifest.studies) {
    const target = 'cases/' + study.slug + '.html';
    await open(target);
    await noOverflow();
    assert.equal(await page.locator('.article-head').evaluate(el => getComputedStyle(el).position), 'static');
    assert.equal(await active.count(), 1);
    for (let i = 1; i <= study.steps.length; i++) await step(i);
    await step(study.steps.length - 1);
    await open(target + '#step-2');
    await page.waitForSelector('#step-2:not([hidden]) .bigview');
    await active.locator('.bigview').click();
    assert.equal(await dialog.locator('[data-image-count]').innerText(), '2 / ' + study.steps.length);
    await page.keyboard.press('ArrowRight');
    assert.equal(await dialog.locator('[data-image-count]').innerText(), '3 / ' + study.steps.length);
    await dialog.locator('[data-image-close]').click();
  }

  await open('cases/metabase-metabot.html');
  await favoriteRoundTrip('cases/metabase-metabot.html');
  await page.locator('[data-feedback-kind="design"] button').first().click();
  assert.match(await page.locator('[data-feedback-kind="design"]').innerText(), /已记录在当前设备/);

  await open('cases/compare.html');
  await noOverflow();
  assert.equal(await page.locator('.study-comparison table tbody tr').count(), 4);
  const table = page.locator('.study-comparison-scroll');
  assert(await table.evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  assert.equal(await table.locator('.study-comparison-product:visible').count(), 12);
  await screenshot('compare-mobile');
  for (const width of [320, 430, 700, 1024]) {
    await page.setViewportSize({width,height:844});
    for (const target of ['cases.html', 'cases.html?category=business', 'cases.html?category=agent', 'cases.html?category=all', fleet, notebook, 'cases/compare.html']) {
      await open(target);
      await noOverflow();
    }
  }

  await page.setViewportSize({width:1440,height:1000});
  await open('cases.html');
  await noOverflow();
  await screenshot('cases-desktop');
  await query.fill('修改 SQL');
  assert((await names()).includes('Metabase Metabot'));
  await open('cases/compare.html');
  assert.equal(await page.locator('.study-comparison table').evaluate(el => getComputedStyle(el).display), 'table');
  assert.equal(await page.locator('.study-comparison-product:visible').count(), 0);
  await screenshot('compare-desktop');
  await open('cases/metabase-metabot.html#step-3');
  await imageReady(page.locator('#step-3 .bigview img'));
  await noOverflow();
  await screenshot('study-desktop');
  await page.emulateMedia({colorScheme:'dark'});
  await noOverflow();
  await screenshot('study-dark');
  await page.locator('#step-3 [data-case-image]').click();
  await imageReady(dialog.locator('img'));
  await screenshot('image-desktop');
  await page.keyboard.press('Escape');

  // Simulate unavailable scripts. Evidence and direct links must remain usable.
  await page.route(/\.js(?:\?|$)/, route => route.abort());
  await open('cases/hex-threads.html');
  assert.equal(await page.locator('[data-study-step]:visible').count(), 4);
  assert(!await page.locator('[data-step-nav]').isVisible());
  assert.match(await page.locator('[data-case-image]').first().getAttribute('href'), /^\.\.\/case-media\//);
  for (const target of [notebook, fleet]) {
    await open(target);
    assert.equal(await page.locator('[data-study-step]:visible').count(), await page.locator('[data-study-step]').count());
    assert(!await page.locator('[data-step-nav]').isVisible());
  }
  assert.deepEqual(errors, []);
  assert.deepEqual(broken, []);
  assert.deepEqual(external, []);
  assert.deepEqual(unversioned, [], 'case pages must request matching versioned resources');
  console.log('PASS: 21 cards, 4 categories, 15 readings, six studies / 23 images, Dashtera anchors and extras, search, filters, return position, zoom, focus, favorites, feedback, both comparisons, 320/390/430/700/1024/1440px, dark and no-JS. Zero external requests.');
  await context.close();
}

(async () => {
  const browser = cdp ? await chromium.connectOverCDP(cdp) : await chromium.launch({headless:true});
  try { await run(browser); }
  finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
