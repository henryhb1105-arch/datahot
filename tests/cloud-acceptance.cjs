'use strict';

// Runs in a disposable Linux browser. Local mode starts its own static server.
// Production mode requires the exact released source SHA and never sends analytics.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const http = require('node:http');
const crypto = require('node:crypto');
const {chromium} = require('../ops/cloud-acceptance/node_modules/playwright');
const root = path.resolve(__dirname, '..');
const site = path.join(root, 'site');
const out = path.resolve(process.env.DATAHOT_ARTIFACT_DIR || path.join(root, 'artifacts/cloud-acceptance'));
const production = process.env.DATAHOT_TEST_BASE === 'https://datahot.xiahongbin.com/';
assert(!process.env.DATAHOT_TEST_BASE || production, 'Only the fixed production origin or local mode is allowed');
if (production) assert.match(process.env.DATAHOT_EXPECTED_SHA || '', /^[a-f0-9]{40}$/, 'Production requires DATAHOT_EXPECTED_SHA');
const readiness = require('./browser-readiness.cjs');
const summary = {started_at: new Date().toISOString(), production, checks: [], viewports: []};
let server, browser;

async function localServer() {
  server = http.createServer(async (req, res) => {
    try {
      const pathname = decodeURIComponent(new URL(req.url, 'http://localhost').pathname);
      const file = path.resolve(site, '.' + (pathname === '/' ? '/index.html' : pathname));
      if (!file.startsWith(site + path.sep)) { res.writeHead(403); return res.end(); }
      const bytes = await fs.readFile(file);
      const mime = {'.html':'text/html; charset=utf-8','.js':'text/javascript','.json':'application/json','.css':'text/css','.svg':'image/svg+xml','.png':'image/png','.webp':'image/webp','.jpg':'image/jpeg','.mp3':'audio/mpeg'};
      if (req.headers.range) {
        const match=/^bytes=(\d+)-(\d*)$/.exec(req.headers.range);
        const start=match?Number(match[1]):bytes.length;
        const end=match&&match[2]?Math.min(Number(match[2]),bytes.length-1):bytes.length-1;
        if(start>end||start>=bytes.length){res.writeHead(416,{'Content-Range':`bytes */${bytes.length}`});return res.end();}
        res.writeHead(206,{'Content-Type':mime[path.extname(file)]||'application/octet-stream',
          'Accept-Ranges':'bytes','Content-Range':`bytes ${start}-${end}/${bytes.length}`,'Content-Length':end-start+1});
        return res.end(bytes.subarray(start,end+1));
      }
      res.writeHead(200, {'Content-Type':mime[path.extname(file)] || 'application/octet-stream'});
      res.end(bytes);
    } catch { res.writeHead(404); res.end('Not found'); }
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  return `http://127.0.0.1:${server.address().port}/`;
}

async function main() {
  await fs.mkdir(out, {recursive:true});
  const base = production ? process.env.DATAHOT_TEST_BASE : await localServer();
  const proxy = production && (process.env.HTTPS_PROXY || process.env.HTTP_PROXY);
  browser = await chromium.launch({headless:true,
    ...(process.env.CHROME_PATH ? {executablePath:process.env.CHROME_PATH} : {channel:"chromium"}),
    ...(proxy ? {proxy:{server:proxy}} : {})});
  summary.browser = browser.version();
  summary.base = base;
  const dataContext = await browser.newContext({extraHTTPHeaders:{DNT:'1'}});
  async function get(relative) {
    const response = await dataContext.request.get(new URL(relative, base).href);
    assert(response.ok(), `${relative}: HTTP ${response.status()}`);
    return response;
  }
  let release;
  if (production) {
    release = await (await get('data/release.json')).json();
    assert.equal(release.source_sha, process.env.DATAHOT_EXPECTED_SHA, 'Wrong live source version');
    summary.release = release;
  }
  const latest = await (await get('data/latest.json')).json();
  const ids = latest.events.map(e => e.event_id);
  assert(ids.length > 0);
  assert.equal(new Set(ids).size, ids.length, 'Duplicate event IDs');
  if (release) {
    assert.equal(ids.length, release.event_count, 'Manifest/data count mismatch');
    assert.equal(ids.length, release.detail_count, 'Manifest/detail count mismatch');
  }
  // Check every indexed detail, not a historical hardcoded count.
  const pending = [...ids];
  await Promise.all(Array.from({length:6}, async () => {
    while (pending.length) {
      const id = pending.pop();
      assert.match(id, /^[A-Za-z0-9_-]{1,64}$/);
      if (production) {
        const detail = await get(`e/${id}.html`);
        assert.match(await detail.text(), /<html[\s>]/i, `Invalid detail ${id}`);
      } else {
        assert.match(await fs.readFile(path.join(site, 'e', id + '.html'), 'utf8'), /<html[\s>]/i);
      }
    }
  }));
  summary.event_count = ids.length;
  summary.checks.push('all indexed details exist', 'unique events', 'manifest version/counts where applicable');
  const lite = await (await get('data/latest-lite.json')).json();
  const fullEvents = new Map(latest.events.map(event => [event.event_id, event]));
  const timelineIds = new Set(lite.home_event_ids);
  const completeReason = lite.events.find(event => event.enrichment_status === 'complete'
    && timelineIds.has(event.event_id) && !event.promotion_suppressed
    && String(event.reason || '').trim() && String(event.zh_title || '').trim());
  assert(completeReason, 'Need a searchable completed article with a recommendation to test disclosure');
  const pendingOriginals = lite.events.filter(event => event.enrichment_status === 'pending'
    && timelineIds.has(event.event_id) && !event.promotion_suppressed);
  const hasOriginalBody = event => {
    const full = fullEvents.get(event.event_id);
    return Boolean(full && (String(full.full_zh || '').trim() || (full.content_blocks || []).length));
  };
  // Prefer the reported OpenSharing example, but stay useful when that article is processed.
  const pendingOriginal = pendingOriginals.find(event => /OpenSharing/i.test(event.zh_title) && hasOriginalBody(event))
    || pendingOriginals.find(hasOriginalBody) || pendingOriginals[0];
  if (!pendingOriginal) summary.checks.push('Pending-original browser checks not exercised: current timeline has no eligible pending records');
  await dataContext.close();
  if (!production) {
    const fixture=await browser.newContext();
    await fixture.route('**/*', route => new URL(route.request().url()).origin === new URL(base).origin ? route.continue() : route.abort());
    try { summary.readiness=await require('./browser-readiness-browser.cjs')(fixture,base); } finally { await fixture.close(); }
  }

  summary.article_reading_layout = await require('./article-reading-layout-browser.cjs')(browser,base,out);
  for (const width of [390, 1440]) {
    const context = await browser.newContext({viewport:{width,height:900}, extraHTTPHeaders:{DNT:'1'}, reducedMotion:'reduce'});
    context.on('page', readiness.watchPage);
    await context.addInitScript(() => {
      localStorage.setItem('dh_analytics_optout_v1', '1');
      Object.defineProperty(navigator, 'doNotTrack', {get:() => '1'});
      Object.defineProperty(navigator, 'globalPrivacyControl', {get:() => true});
    });
    const errors = [], broken = [], analyticsAttempts = [];
    await context.route('**/*', async route => {
      const request = route.request(), url = new URL(request.url());
      if (/metrics\.datahot\.|\/api\/events|\/collect(?:\?|$)/.test(url.href)) {
        analyticsAttempts.push(url.origin + url.pathname);
        return route.abort();
      }
      if (url.origin !== new URL(base).origin) return route.abort();
      // Chromium's in-memory script cache can bypass the reader's network
      // holds on repeat visits. Keep the URL and actual response bytes.
      if (production && request.resourceType() === 'script' && /^\/(detail|navigation)\.js$/.test(url.pathname)) {
        const response = await route.fetch({maxRedirects:0});
        const hash = crypto.createHash('sha256').update(await response.body()).digest('hex').slice(0,12);
        if (!response.ok() || hash !== url.searchParams.get('v')) broken.push('Unexpected script version: ' + url.href);
        const headers = {...response.headers(), 'cache-control':'no-store'};
        delete headers.expires;
        return route.fulfill({response, headers});
      }
      return route.continue();
    });
    const page = await context.newPage();
    page.on('pageerror', e => errors.push(e.message));
    page.on('response', response => {
      if (response.url().startsWith(base) && response.status() >= 400) broken.push(`${response.status()} ${response.url()}`);
    });
    const noOverflow = async () => {
      const overflow = await page.evaluate(() => ({width:innerWidth, scrollWidth:document.documentElement.scrollWidth,
        offenders:[...document.querySelectorAll('body *')].filter(el => {
          const r=el.getBoundingClientRect(); return r.width && (r.right > innerWidth + 1 || r.left < -1);
        }).slice(0,12).map(el => ({tag:el.tagName,class:el.className,width:el.getBoundingClientRect().width}))}));
      if (overflow.scrollWidth > width + 1) {
        await page.screenshot({path:path.join(out, `${width}-overflow.png`)});
        throw new Error(`Overflow ${page.url()}: ${JSON.stringify(overflow)}`);
      }
    };
    let screenshotCount = 0;
    const shot = async name => { await page.screenshot({path:path.join(out, `${width}-${name}.png`)}); screenshotCount++; };
    await require('./audio-home-browser.cjs')(context, base, out, width);
    await page.goto(base + 'index.html', {waitUntil:'networkidle'});
    await page.locator('#timeline .item').first().waitFor();
    await noOverflow();
    if (width < 600) {
      const density = await page.evaluate(() => ({
        visibleCards: [...document.querySelectorAll('#timeline .item')].slice(0,3).map(card => {
          const bottom = query => card.querySelector(query)?.getBoundingClientRect().bottom;
          return {title:bottom('h3'),source:bottom('.card-source'),value:bottom('.glance') || bottom('.sum'),
            expandable:!!card.querySelector('.glance')};
        }),
        firstTitleY: document.querySelector('#timeline .item h3').getBoundingClientRect().top,
        firstTitleBottom: document.querySelector('#timeline .item h3').getBoundingClientRect().bottom,
        firstReasonBottom: document.querySelector('#timeline .item .why')?.getBoundingClientRect().bottom,
        availableBottom: document.querySelector('.tabbar').getBoundingClientRect().top,
        headlineSize: parseFloat(getComputedStyle(document.querySelector('#timeline .item h3')).fontSize),
        hotLink: !!document.querySelector('.timeline-toolbar a[href="hot.html"]'),
        duplicatedPreview: !!document.querySelector('.today-hot'),
        vendorCounts: !!document.querySelector('.vendor-rank-card'),
      }));
      if (density.visibleCards.length === 3 && density.visibleCards.every(row => row.expandable)) {
        assert(density.visibleCards.every(row => Math.max(row.title,row.source,row.value) <= Math.min(783,density.availableBottom)),
          'Three comparable titles, sources and visible judgments should fit a 390 × 844 phone');
      }
      assert(density.firstTitleY < 600, 'Phone timeline must start in the first screen');
      assert(density.firstTitleBottom < density.availableBottom, 'First complete headline fits above navigation');
      assert(density.firstReasonBottom < density.availableBottom, 'First article value is readable above navigation');
      assert(density.headlineSize >= 18, 'Density must not rely on tiny headlines');
      assert(density.hotLink, 'Full ranking remains discoverable');
      assert(!density.duplicatedPreview && !density.vendorCounts, 'Home has one primary reading stream');
      summary.checks.push({phone_density: density});
    }
    assert(await page.locator('.timeline-count').isHidden(), 'No total beside ranking');
    assert(await page.locator('.timeline-toolbar a[href="hot.html"]').isVisible());
    await shot('home');
    const homeScript = await page.locator('script[src*="home.js?"]').getAttribute('src');
    const liteUrl = await page.locator('#homeDataConfig').getAttribute('data-lite-url');
    for (const relative of [homeScript, liteUrl]) {
      const url = new URL(relative, base);
      assert.match(url.searchParams.get('v') || '', /^[a-f0-9]{12}$/);
      const response = await context.request.get(url.href);
      assert(response.ok());
      const digest = crypto.createHash('sha256').update(await response.body()).digest('hex').slice(0,12);
      assert.equal(digest, url.searchParams.get('v'), 'Versioned asset bytes do not match URL: ' + url.pathname);
    }
    const input = page.locator('#q');
    async function search(query) {
      await input.fill(query);
      await page.waitForFunction(q => new URL(location.href).searchParams.get('q') === q, query);
      assert(await page.locator('#rCount').isVisible(), 'Search shows matched count');
      return Number(await page.locator('#rCount').innerText());
    }
    // The newest page can correctly consist entirely of pending originals.
    // Test recommendation disclosure on an eligible completed article instead.
    assert(await search(completeReason.zh_title) > 0, 'Completed recommendation fixture must be searchable');
    assert.match(completeReason.event_id, /^[A-Za-z0-9_-]{1,64}$/);
    const reason = page.locator('#timeline .item[data-event-id="' + completeReason.event_id + '"] .why');
    await reason.waitFor({state:'visible'});
    await reason.scrollIntoViewIfNeeded();
    assert(!(await reason.evaluate(el => el.open)), 'Keep supporting text folded on the timeline');
    const glance = reason.locator('.glance');
    assert(await glance.isVisible() && (await glance.innerText()).trim(), 'A concrete judgment is immediately readable');
    assert(await reason.locator('.sum').isHidden());
    const reasonUrl = page.url();
    await reason.locator('summary').click();
    assert(await reason.evaluate(el => el.open), 'Expand in place');
    assert(await reason.locator('.sum').isVisible());
    assert.equal((await glance.innerText()).trim(), completeReason.reason.replace(/^\s*推荐理由\s*[:：]\s*/, '').trim());
    assert.equal(page.url(), reasonUrl);
    await reason.locator('summary').click();
    assert(!(await reason.evaluate(el => el.open)));
    assert(await glance.isVisible());
    assert(await reason.locator('.sum').isHidden());
    assert.equal(page.url(), reasonUrl, 'Toggling a recommendation never navigates the surrounding card');
    await noOverflow();
    await shot('timeline');
    const forward = await search('Snowflake Cortex');
    const reversed = await search('Cortex Snowflake');
    const normalized = await search('Ｓｎｏｗｆｌａｋｅ　Ｃｏｒｔｅｘ');
    assert(forward > 0, 'Known multiword search must return results');
    assert.equal(reversed, forward, 'Word-order regression');
    assert.equal(normalized, forward, 'NFKC regression');
    await shot('search');
    let pendingOriginalCheck = null;
    if (pendingOriginal) {
      assert.match(pendingOriginal.event_id, /^[A-Za-z0-9_-]{1,64}$/);
      const query = /OpenSharing/i.test(pendingOriginal.zh_title) ? 'OpenSharing' : pendingOriginal.zh_title;
      assert(await search(query) > 0, 'Pending originals must be searchable');
      const pendingCard = page.locator('#timeline .item[data-event-id="' + pendingOriginal.event_id + '"]');
      await pendingCard.waitFor({state:'visible'});
      assert.equal((await pendingCard.locator('.heatnum').innerText()).trim(), '原文待处理', 'Pending card must not claim a heat score');
      assert.equal(await pendingCard.locator('.heatnum svg, .is-featured, .top-rank, .why').count(), 0,
        'Pending card must not imply editorial recommendation, heat or ranking');
      assert.equal((await pendingCard.locator('h3').innerText()).trim(), pendingOriginal.zh_title.trim(), 'Keep the source title');
      assert.equal((await pendingCard.locator('.sum').innerText()).trim(), pendingOriginal.zh_summary.trim(), 'Keep the source summary');
      await pendingCard.scrollIntoViewIfNeeded();
      await noOverflow();
      await shot('pending-original-search');
      const searchUrl = page.url();
      const searchIds = await page.locator('#timeline .item').evaluateAll(nodes => nodes.map(node => node.dataset.eventId));
      await pendingCard.locator('h3 a').click();
      await page.waitForURL(new URL('e/' + pendingOriginal.event_id + '.html', base).href);
      const notice = page.locator('.article-pending-note');
      await notice.waitFor({state:'visible'});
      assert.match(await notice.innerText(), /原文待处理/);
      assert.match(await notice.innerText(), /中文标题、摘要和推荐理由仍待 AI 处理/);
      assert.equal(await page.locator('.article-brief .brief-why, .meta .editorial-pick').count(), 0);
      const source = page.locator('.meta-source-link');
      assert.equal(await source.getAttribute('href'), pendingOriginal.original_url, 'Original source link must remain usable');
      assert.equal(await source.getAttribute('target'), '_blank');
      assert.match(await source.getAttribute('rel'), /noopener/);
      let bodyChars = 0;
      if (hasOriginalBody(pendingOriginal)) {
        await page.locator('.fulltext').waitFor({state:'visible'});
        bodyChars = (await page.locator('.fulltext').innerText()).trim().length;
        assert(bodyChars > 0, 'Available original body must remain readable');
      }
      await noOverflow();
      await shot('pending-original-detail');
      await page.goBack({waitUntil:'domcontentloaded'});
      await page.waitForURL(searchUrl);
      await pendingCard.waitFor({state:'visible'});
      assert.equal(await input.inputValue(), query, 'Browser Back must retain the pending search');
      assert.deepEqual(await page.locator('#timeline .item').evaluateAll(nodes => nodes.map(node => node.dataset.eventId)), searchIds,
        'Browser Back must restore the filtered cards');
      assert.equal((await pendingCard.locator('.heatnum').innerText()).trim(), '原文待处理');
      await pendingCard.scrollIntoViewIfNeeded();
      await noOverflow();
      await shot('pending-original-back');
      pendingOriginalCheck = {event_id:pendingOriginal.event_id, query, source_link:pendingOriginal.original_url,
        body_chars:bodyChars, back:'PASS: search and pending card restored'};
    }
    assert.equal(await search('no-such-datahot-cloud-acceptance-result'), 0);
    await page.locator('[data-filter-clear]').click();
    await page.waitForFunction(() => !new URL(location.href).searchParams.has('q') && document.querySelectorAll('#timeline .item').length > 0);
    assert.equal(await input.inputValue(), '');
    const detailLink = page.locator('#timeline .item h3 a').first();
    const detailHref = await detailLink.getAttribute('href');
    await detailLink.click();
    await page.waitForURL(new URL(detailHref, base).href);
    await noOverflow();
    await shot('detail');
    const longIdentifier = page.locator('.fulltext p').filter({hasText:'SNOWFLAKE.ACCOUNT_USAGE.DATA_MOVEMENT_VIOLATIONS'});
    if (await longIdentifier.count()) {
      await longIdentifier.first().scrollIntoViewIfNeeded();
      assert(await longIdentifier.first().evaluate(el => el.scrollWidth <= el.clientWidth + 1), 'Long identifier is clipped');
      await shot('long-identifier');
    }
    await page.goto(base, {waitUntil:'networkidle'});
    const nav = page.locator('a[href="for-me.html"]:visible').first();
    await nav.click();
    await page.waitForURL('**/for-me.html');
    await page.locator('#fmCustomize').click();
    // A new document starts at the task step; async data loading may delay
    // opening the dialog. Task buttons share the follow-chip styling.
    await page.locator('#fmSettings[open]').waitFor({state:'visible'});
    await page.locator('#fmTaskStep').waitFor({state:'visible'});
    await page.locator('#fmNext').click();
    await page.locator('#fmFollowStep').waitFor({state:'visible'});
    await page.locator('#fmTaskStep').waitFor({state:'hidden'});
    const follow = page.locator('#fmSuggestions .fm-follow-chip[data-kind][data-value][aria-pressed="false"]:visible').first();
    await follow.waitFor();
    const followKind = await follow.getAttribute('data-kind'), followValue = await follow.getAttribute('data-value');
    const followField = {topic:'topics',vendor:'vendors',product:'products'}[followKind];
    assert(followField, 'Follow suggestion must have a supported kind');
    assert(followValue && followValue.trim(), 'Follow suggestion must have a nonempty value');
    await follow.click();
    await noOverflow();
    await shot('following');
    await page.reload({waitUntil:'networkidle'});
    const stored = await page.evaluate(() => JSON.parse(localStorage.getItem('dh_for_me_v1')));
    assert(stored && Array.isArray(stored[followField]), 'Follow storage must contain the expected array');
    assert(stored[followField].includes(followValue), 'Follow was not persisted');
    assert.deepEqual(errors, [], 'Browser exceptions');
    assert.deepEqual(broken, [], 'Broken same-origin resources');
    assert.deepEqual(analyticsAttempts, [], 'Acceptance attempted analytics despite opt-out');
    summary.viewports.push({width,search_results:forward,completed_reason:completeReason.event_id,pending_original:pendingOriginalCheck,
      follow:{kind:followKind,value:followValue},screenshots:screenshotCount,errors,broken,analyticsAttempts});
    // Browsing and leaving the static first page must not start an index download.
    const recovery = await context.newPage();
    let offline = true, attempts = 0;
    await recovery.route('**/data/latest-lite.json*', route => {
      attempts++;
      return offline ? route.abort() : route.continue();
    });
    await recovery.goto(base + 'index.html', {waitUntil:'domcontentloaded'});
    await recovery.locator('#timeline .item h3 a').first().click();
    await recovery.waitForURL('**/e/*.html');
    assert.equal(attempts, 0, 'A quick visit to an article needs no index request');
    await recovery.goto(base + 'index.html', {waitUntil:'networkidle'});
    const existingIds = await recovery.locator('#timeline .item').evaluateAll(nodes => nodes.map(n => n.dataset.eventId));
    assert.equal(attempts, 0, 'The idle static feed needs no index request');
    const loadMore = recovery.locator('#loadMore');
    await loadMore.click();
    await recovery.waitForFunction(() => document.querySelector('#loadMore').textContent.includes('点击重试'));
    assert.equal(attempts, 1, 'The first explicit load starts exactly one request');
    assert.equal(await loadMore.isEnabled(), true, 'Network failure must offer usable retry');
    assert.deepEqual(await recovery.locator('#timeline .item').evaluateAll(nodes => nodes.map(n => n.dataset.eventId)), existingIds);
    await recovery.screenshot({path:path.join(out, `${width}-load-retry.png`)});
    offline = false;
    await loadMore.click();
    await recovery.waitForFunction(() => new URL(location.href).searchParams.get('page') === '2');
    assert.equal(attempts, 2, 'A real failure can retry the same index once');
    assert.equal(await recovery.locator('#timeline .item').count(), existingIds.length * 2, 'Retry must not skip ahead to page 3');
    await recovery.screenshot({path:path.join(out, `${width}-load-recovered.png`)});
    summary.viewports[summary.viewports.length - 1].loadMoreRecovery = 'PASS: retained cards and retried page 2';
    // A malformed packed response must expose the existing retry, not empty recommendations.
    let corrupt = true;
    await recovery.route('**/data/latest-lite-columns.json*', route => corrupt
      ? route.fulfill({contentType:'application/json', body:JSON.stringify({transport:'datahot-columns-v1',count:-1})})
      : route.continue());
    await recovery.goto(base + 'for-me.html');
    await recovery.locator('#fmError').waitFor();
    corrupt = false;
    await recovery.locator('#fmError button').click();
    await readiness.waitForFeed(recovery);
    // Recovery retains reader preferences; recent unread picks may be exhausted.
    // Require actual visible articles, not membership in one optional section.
    await recovery.locator('#fmContent .fm-signal:visible').first().waitFor();
    assert(!(await recovery.locator('#fmError').isVisible()), 'Successful retry clears the transport error');
    await recovery.screenshot({path:path.join(out, `${width}-columnar-recovered.png`)});
    summary.viewports[summary.viewports.length - 1].columnarRecovery = 'PASS: invalid transport shows error; reload recovers';
    await recovery.close();
    await require('./for-you-browser.cjs')(context, base, out, width);
    summary.viewports[summary.viewports.length - 1].forYou = 'PASS: setup/skip, task relevance, read, dismiss/undo, default/escape, persistence, asset hash';
    summary.viewports[summary.viewports.length - 1].screenshots += 4;
    // Actual qualified reading plus a local counterfactual verifies content intent, not just labels.
    summary.viewports[summary.viewports.length - 1].reading = await require("./reading-browser.cjs")(context,base,out,width);
    summary.viewports[summary.viewports.length - 1].freshness = await require("./for-you-freshness-browser.cjs")(context,base,out,width);
    summary.viewports[summary.viewports.length - 1].screenshots += 2;
    summary.viewports[summary.viewports.length - 1].continuation = await require("./for-you-continuation-browser.cjs")(context,base,out,width);
    summary.viewports[summary.viewports.length - 1].information_value = await require("./information-value-browser.cjs")(context,base,out,width);
    summary.viewports[summary.viewports.length - 1].reading_return = await require("./detail-return-browser.cjs")(context,base,out,width);
    summary.viewports[summary.viewports.length - 1].screenshots += 1;
    summary.viewports[summary.viewports.length - 1].screenshots += 1;
    await context.close();
  }
  summary.shared_shell = await require('./shared-shell-browser.cjs')(browser,base,out);
  summary.narration = await require('./tts-browser.cjs')(browser,base,out);
  if (production) {
    const verify = await browser.newContext();
    const after = await (await verify.request.get(base + 'data/release.json')).json();
    assert.equal(after.source_sha, release.source_sha, 'Release changed during acceptance; rerun against a stable release');
    await verify.close();
  }
  summary.checks.push('390px and 1440px interactions', 'asset content hashes', 'search order and normalization', 'empty-result recovery', 'expanded reasons', 'detail navigation', 'follow persistence', 'no horizontal overflow', 'analytics excluded');
  summary.status = 'PASS';
}

main().catch(async error => {summary.status='FAIL'; summary.error=error.stack; process.exitCode=1;
    if (browser) { try { summary.diagnostics=await readiness.diagnostics(browser); } catch { summary.diagnostics='unavailable'; } }
  })
  .finally(async () => {
    if (browser) await browser.close();
    if (server) await new Promise(resolve => server.close(resolve));
    summary.finished_at = new Date().toISOString();
    await fs.mkdir(out, {recursive:true});
    await fs.writeFile(path.join(out, 'summary.json'), JSON.stringify(summary,null,2));
    console.log(JSON.stringify(summary,null,2));
  });
