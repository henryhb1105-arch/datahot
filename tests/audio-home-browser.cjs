'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
module.exports = async function (context, base, out, width) {
  if (width < 1200) {
    // Fresh, same-tab visits: a replace redirect can leave about:blank as the
    // only earlier history entry. Exercise this before setting legacy prefs.
    for (const suffix of ['', '?qa=1', '?q=Snowflake', '#timeline', 'index.html?q=Snowflake']) {
      const visit = await context.newPage();
      try {
        await visit.goto(base + suffix, {waitUntil:'domcontentloaded'});
        const redirected = suffix === '' || suffix === '?qa=1';
        if (!redirected) {
          await visit.locator('#timeline .item').first().waitFor();
          await visit.locator('.tabbar a[href="audio.html"]').click();
        }
        await visit.locator('#audioList .audio-row').first().waitFor();
        await visit.locator('.tabbar [data-home-top]').click();
        await visit.waitForURL(base + (redirected ? 'index.html' : suffix), {waitUntil:'domcontentloaded'});
        await visit.locator('#timeline .item').first().waitFor();
        if (suffix.includes('q=Snowflake')) assert.equal(await visit.locator('#q').inputValue(), 'Snowflake');
      } finally { await visit.close(); }
    }
  }
  const page = await context.newPage(), media = [];
  page.on('request', request => { if (/\.mp3(?:\?|$)/.test(request.url())) media.push(request.url()); });
  await page.goto(base + 'audio.html', {waitUntil:'networkidle'});
  await page.evaluate(() => { localStorage.removeItem('dh_audio_resume_v1'); localStorage.setItem('dh_default_home_v1', 'for-you'); });
  await page.goto(base + '?qa=1', {waitUntil:'networkidle'});
  assert.equal(new URL(page.url()).pathname.endsWith('/audio.html'), true, 'Root now lands in audio even with retired home preference');
  await page.locator('#audioList .audio-row').first().waitFor();
  assert.equal(media.length, 0, 'Browsing the library must not preload MP3 assets');
  const catalog = await page.locator('#audioCatalog').textContent().then(JSON.parse);
  assert(catalog.length > 0);
  async function checkFooter() {
    const reachable = await page.evaluate(async () => {
      const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
      const start = scrollY;
      scrollTo(0, document.documentElement.scrollHeight);
      await frame(); await frame(); // allow the featured row to fold and ResizeObserver to measure it
      scrollTo(0, document.documentElement.scrollHeight);
      await frame();
      const links = [...document.querySelectorAll('.site-footer a')];
      const visible = links.length > 0 && links.every(link => {
        const r = link.getBoundingClientRect();
        return link.contains(document.elementFromPoint(r.x + r.width/2, r.y + r.height/2));
      });
      scrollTo(0, start);
      await frame(); await frame();
      return visible;
    });
    assert(reachable, 'All footer links are tappable above the fixed transport and navigation');
  }
  async function checkSource(locator, item) {
    if (item.date) {
      assert(await locator.locator('time,.audio-date-note').isVisible());
      assert.equal(await locator.locator('time,.audio-date-note').textContent(), item.displayDate);
    }
    const link = locator.locator('.audio-original');
    if (!item.original) return assert.equal(await link.count(), 0);
    assert(await link.isVisible());
    assert.equal(await link.getAttribute('href'), item.original);
    assert.equal(await link.getAttribute('target'), '_blank');
    assert(await link.evaluate(el => {
      const r = el.getBoundingClientRect();
      return el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
    }), 'Original link should be directly tappable');
  }
  await checkSource(page.locator('.audio-row').first(), catalog[0]);
  assert.equal(await page.locator('.audio-row .audio-read').count(), 0);
  assert.equal(await page.locator('.audio-row').first().locator('h2 a').getAttribute('href'), catalog[0].href);
  if (catalog[0].original && (width >= 1200 || !catalog[0].preview)) {
    const source = page.locator('.audio-row').first().locator('.audio-original .audio-source');
    assert(await source.isVisible());
    assert.equal(await source.textContent(), catalog[0].source);
    assert.equal(await source.innerText(), await source.locator('.audio-source-detail').isVisible()
      ? catalog[0].source : catalog[0].source.split('（')[0]);
  }
  assert.equal(await page.locator('.audio-lead').count(), catalog[0].preview ? 0 : 1);
  assert.equal(await page.locator('.audio-row').first().getAttribute('data-audio-id'), catalog[0].id);
  const topics = ['business','technology','industry'].map(category => catalog.slice(1).find(item => item.category === category && !item.preview)).filter(Boolean);
  const featured = [catalog[0], ...topics, ...catalog.slice(1).filter(item => !topics.includes(item))];
  const shown = () => page.locator('.audio-row').evaluateAll(rows => rows.map(row => row.dataset.audioId));
  assert.deepEqual(await shown(), featured.slice(0,20).map(item => item.id));
  if (catalog.length > 1 && !catalog[0].preview) {
    const lead = page.locator('#audioStage .audio-lead');
    assert.equal(await lead.getAttribute('data-audio-id'), featured[0].id);
    assert.equal(await page.locator('#audioList .audio-row').first().getAttribute('data-audio-id'), featured[1].id);
    assert(await lead.locator('.audio-dial').isVisible());
    const geometry = () => page.evaluate(() => {
      const rect = selector => document.querySelector(selector).getBoundingClientRect();
      const lead = rect('#audioStage'), nav = rect('.tabbar'), list = rect('#audioList .audio-row');
      const dial = rect('#audioStage button'), firstPlay = rect('#audioList [data-audio-play]');
      const clickable = box => Boolean(document.elementFromPoint(box.left + box.width/2, box.top + box.height/2)?.closest('button[data-audio-play]'));
      return {lead, list, nav, dial, firstPlay, bothPlayable:clickable(dial) && clickable(firstPlay)};
    });
    const layout = await geometry();
    assert(layout.bothPlayable, 'Featured and first list track must be directly playable');
    assert(layout.dial.width >= 44 && layout.dial.height >= 44 && layout.firstPlay.width >= 44 && layout.firstPlay.height >= 44);
    if (await page.locator('#audioSearchToggle').isVisible()) {
      assert(Math.abs(layout.nav.top - layout.lead.bottom) < 2, 'The featured player must touch the top of the navigation');
      assert(layout.list.bottom <= layout.lead.top, 'The first queued track must be unobscured');
      if (layout.lead.height > 120 && catalog.length >= 10) {
        await page.evaluate(() => scrollBy(0,160));
        await page.locator('#audioStage.is-compact').waitFor();
        const folded = await geometry();
        assert(folded.lead.height < layout.lead.height && folded.lead.height >= 44);
        await checkFooter();
        await page.evaluate(() => scrollTo(0,0));
        await page.locator('#audioStage:not(.is-compact)').waitFor();
      }
    } else {
      assert(layout.lead.left > layout.list.right, 'Desktop player has its own column');
    }
    await page.locator('#audioViewAll').click();
    assert.deepEqual(await shown(), catalog.slice(0,20).map(item => item.id));
    assert.equal(await page.locator('.audio-lead').count(), 0);
    await page.locator('#audioViewAll').click();
    assert.deepEqual(await shown(), featured.slice(0,20).map(item => item.id));
  }
  assert.equal(await page.locator('#audioCount').innerText(), `${catalog.length} 篇`);
  assert.equal(await page.locator('audio').count(), 1, 'One shared player');
  assert.equal(await page.locator('#audioDock').isVisible(), false, 'No empty player chrome');
  const layout = await page.evaluate(() => {
    const row = document.querySelector('.audio-row'), nav = document.querySelector('.tabbar');
    return {firstTitleBottom:row.querySelector('h2').getBoundingClientRect().bottom,firstMetaBottom:row.querySelector('.audio-row-meta').getBoundingClientRect().bottom,
      navTop:nav.getBoundingClientRect().height ? nav.getBoundingClientRect().top : innerHeight,overflow:document.documentElement.scrollWidth > innerWidth + 1};
  });
  assert(!layout.overflow);
  assert(layout.firstTitleBottom < layout.navTop && layout.firstMetaBottom < layout.navTop, 'First complete title and useful metadata visible');
  await page.screenshot({path:path.join(out, `${width}-audio-library.png`)});
  await page.locator('[data-audio-play]').first().click();
  await page.waitForFunction(() => { const audio=document.querySelector('#audioElement'); return !audio.paused && audio.currentTime > .1; });
  const duration = await page.locator('#audioElement').evaluate(audio => audio.duration);
  const rounded = Math.round(featured[0].duration || duration);
  const label = Math.floor(rounded / 60) + ':' + String(rounded % 60).padStart(2, '0');
  for (const selector of ['#audioDuration', '#audioLength', '.audio-row.is-current .audio-duration']) {
    assert.equal(await page.locator(selector).textContent(), label, selector + ' matches the catalog duration');
  }
  assert((await page.locator('#audioClock').textContent()).endsWith(' / ' + label));
  assert((await page.locator('#audioProgress').getAttribute('aria-valuetext')).endsWith('，共 ' + label));
  assert.equal(Number(await page.locator('#audioProgress').getAttribute('max')), duration, 'Seek precision is unchanged');
  assert(!await page.locator('#audioStage').isVisible(), 'No duplicate player during playback');
  assert(await page.locator('#audioDock').isVisible(), 'Active transport replaces featured player');
  assert.deepEqual(await shown(), featured.slice(0,20).map(item => item.id));
  // Text fallbacks must not create grid rows that push the glyph down.
  const controls = await page.evaluate(() => {
    const symbols = [...document.querySelectorAll('.audio-play-symbol')].slice(0, 2);
    symbols.push(document.querySelector('#audioToggle'));
    return symbols.map(el => {
      const style = getComputedStyle(el, '::after'), box = el.getBoundingClientRect();
      const shift = new DOMMatrix(style.transform), target = el.closest('button').getBoundingClientRect();
      const offset = (value, size) => parseFloat(value) * (value.endsWith('%') ? size / 100 : 1);
      return {
        x: offset(style.left, box.width) + shift.e + parseFloat(style.width)/2 - box.width/2,
        y: offset(style.top, box.height) + shift.f + parseFloat(style.height)/2 - box.height/2,
        target: Math.min(target.width, target.height),
      };
    });
  });
  for (const icon of controls) {
    assert(Math.abs(icon.y) < .6 && Math.abs(icon.x) < 2, 'Center pause bars and optically align the play triangle');
    assert(icon.target >= 44, 'Keep a full touch target around the symbol');
  }
  const id = await page.locator('.audio-row.is-current').getAttribute('data-audio-id');
  await checkSource(page.locator('#audioOrigin'), catalog.find(item => item.id === id));
  for (const category of ['business', 'technology', 'industry', 'all']) {
    await page.locator(`[data-audio-category="${category}"]`).click();
    assert.equal(await page.locator('.audio-lead').count(), category === 'all' && !catalog[0].preview ? 1 : 0);
    const expected = category === 'all' ? featured : catalog.filter(item => item.category === category);
    assert.equal(await page.locator('#audioCount').innerText(), `${expected.length} 篇`);
    assert.deepEqual(await page.locator('.audio-row').evaluateAll(rows => rows.map(row => row.dataset.audioId)), expected.slice(0,20).map(item => item.id));
    assert.equal(await page.locator('#audioElement').evaluate(audio => audio.paused), false);
  }
  const compact = await page.locator('#audioSearchToggle').isVisible();
  if (compact) {
    assert(!await page.locator('#audioSearch').isVisible());
    assert(!await page.locator('#audioProgress').isVisible());
    const geometry = await page.evaluate(() => {
      const rect = selector => document.querySelector(selector).getBoundingClientRect();
      return {start:rect('.audio-row').top, player:rect('#audioDock').height,
        gap:rect('.tabbar').top - rect('#audioDock').bottom};
    });
    assert(geometry.start < 174 && geometry.player < 78 && Math.abs(geometry.gap) < 2,
      'Compact controls leave room for the queue without a gap above navigation');
    // Exercise the widest common progress label even when the lead changes.
    const fits = await page.evaluate(() => {
      const clock = document.querySelector('#audioClock');
      const link = document.querySelector('#audioOrigin .audio-original');
      const date = document.querySelector('#audioOrigin time');
      if (!link || !date) return true;
      const saved = clock.textContent;
      clock.textContent = '10:50 / 23:54';
      const t = document.querySelector('#audioMiniTitle').getBoundingClientRect();
      const r = link.getBoundingClientRect();
      const time = date.getBoundingClientRect();
      const button = document.querySelector('#audioToggle').getBoundingClientRect();
      clock.textContent = saved;
      return t.bottom <= time.top + 3 && Math.abs(r.top - time.top) < 5 && r.right <= button.left;
    });
    assert(fits, 'Long progress, date and original link share one row under the mini title');
    const playOffset = await page.evaluate(() => {
      const lead = document.querySelector('#audioList .audio-row');
      const center = selector => {
        const box = lead.querySelector(selector).getBoundingClientRect();
        return box.top + box.height / 2;
      };
      return center('.audio-play-symbol') - center('.audio-cover');
    });
    assert(Math.abs(playOffset) < 1, 'The row button must align with its cover after playback starts');
    const inset = await page.evaluate(() => {
      const root = document.documentElement;
      const measure = () => ['.audio-row','#audioDock','#audioNext'].map(selector =>
        document.querySelector(selector).getBoundingClientRect().right);
      const before = measure();
      root.style.setProperty('--mobile-page-right', '84px');
      const after = measure();
      root.style.removeProperty('--mobile-page-right');
      return before.map((right, i) => right - after[i]);
    });
    assert(inset[0] > 0 && inset.every(dx => Math.abs(dx - inset[0]) < 1),
      'The pill and its controls must follow the page inset exactly once');
    await page.locator('#audioModeToggle').click();
    assert(await page.locator('#audioMode').isVisible());
    await page.locator('#audioModeToggle').click();
    assert(!await page.locator('#audioSearch').isVisible());
    await page.locator('#audioSearchToggle').click();
    assert.equal(await page.locator('#audioSearchToggle').getAttribute('aria-expanded'), 'true');
    assert.equal(await page.locator('#audioSearch').evaluate(el => getComputedStyle(el).fontSize), '16px');
  }
  await page.locator('#audioMode').selectOption('summary');
  assert.equal(await page.locator('#audioElement').evaluate(audio => audio.paused), false, 'Changing list filter does not interrupt playback');
  await page.locator('#audioSearch').fill('no-match-audio-123');
  assert.equal(await page.locator('#audioEmpty').isVisible(), true);
  assert.equal(await page.locator('#audioElement').evaluate(audio => audio.paused), false);
  await page.locator('#audioToggle').click();
  assert.equal(await page.locator('#audioElement').evaluate(audio => audio.paused), true);
  if (compact) {
    await page.locator('#audioSearchToggle').click();
    assert(await page.locator('#audioClear').isVisible(), 'Collapsed filters stay discoverable');
    await page.locator('#audioClear').click();
    assert.equal(await page.locator('#audioCount').innerText(), catalog.length + ' 篇');
    await checkFooter();
    await page.locator('#audioExpand').click();
    await checkFooter();
    assert.equal(await page.locator('#audioExpand').getAttribute('aria-expanded'), 'true');
    assert(await page.locator('#audioBack').isVisible());
  }
  await page.locator('#audioProgress').fill('30');
  await page.locator('#audioBack').click();
  assert.equal(await page.locator('#audioElapsed').innerText(), '0:15');
  assert.equal(await page.locator('.audio-controls button').count(), 3);
  await page.locator('#audioProgress').fill('30');
  assert.equal(await page.locator('#audioElapsed').innerText(), '0:30');
  assert.equal(await page.locator('#audioStatus').innerText(), '');
  await page.locator('#audioRate').selectOption('1.5');
  assert.equal(await page.locator('#audioElement').evaluate(audio => audio.playbackRate), 1.5);
  media.length = 0;
  await page.reload({waitUntil:'networkidle'});
  assert.equal(media.length, 0, 'Restoring a paused track must not preload audio');
  assert.equal(await page.locator('#audioElement').evaluate(audio => audio.paused), true, 'Reload does not autoplay');
  if (compact) {
    assert((await page.locator('#audioClock').innerText()).startsWith('0:30 /'));
    await page.locator('#audioExpand').click();
  }
  assert.equal(await page.locator('#audioElapsed').innerText(), '0:30', 'Resume checkpoint survives reload');
  if (compact) await page.locator('#audioExpand').click();
  await page.locator('#audioToggle').click();
  await page.waitForFunction(() => document.querySelector('#audioElement').currentTime >= 30 && !document.querySelector('#audioElement').paused);
  await page.locator('#audioToggle').click();
  const overlap = await page.evaluate(() => {
    const dock=document.querySelector('#audioDock').getBoundingClientRect(),nav=document.querySelector('.tabbar').getBoundingClientRect();
    return {overflow:document.documentElement.scrollWidth > innerWidth+1,overlap:nav.height > 0 && dock.bottom > nav.top+1};
  });
  assert(!overlap.overflow && !overlap.overlap, 'Player must fit above mobile navigation');
  await page.screenshot({path:path.join(out, `${width}-audio-player.png`)});
  await page.locator('#audioNext').click();
  async function playingAt(seconds) {
    await page.waitForFunction(t => {
      const audio = document.querySelector('audio');
      return !audio.paused && audio.currentTime > t && audio.currentTime < t + 6;
    }, seconds);
  }
  await playingAt(0);
  await page.locator('#audioToggle').click();
  const nextId = await page.evaluate(() => JSON.parse(localStorage.getItem('dh_audio_resume_v1')).id);
  assert.equal(nextId, featured[1].id);
  await checkSource(page.locator('#audioOrigin'), featured[1]);
  if (compact) await page.locator('#audioExpand').click();
  const nextPosition = Math.min(18, Math.floor(featured[1].duration/2));
  await page.locator('#audioProgress').fill(String(nextPosition));
  await page.locator('[data-audio-play]').first().click();
  await playingAt(30);
  await page.locator('#audioToggle').click();
  assert.equal(await page.locator('#audioRate').inputValue(), '1.5');
  if (compact) {
    await page.locator('#audioToggle').press('Escape');
    assert.equal(await page.locator('#audioExpand').getAttribute('aria-expanded'), 'false');
  }

  // Open the article without changing playback. Check actual media time,
  // including the speed restored by browser history on the return trip.
  const prior = await page.evaluate(() => localStorage.getItem('dh_audio_resume_v1'));
  media.length = 0;
  await page.locator('.audio-row h2 a').first().click();
  await page.locator('[data-tts-open]').waitFor();
  assert.equal(media.length, 0);
  assert.equal(await page.evaluate(() => localStorage.getItem('dh_audio_resume_v1')), prior);
  await page.locator('[data-tts-open]').click();
  await playingAt(30);
  await page.locator('[data-tts-open]').click();
  assert.equal(await page.locator('[data-tts-rate]').inputValue(), '1.5');
  await page.locator('[data-tts-rate]').selectOption('2');
  await page.locator('[data-tts-progress]').fill('12');
  await page.goBack({waitUntil:'load'});
  assert.equal(await page.locator('#audioRate').inputValue(), '2');
  await page.locator('#audioToggle').click();
  await playingAt(12);
  assert.equal(await page.locator('audio').evaluate(a => a.playbackRate), 2);
  await page.locator('#audioNext').click();
  await playingAt(nextPosition);
  await page.locator('#audioToggle').click();
  // The top Return control must restore the actual list entry as well as
  // the paused player. Loading a second page and filtering are distinct cases.
  async function returnFromTitle(index) {
    const ids = await shown(), url = page.url();
    const link = page.locator('.audio-row h2 a').nth(index);
    await link.evaluate(el => el.scrollIntoView({block:'center'}));
    const y = await page.evaluate(() => scrollY);
    media.length = 0;
    await link.click();
    await page.waitForURL(/\/e\/[^/]+\.html$/, {waitUntil:'load'});
    await page.locator('[data-smart-back]').click();
    await page.waitForURL(url, {waitUntil:'load'});
    await page.waitForFunction(id => document.activeElement.closest('.audio-row')?.dataset.audioId === id, ids[index]);
    assert.deepEqual(await shown(), ids);
    assert(Math.abs(await page.evaluate(() => scrollY) - y) < 5);
    assert(await page.locator('#audioElement').evaluate(el => el.paused));
    assert.equal(media.length, 0, 'Return does not fetch or autoplay an MP3');
    assert.equal(await page.evaluate(() => history.state?.datahotAudio), undefined);
  }
  if (await page.locator('#audioMore').isVisible()) {
    await page.locator('#audioMore').click();
    await returnFromTitle(20);
  }
  const sample = featured[0], query = sample.title.slice(0, 4);
  const mode = sample.mode === 'summary' ? 'summary' : 'source';
  await page.locator('[data-audio-category="' + sample.category + '"]').click();
  if (compact && !await page.locator('#audioSearch').isVisible()) await page.locator('#audioSearchToggle').click();
  await page.locator('#audioSearch').fill(query);
  await page.locator('#audioMode').selectOption(mode);
  await returnFromTitle(0);
  assert.equal(await page.locator('#audioSearch').inputValue(), query);
  assert.equal(await page.locator('#audioMode').inputValue(), mode);
  assert.equal(await page.locator('[data-audio-category="' + sample.category + '"]').getAttribute('aria-pressed'), 'true');

  for (const suffix of ['index.html','?q=Snowflake','#timeline']) {
    await page.goto(base+suffix, {waitUntil:'networkidle'});
    assert(!page.url().includes('audio.html'), 'Existing explicit reading route remains readable');
    await page.locator('#timeline .item').first().waitFor();
  }
  if (width === 390) await require('./reader-browser.cjs')(page, base);
  await require('./reader-browser.cjs').checkOrigin(page, base, width);
  await page.close();
};
