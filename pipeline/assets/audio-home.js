(function (root, factory) {
  'use strict';
  var api = factory(typeof module === 'object' && module.exports ? require('./tts-player.js') : root.DataHotTTS);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root && root.document) api.boot(root);
})(typeof globalThis !== 'undefined' ? globalThis : this, function (player) {
  'use strict';
  var PAGE_SIZE = 20, time = player.formatTime;
  function escape(value) { return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) { return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
  function filtered(items, query, mode, category) {
    var terms = String(query || '').toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);
    return items.filter(function (item) {
      if (category && category !== 'all' && item.category !== category) return false;
      return (mode === 'all' || (mode === 'source' ? item.mode !== 'summary' : item.mode === 'summary')) && terms.every(function (term) {
        return (item.title + ' ' + (item.shortTitle || '') + ' ' + item.summary + ' ' + item.source).toLocaleLowerCase().includes(term);
      });
    });
  }
  function timestamp(item) {
    if (item.dateNote) return '<span class="audio-date-note">' + escape(item.displayDate) + '</span>';
    return item.date ? '<time datetime="' + escape(item.date) + '" title="' + escape(item.dateInfo) + '" aria-label="' + escape(item.dateInfo) + '">' + escape(item.displayDate) + '</time>' : '';
  }
  function originalLink(item, source) {
    if (!item.original) return '';
    try {
      var url = new URL(item.original);
      if (!/^https?:$/.test(url.protocol) || url.username || url.password) return '';
    } catch (_) { return ''; }
    return '<a class="audio-original" href="' + escape(item.original) + '" target="_blank" rel="noopener noreferrer" aria-label="' +
      escape(item.source) + '原文：' + escape(item.title) + '">' +
      (source ? source + '<span class="audio-source-short">原文</span>' : '原文') + ' ↗</a>';
  }
  function row(item, index, lead) {
    var label = {business:'业务应用', technology:'技术实现', industry:'行业观察'}[item.category];
    var feature = lead && !index && !item.preview;
    var headline = feature && item.shortTitle ? escape(item.shortTitle).replace('谈企业', '谈<br>企业') : escape(item.title);
    var source = '<span class="audio-source">' + escape(item.source) + '</span>';
    var kicker = feature ? '<div class="audio-kicker">今日精选　/　' + label + timestamp(item) + '</div>' : '';
    return '<li class="audio-row' + (feature ? ' audio-lead' : '') + '" data-audio-id="' + escape(item.id) + '">' +
      '<svg class="audio-cover" aria-hidden="true" viewBox="0 0 100 112" preserveAspectRatio="xMidYMid slice"><use href="#art-' + (feature ? 'lead' : escape(item.category)) + '"/></svg>' +
      '<button class="audio-row-play" type="button" data-audio-play="' + escape(item.id) + '" aria-label="播放：' + escape(item.title) + '" aria-pressed="false">' +
      '<span class="audio-play-symbol" aria-hidden="true">▶</span></button>' +
      '<div class="audio-row-copy">' + kicker + '<h2><a href="' + escape(item.href) + '" aria-label="' + escape(item.title) + '">' + headline + '</a></h2>' +
      '<p class="audio-description">' + escape(item.summary) + '</p>' +
      '<div class="audio-row-meta"><span class="audio-topic">' + label + '</span><span class="audio-duration">' + time(item.duration) + '</span><span>' + escape(item.modeLabel) + '</span>' +
      (item.untranslated ? '<span>正文未翻译</span>' : '') + (feature ? '' : timestamp(item)) + (originalLink(item, source) || source) +
      (item.preview ? '<span>会议预告</span>' : '') + '</div></div></li>';
  }
  function boot(win) {
    var doc = win.document, container = doc.getElementById('audioHome');
    if (!container) return;
    var items;
    try { items = JSON.parse(doc.getElementById('audioCatalog').textContent); } catch (_) { return; }
    var list = doc.getElementById('audioList'), search = doc.getElementById('audioSearch'), more = doc.getElementById('audioMore'), empty = doc.getElementById('audioEmpty'), count = doc.getElementById('audioCount');
    var dock = doc.getElementById('audioDock'), audio = doc.getElementById('audioElement'), title = doc.getElementById('audioNowTitle'), status = doc.getElementById('audioStatus'), toggle = doc.getElementById('audioToggle'), next = doc.getElementById('audioNext'), progress = doc.getElementById('audioProgress'), rate = doc.getElementById('audioRate');
    var mode = doc.getElementById('audioMode'), category = 'all';
    var current = null, queue = [], limit = PAGE_SIZE, desired = false, failed = false;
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
    var controls = player.controller(win, audio, rate, progress, function (state) {
      if (!current) return;
      var changed = desired !== state.wanted || failed !== state.failed;
      desired = state.wanted;
      failed = state.failed;
      dock.classList.toggle('has-error', failed);
      dock.classList.toggle('is-playing', desired);
      dock.style.setProperty('--played', state.played);
      if (toggle.textContent !== state.label) {
        toggle.textContent = state.label;
        toggle.setAttribute('aria-label', failed ? '重试播放' : state.label);
      }
      if (status.textContent !== state.message) status.textContent = state.message;
      doc.getElementById('audioClock').textContent = time(state.position) + ' / ' + time(state.duration);
      doc.getElementById('audioElapsed').textContent = time(state.position);
      doc.getElementById('audioDuration').textContent = time(state.duration);
      if (changed) syncRows();
      if (win.navigator.mediaSession) { try { win.navigator.mediaSession.playbackState = desired && !state.loading ? 'playing' : 'paused'; } catch (_) {} }
    }, advance, restore);
    function render() {
      selectedFilters();
      var visible = results();
      // Finish the current track, then follow the current selection. A track
      // outside this selection precedes its first result.
      queue = visible.map(function (entry) { return entry.id; });
      next.disabled = !nextItem();
      var explore = unfiltered() && visible.length && !visible[0].preview;
      list.setAttribute('aria-label', (explore && !chronological ? '精选和主题之后，' : '') + '按原文或收录日期从新到旧排列，会议预告置后');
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
    function select(item, autoplay) {
      controls.pause();
      current = item;
      dock.hidden = false;
      doc.body.classList.add('audio-has-player');
      title.textContent = title.title = item.title;
      title.href = item.href;
      doc.getElementById('audioMiniTitle').textContent = item.shortTitle || item.title;
      expand.setAttribute('aria-description', item.title);
      doc.getElementById('audioOrigin').innerHTML = timestamp(item) + originalLink(item);
      doc.getElementById('audioNarration').textContent = item.mode === 'full' ? '' : item.modeLabel;
      controls.select(item);
      next.disabled = !nextItem();
      syncRows();
      if (win.navigator.mediaSession && win.MediaMetadata) { try { win.navigator.mediaSession.metadata = new win.MediaMetadata({title:item.title,artist:item.source,album:'DataHot'}); } catch (_) {} }
      if (autoplay) controls.play();
    }
    function restore() {
      var item = controls.latest(items);
      if (item) select(item, false);
      else if (current) {
        current = null;
        dock.hidden = true;
        doc.body.classList.remove('audio-has-player');
        syncRows();
      }
    }
    function advance() { var item = nextItem(); if (item) select(item, true); }
    list.addEventListener('click', function (event) {
      if (event.target.closest('#audioViewAll')) {
        chronological = !chronological; limit = PAGE_SIZE; render();
        doc.getElementById('audioViewAll').focus({preventScroll:true});
        list.scrollIntoView({block:'nearest'});
        return;
      }
      var button = event.target.closest('[data-audio-play]'); if (!button) return;
      var item = items.find(function (entry) { return entry.id === button.dataset.audioPlay; }); if (!item) return;
      if (current && current.id === item.id) { controls.toggle(); return; }
      queue = results().map(function (entry) { return entry.id; }); select(item, true);
    });
    toggle.addEventListener('click', controls.toggle);
    next.addEventListener('click', advance);
    function back() { controls.skip(-15); }
    doc.getElementById('audioBack').addEventListener('click', back);
    search.addEventListener('input', function () { limit = PAGE_SIZE; render(); });
    mode.addEventListener('change', function () { limit = PAGE_SIZE; render(); });
    var categories = Array.from(container.querySelectorAll('[data-audio-category]'));
    function selectCategory(value) {
      category = categories.some(function (entry) { return entry.dataset.audioCategory === value; }) ? value : 'all';
      categories.forEach(function (entry) { entry.setAttribute('aria-pressed', String(entry.dataset.audioCategory === category)); });
    }
    categories.forEach(function (button) { button.addEventListener('click', function () {
      selectCategory(button.dataset.audioCategory); chronological = false; limit = PAGE_SIZE; render();
    }); });
    more.addEventListener('click', function () { limit += PAGE_SIZE; render(); });

    // Save only this tab's list entry. Search terms stay out of URLs and
    // persistent storage; media position belongs to the exact-file player.
    doc.addEventListener('click', function (event) {
      var link = event.target.closest('#audioList h2 a, #audioNowTitle');
      if (!link || event.defaultPrevented || event.button > 0 ||
          event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      var row = link.closest('[data-audio-id]');
      var state = {
        q:search.value, category:category, mode:mode.value, chronological:chronological, limit:limit,
        filters:filters.getAttribute('aria-expanded') === 'true',
        expanded:expand.getAttribute('aria-expanded') === 'true',
        row:row && row.dataset.audioId, top:row && row.getBoundingClientRect().top, y:win.scrollY
      };
      try {
        win.history.replaceState(Object.assign({}, win.history.state, {datahotAudio:state}), '');
      } catch (_) { /* Native back remains available in restricted browsers. */ }
    });
    function restoreList(saved) {
      search.value = typeof saved.q === 'string' ? saved.q : '';
      mode.value = saved.mode;
      if (!mode.value) mode.value = 'all';
      selectCategory(saved.category);
      chronological = saved.chronological === true;
      limit = Number.isInteger(saved.limit) ? Math.max(PAGE_SIZE, Math.min(saved.limit, items.length)) : PAGE_SIZE;
      openFilters(saved.filters === true);
      openPlayer(saved.expanded === true);
    }
    var saved = win.history.state && win.history.state.datahotAudio;
    if (saved) restoreList(saved);
    render();
    restore();
    win.addEventListener('pageshow', function () {
      var entry = win.history.state && win.history.state.datahotAudio;
      if (!entry) return;
      // Consume the hand-off once. A later visit must not resurrect a cleared
      // search or move focus back to a previous story.
      try {
        var state = Object.assign({}, win.history.state);
        delete state.datahotAudio;
        win.history.replaceState(state, '');
      } catch (_) {}
      // The back/forward cache keeps the live DOM. A cold return has already
      // rebuilt the filtered list above. Wait for native scroll restoration.
      win.requestAnimationFrame(function () {
        reserveSpace();
        var row = Array.from(list.querySelectorAll('[data-audio-id]')).find(function (node) {
          return node.dataset.audioId === entry.row;
        });
        var link = row ? row.querySelector('h2 a') : !entry.row && !dock.hidden && title;
        if (link) link.focus({preventScroll:true});
        if (row && Number.isFinite(entry.top)) win.scrollBy(0, row.getBoundingClientRect().top - entry.top);
        else if (Number.isFinite(entry.y)) win.scrollTo(0, Math.max(0,entry.y));
      });
    });
    if (win.navigator.mediaSession) {
      [['play',controls.play],['pause',controls.pause],['nexttrack',advance],['seekbackward',back]].forEach(function (entry) { try { win.navigator.mediaSession.setActionHandler(entry[0], entry[1]); } catch (_) {} });
    }
  }
  return {time:time,filtered:filtered,restored:player.restored,row:row,boot:boot};
});
