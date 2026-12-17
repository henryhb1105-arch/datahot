(function (root, factory) {
  'use strict';
  var api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root && root.document) api.boot(root);
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  var STORAGE_KEY = 'dh_audio_resume_v1', PAGE_SIZE = 20;
  function escape(value) { return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) { return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
  function time(value) { var seconds = Math.max(0, Math.floor(Number(value) || 0)); return Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0'); }
  function filtered(items, query, mode, category) {
    var terms = String(query || '').toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);
    return items.filter(function (item) {
      if (category && category !== 'all' && item.category !== category) return false;
      return (mode === 'all' || (mode === 'source' ? item.mode !== 'summary' : item.mode === 'summary')) && terms.every(function (term) {
        return (item.title + ' ' + (item.shortTitle || '') + ' ' + item.summary + ' ' + item.source).toLocaleLowerCase().includes(term);
      });
    });
  }
  function restored(value, items) {
    try {
      var saved = JSON.parse(value), item = items.find(function (entry) { return entry.id === saved.id && entry.audio === saved.audio; });
      if (!item) return null;
      return {item:item, position:Math.max(0, Math.min(Number(saved.position) || 0, Math.max(0, item.duration - 1))), rate:[1, 1.2, 1.5, 2].includes(Number(saved.rate)) ? Number(saved.rate) : 1};
    } catch (_) { return null; }
  }
  function timestamp(item) {
    if (item.dateNote) return '<span class="audio-date-note">' + escape(item.displayDate) + '</span>';
    return item.date ? '<time datetime="' + escape(item.date) + '" title="' + escape(item.dateInfo) + '" aria-label="' + escape(item.dateInfo) + '">' + escape(item.displayDate) + '</time>' : '';
  }
  function originalLink(item) {
    if (!item.original) return '';
    try {
      var url = new URL(item.original);
      if (!/^https?:$/.test(url.protocol) || url.username || url.password) return '';
    } catch (_) { return ''; }
    return '<a class="audio-original" href="' + escape(item.original) + '" target="_blank" rel="noopener noreferrer" aria-label="' +
      '打开原文：' + escape(item.title) + '">原文 ↗</a>';
  }
  function row(item, index, lead) {
    var label = {business:'业务应用', technology:'技术实现', industry:'行业观察'}[item.category];
    var feature = lead && !index && !item.preview;
    var headline = feature && item.shortTitle ? escape(item.shortTitle).replace('谈企业', '谈<br>企业') : escape(item.title);
    var kicker = feature ? '<div class="audio-kicker">今日精选　/　' + label + timestamp(item) + '</div>' : '';
    return '<li class="audio-row' + (feature ? ' audio-lead' : '') + '" data-audio-id="' + escape(item.id) + '">' +
      '<svg class="audio-cover" aria-hidden="true" viewBox="0 0 100 112" preserveAspectRatio="xMidYMid slice"><use href="#art-' + (feature ? 'lead' : escape(item.category)) + '"/></svg>' +
      '<button class="audio-row-play" type="button" data-audio-play="' + escape(item.id) + '" aria-label="播放：' + escape(item.title) + '" aria-pressed="false">' +
      '<span class="audio-play-symbol" aria-hidden="true">▶</span></button>' +
      '<div class="audio-row-copy">' + kicker + '<h2><a href="' + escape(item.href) + '" aria-label="' + escape(item.title) + '">' + headline + '</a></h2>' +
      '<p class="audio-description">' + escape(item.summary) + '</p>' +
      '<div class="audio-row-meta"><span class="audio-topic">' + label + '</span><span class="audio-duration">' + time(item.duration) + '</span><span>' + escape(item.modeLabel) + '</span>' +
      (item.untranslated ? '<span>正文未翻译</span>' : '') + '<span class="audio-source">' + escape(item.source) + '</span>' + (feature ? '' : timestamp(item)) + originalLink(item) +
      (item.preview ? '<span>会议预告</span>' : '') + '<a class="audio-read" href="' + escape(item.href) + '">阅读</a></div></div></li>';
  }
  function boot(win) {
    var doc = win.document, container = doc.getElementById('audioHome');
    if (!container) return;
    var items;
    try { items = JSON.parse(doc.getElementById('audioCatalog').textContent); } catch (_) { return; }
    var list = doc.getElementById('audioList'), search = doc.getElementById('audioSearch'), more = doc.getElementById('audioMore'), empty = doc.getElementById('audioEmpty'), count = doc.getElementById('audioCount');
    var dock = doc.getElementById('audioDock'), audio = doc.getElementById('audioElement'), title = doc.getElementById('audioNowTitle'), status = doc.getElementById('audioStatus'), toggle = doc.getElementById('audioToggle'), next = doc.getElementById('audioNext'), progress = doc.getElementById('audioProgress'), rate = doc.getElementById('audioRate');
    var mode = doc.getElementById('audioMode'), category = 'all';
    var current = null, queue = [], limit = PAGE_SIZE, desired = false, loading = false, failed = false, savedPosition = 0, revision = 0, lastSave = 0, loaded = false;
    var filters = doc.getElementById('audioSearchToggle'), modeToggle = doc.getElementById('audioModeToggle'), clear = doc.getElementById('audioClear');
    var expand = doc.getElementById('audioExpand'), nav = doc.querySelector('.tabbar');
    var compact = win.matchMedia('(max-width: 700px), (max-width: 1199px) and (max-height: 500px)');
    function selectedFilters() {
      var active = [search.value.trim(), mode.value === 'all' ? '' : mode.options[mode.selectedIndex].text].filter(Boolean);
      clear.hidden = !active.length || filters.getAttribute('aria-expanded') === 'true';
      clear.firstElementChild.textContent = active.join(' · ');
    }
    function openFilters(open) {
      container.classList.toggle('is-searching', open);
      filters.setAttribute('aria-expanded', String(open));
      modeToggle.setAttribute('aria-expanded', String(open));
      selectedFilters();
    }
    filters.addEventListener('click', function () {
      var open = filters.getAttribute('aria-expanded') !== 'true';
      openFilters(open);
      if (open) search.focus();
    });
    modeToggle.addEventListener('click', function () {
      var open = modeToggle.getAttribute('aria-expanded') !== 'true';
      openFilters(open);
      if (open) mode.focus();
    });
    clear.addEventListener('click', function () {
      search.value = ''; mode.value = 'all'; limit = PAGE_SIZE; render(); filters.focus();
    });
    doc.getElementById('audioSearchPanel').addEventListener('keydown', function (event) {
      if (compact.matches && event.key === 'Escape' && !search.value) {
        openFilters(false); filters.focus();
      }
    });
    function openPlayer(open) {
      dock.classList.toggle('is-expanded', open);
      expand.setAttribute('aria-expanded', String(open));
      expand.setAttribute('aria-label', open ? '收起播放控制' : '展开播放控制');
    }
    expand.addEventListener('click', function () { openPlayer(!dock.classList.contains('is-expanded')); });
    dock.addEventListener('keydown', function (event) {
      if (compact.matches && event.key === 'Escape') { openPlayer(false); expand.focus(); }
    });
    // Reserve exactly the measured tab bar (including the safe area) and player.
    function reserveSpace() {
      var bottom = nav ? nav.getBoundingClientRect().height : 0;
      doc.documentElement.style.setProperty('--audio-nav', bottom + 'px');
      doc.documentElement.style.setProperty('--audio-bar', dock.getBoundingClientRect().height + 'px');
    }
    if (win.ResizeObserver) {
      var resize = new win.ResizeObserver(reserveSpace);
      resize.observe(dock, {box:'border-box'});
      if (nav) resize.observe(nav, {box:'border-box'});
    }
    win.addEventListener('resize', reserveSpace);
    reserveSpace();
    var chronological = false;
    var positions = container.dataset.order.split(',').map(Number);
    var featured = [];
    items.forEach(function (item, i) { featured[positions[i]] = item; });
    function unfiltered() { return !search.value.trim() && category === 'all' && mode.value === 'all'; }
    function results() {
      if (!chronological && unfiltered()) return featured;
      return filtered(items, search.value, mode.value, category);
    }
    function duration() { return Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : current ? current.duration : 0; }
    function position() { return loaded ? audio.currentTime || 0 : savedPosition; }
    function save(force) {
      if (!current || (!force && Date.now() - lastSave < 4000)) return;
      lastSave = Date.now();
      try { win.localStorage.setItem(STORAGE_KEY, JSON.stringify({id:current.id,audio:current.audio,position:position(),rate:Number(rate.value)})); } catch (_) {}
    }
    function nextItem() { var index = queue.indexOf(current && current.id); return index + 1 < queue.length ? items.find(function (item) { return item.id === queue[index + 1]; }) : null; }
    function syncRows() {
      list.querySelectorAll('[data-audio-play]').forEach(function (button) {
        var active = Boolean(current && button.dataset.audioPlay === current.id), playing = active && desired;
        button.closest('.audio-row').classList.toggle('is-current', active);
        var item = items.find(function (entry) { return entry.id === button.dataset.audioPlay; });
        button.setAttribute('aria-pressed', String(playing));
        button.setAttribute('aria-label', (playing ? '暂停：' : active && failed ? '重试：' : '播放：') + item.title);
        button.firstElementChild.textContent = playing ? 'Ⅱ' : '▶';
      });
    }
    function sync() {
      if (!current) return;
      dock.hidden = false; doc.body.classList.add('audio-has-player');
      title.textContent = current.title; title.href = current.href;
      doc.getElementById('audioMiniTitle').textContent = current.shortTitle || current.title;
      expand.setAttribute('aria-description', current.title);
      dock.classList.toggle('has-error', failed);
      dock.classList.toggle('is-playing', desired);
      dock.style.setProperty('--played', Math.min(100, 100 * position() / (duration() || 1)) + '%');
      toggle.textContent = desired ? '暂停' : failed ? '重试' : position() > 0 ? '继续' : '播放';
      toggle.setAttribute('aria-label', desired ? '暂停' : failed ? '重试播放' : '播放');
      status.textContent = failed ? '暂时无法播放，请重试' : loading && desired ? '正在加载…' : desired ? current.modeLabel + ' · 播放中' : position() >= duration() - 0.5 && duration() > 0 ? '已听完' : position() > 0 ? '已暂停 · 可继续' : current.modeLabel;
      next.disabled = !nextItem();
      progress.max = String(duration() || 1); progress.value = String(position());
      progress.setAttribute('aria-valuetext', time(position()) + '，共 ' + time(duration()));
      doc.getElementById('audioClock').textContent = time(position()) + ' / ' + time(duration());
      doc.getElementById('audioElapsed').textContent = time(position());
      doc.getElementById('audioDuration').textContent = time(duration());
      syncRows();
      if (win.navigator.mediaSession) { try { win.navigator.mediaSession.playbackState = desired && !loading ? 'playing' : 'paused'; } catch (_) {} }
    }
    function render() {
      selectedFilters();
      var visible = results();
      // Finish the current track, then follow the current selection. A track
      // outside this selection precedes its first result.
      queue = visible.map(function (entry) { return entry.id; });
      next.disabled = !nextItem();
      var explore = unfiltered() && visible.length && !visible[0].preview;
      container.classList.toggle('is-filtered', !unfiltered());
      list.innerHTML = visible.slice(0, limit).map(function (item, i) {
        var html = row(item, i, explore && !chronological);
        if (explore && !i && visible.length > 1) {
          var group = '<li class="audio-group"><strong>' + (chronological ? '全部音频' : '探索主题') +
            '</strong><button type="button" id="audioViewAll">' + (chronological ? '探索主题' : '查看全部') + '<span aria-hidden="true"> ›</span></button></li>';
          return chronological ? group + html : html + group;
        }
        return html;
      }).join('');
      count.textContent = visible.length + ' 篇'; more.hidden = visible.length <= limit; empty.hidden = visible.length > 0;
      if (!visible.length) empty.innerHTML = items.length ? '没有找到匹配的音频。试试其他关键词或筛选条件。' : '暂时没有可播放的音频。<a href="index.html">先读最新资讯</a>';
      syncRows();
    }
    function pause() { desired = false; audio.pause(); save(true); sync(); }
    function play() {
      if (!current) return;
      var ticket = revision; desired = true; loading = true;
      if (failed) { savedPosition = position(); failed = false; loaded = false; audio.load(); }
      sync();
      var request;
      try { request = audio.play(); } catch (_) { fail(); return; }
      if (request && request.then) request.then(function () {
        if (ticket !== revision) return;
        if (!desired) audio.pause(); else { loading = false; sync(); }
      }).catch(function (error) {
        if (ticket !== revision || !desired || error.name === 'AbortError') return;
        fail();
      });
    }
    function fail() { failed = true; desired = false; loading = false; audio.pause(); save(true); sync(); }
    function select(item, autoplay, positionValue) {
      save(true); desired = false; revision += 1; audio.pause(); current = item; failed = false; loading = false; loaded = false;
      doc.getElementById('audioOrigin').innerHTML = timestamp(item) + originalLink(item);
      savedPosition = Number(positionValue) || 0; audio.src = item.audio; audio.playbackRate = Number(rate.value); sync();
      if (win.navigator.mediaSession && win.MediaMetadata) { try { win.navigator.mediaSession.metadata = new win.MediaMetadata({title:item.title,artist:item.source,album:'DataHot'}); } catch (_) {} }
      save(true);
      if (autoplay) play();
    }
    function advance() { var item = nextItem(); if (item) select(item, true, 0); }
    list.addEventListener('click', function (event) {
      if (event.target.closest('#audioViewAll')) {
        chronological = !chronological; limit = PAGE_SIZE; render();
        doc.getElementById('audioViewAll').focus({preventScroll:true});
        list.scrollIntoView({block:'nearest'});
        return;
      }
      var button = event.target.closest('[data-audio-play]'); if (!button) return;
      var item = items.find(function (entry) { return entry.id === button.dataset.audioPlay; }); if (!item) return;
      if (current && current.id === item.id) { if (desired) pause(); else play(); return; }
      queue = results().map(function (entry) { return entry.id; }); select(item, true, 0);
    });
    toggle.addEventListener('click', function () { if (desired) pause(); else play(); });
    next.addEventListener('click', advance);
    doc.getElementById('audioBack').addEventListener('click', function () { savedPosition = Math.max(0, position() - 15); if (loaded) audio.currentTime = savedPosition; save(true); sync(); });
    progress.addEventListener('input', function () { savedPosition = Math.min(duration(), Math.max(0, Number(progress.value))); if (loaded) audio.currentTime = savedPosition; save(true); sync(); });
    rate.addEventListener('change', function () { audio.playbackRate = Number(rate.value); save(true); });
    audio.addEventListener('loadedmetadata', function () { loaded = true; if (savedPosition > 0) audio.currentTime = Math.min(savedPosition, duration()); audio.playbackRate = Number(rate.value); sync(); });
    audio.addEventListener('timeupdate', function () { sync(); save(false); });
    audio.addEventListener('playing', function () { if (!desired) { audio.pause(); return; } loading = false; failed = false; sync(); });
    audio.addEventListener('waiting', function () { if (desired) { loading = true; sync(); } });
    audio.addEventListener('pause', function () { if (!desired) sync(); });
    audio.addEventListener('error', fail);
    audio.addEventListener('ended', function () { var continuePlaying = desired; desired = false; save(true); if (continuePlaying && nextItem()) advance(); else sync(); });
    search.addEventListener('input', function () { limit = PAGE_SIZE; render(); });
    mode.addEventListener('change', function () { limit = PAGE_SIZE; render(); });
    container.querySelectorAll('[data-audio-category]').forEach(function (button) { button.addEventListener('click', function () {
      category = button.dataset.audioCategory; chronological = false; limit = PAGE_SIZE;
      container.querySelectorAll('[data-audio-category]').forEach(function (entry) { entry.setAttribute('aria-pressed', String(entry === button)); }); render();
    }); });
    more.addEventListener('click', function () { limit += PAGE_SIZE; render(); });
    win.addEventListener('pagehide', function () { save(true); pause(); });
    render();
    var resume;
    try { resume = restored(win.localStorage.getItem(STORAGE_KEY), items); } catch (_) {}
    if (resume) { rate.value = String(resume.rate); queue = results().map(function (entry) { return entry.id; }); select(resume.item, false, resume.position); }
    if (win.navigator.mediaSession) {
      [['play',play],['pause',pause],['nexttrack',advance],['seekbackward',function () { doc.getElementById('audioBack').click(); }]].forEach(function (entry) { try { win.navigator.mediaSession.setActionHandler(entry[0], entry[1]); } catch (_) {} });
    }
  }
  return {time:time,filtered:filtered,restored:restored,row:row,boot:boot};
});
