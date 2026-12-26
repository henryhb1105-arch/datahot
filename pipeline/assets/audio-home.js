(function (root, factory) {
  'use strict';
  var api = factory(typeof module === 'object' && module.exports ? require('./tts-player.js') : root.DataHotTTS);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root && root.document) api.boot(root);
})(typeof globalThis !== 'undefined' ? globalThis : this, function (player) {
  'use strict';
  var PAGE_SIZE = 20, time = player.formatTime;
  // Encoders may report extra padding. All labels prefer the catalog length.
  function durationLabel(seconds, mediaSeconds) { return time(Math.round(seconds || mediaSeconds)); }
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
  function dailyList(items, heard, today) {
    // Stay close to fifteen minutes, preserve whole tracks, favor unheard
    // first-hand material and mix sources. Bound the search on large catalogs.
    var candidates = items.filter(function (i) { return !i.preview && i.duration > 0; });
    var fresh = candidates.filter(function (i) { return !heard.has(i.audio); });
    var pool = (fresh.length ? fresh : candidates).slice(0, 20);
    var combinations = [];
    var newest = Math.floor(Date.parse(pool[0] && pool[0].date) / 86400000);
    function visit(selection, start, seconds) {
      if (selection.length) {
        var categories = new Set(selection.map(function (i) { return i.category; }));
        var sources = new Set(selection.map(function (i) { return i.source; }));
        var distant = selection.reduce(function (value, i) {
          return value + Math.min(120, Math.max(0,newest - Math.floor(Date.parse(i.date) / 86400000) || 0) * 4);
        }, 0);
        var cost = Math.abs(seconds - 900) + (selection.length - sources.size) * 80 +
          (categories.has('business') ? 0 : 110) + distant + (selection.length === 1 ? 50 : 0);
        combinations.push({tracks:selection, cost:cost});
      }
      if (selection.length === 3 || seconds >= 900) return;
      for (var i = start; i < pool.length; i++) {
        visit(selection.concat(pool[i]), i + 1, seconds + pool[i].duration);
      }
    }
    visit([], 0, 0);
    if (!combinations.length) return [];
    combinations.sort(function (a,b) {return a.cost-b.cost;});
    // Rotate distinct lineups every Shanghai day, within the same quality band.
    var best = combinations.filter(function (entry) {
      return entry.cost <= combinations[0].cost + 120;
    }).slice(0,7);
    return best[today % best.length].tracks;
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
  var categoryLabels = {business:'业务应用', technology:'技术实现', industry:'行业观察'};
  function coverName(item) {
    if (item.category !== 'technology') return item.category;
    if (/agent|智能体/i.test(item.title)) return 'agents';
    return /^[13579bdf]/i.test(item.id) ? 'ribbons' : 'technology';
  }
  function row(item, index, lead) {
    var label = categoryLabels[item.category];
    var feature = lead && !index && !item.preview;
    var headline = escape(feature && item.shortTitle ? item.shortTitle : item.title);
    if (headline.includes('：')) headline = '<span>' + headline.replace('：', '：</span><span>') + '</span>';
    var names = String(item.source || '').split('（');
    var source = '<span class="audio-source">' + escape(names.shift()) +
      (names.length ? '<span class="audio-source-detail">（' + escape(names.join('（')) + '</span>' : '') + '</span>';
    var recording = item.recording ? ' title="' + escape(item.recording) + '"' : '';
    var kicker = feature ? '<div class="audio-kicker"><strong>今日精选</strong><span>' + label + '</span><span>' + durationLabel(item.duration) + '</span></div>' : '';
    var dial = feature ? '<svg class="audio-dial" aria-hidden="true" viewBox="-80 -80 160 160"><use href="#radio-dial"/></svg>' : '';
    return '<li class="audio-row' + (feature ? ' audio-lead' : '') + '" data-audio-id="' + escape(item.id) + '">' +
      '<svg class="audio-cover" aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="xMidYMid slice"><use href="#art-' + escape(coverName(item)) + '"/></svg>' +
      '<button class="audio-row-play" type="button" data-audio-play="' + escape(item.id) + '" aria-label="播放：' + escape(item.title) + '" aria-pressed="false">' +
      '<span class="audio-play-symbol" aria-hidden="true">▶</span>' + dial + '</button>' +
      '<div class="audio-row-copy">' + kicker + '<h2><a href="' + escape(item.href) + '" aria-label="' + escape(item.title) + '">' + headline + '</a></h2>' +
      '<p class="audio-description">' + escape(item.summary) + '</p>' +
      '<div class="audio-row-meta"><span class="audio-topic">' + label + '</span><span class="audio-duration"' + recording + '>' + durationLabel(item.duration) + '</span><span>' + escape(item.modeLabel) + '</span>' +
      (item.untranslated ? '<span>正文未翻译</span>' : '') + timestamp(item) + (originalLink(item, source) || source) +
      (item.preview ? '<span>会议预告</span>' : '') + '</div></div></li>';
  }
  function boot(win) {
    var doc = win.document, container = doc.getElementById('audioHome');
    if (!container) return;
    var items;
    try { items = JSON.parse(doc.getElementById('audioCatalog').textContent); } catch (_) { return; }
    var list = doc.getElementById('audioList'), search = doc.getElementById('audioSearch'), more = doc.getElementById('audioMore'), empty = doc.getElementById('audioEmpty'), count = doc.getElementById('audioCount');
    var dock = doc.getElementById('audioDock'), audio = doc.getElementById('audioElement'), title = doc.getElementById('audioNowTitle'), status = doc.getElementById('audioStatus'), toggle = doc.getElementById('audioToggle'), next = doc.getElementById('audioNext'), progress = doc.getElementById('audioProgress'), rate = doc.getElementById('audioRate');
    var stage = doc.getElementById('audioStage'), toggleLabel = doc.getElementById('audioToggleLabel');
    var mode = doc.getElementById('audioMode'), category = 'all';
    var selection = doc.getElementById('audioSelection'), scenes = doc.getElementById('audioScenes');
    var base = new URL('./', win.location.href);
    var host = win.DataHotListening && win.DataHotListening.host(win);
    var heard = new Set(player.finished(win));
    var daily = dailyList(items, heard, Math.floor((Date.now()+8*3600000)/86400000));
    var week = (container.dataset.week || '').split(',').map(function (id) {
      return items.find(function (item) { return item.id === id; });
    }).filter(Boolean);
    var edition = '', scene = '', reflect = function () {};
    function total(tracks) { return time(tracks.reduce(function (sum, item) { return sum + item.duration; }, 0)); }
    function chooseList(name) {
      edition = name === 'week' && week.length ? 'week' : name === 'today' && daily.length ? 'today' : '';
      scene = ''; limit = PAGE_SIZE; chronological = false; selectCategory('all');
      search.value = ''; mode.value = 'all'; openFilters(false);
      render();
    }
    function changeList(name) {
      var url = new URL(win.location.href);
      if (name) url.searchParams.set('list', name);
      else url.searchParams.delete('list');
      win.history.replaceState(win.history.state, '', url.href);
      chooseList(name);
      win.scrollTo(0,0);
    }
    function resetList() {
      if (!edition) return;
      edition = '';
      var url = new URL(win.location.href);
      url.searchParams.delete('list'); win.history.replaceState(win.history.state, '', url.href);
    }
    doc.getElementById('audioResetSelection').addEventListener('click', function () {
      if (scene) { scene = ''; render(); }
      else changeList('');
    });
    doc.getElementById('audioPlaySelection').addEventListener('click', function () {
      var tracks = results();
      if (!tracks.length) return;
      queue = tracks.map(function (item) { return item.id; });
      if (host) {
        if (host.id() !== tracks[0].id || !host.playing()) remoteSelection(tracks[0]);
        return;
      }
      if (current && current.id === queue[0]) controls.play();
      else select(tracks[0], true);
    });
    var sceneOptions = Array.from(new Set(items.flatMap(function (item) {return item.scenes || [];})));
    scenes.innerHTML = sceneOptions.map(function (name) {
      return '<button type="button" data-scene="' + escape(name) + '" aria-pressed="false">' + escape(name) + '</button>';
    }).join('');
    scenes.addEventListener('click', function (event) {
      var button = event.target.closest('[data-scene]'); if (!button) return;
      scene = scene === button.dataset.scene ? '' : button.dataset.scene;
      limit = PAGE_SIZE; render();
    });
    var current = null, queue = [], limit = PAGE_SIZE, desired = false, failed = false;
    var filters = doc.getElementById('audioSearchToggle'), modeToggle = doc.getElementById('audioModeToggle'), clear = doc.getElementById('audioClear');
    var expand = doc.getElementById('audioExpand'), nav = doc.querySelector('.tabbar');
    var compact = win.matchMedia('(max-width: 879px), (max-height: 500px)');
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
    // Keep the featured row in the queue. Before playback it occupies the
    // player position. Once a host exists the same row belongs in the list.
    function placeLead() {
      var lead = container.querySelector('.audio-lead');
      if (!lead) return;
      if (current || host) {
        if (lead.parentNode !== list) list.insertBefore(lead, list.querySelector('.audio-row'));
      } else if (lead.parentNode !== stage) stage.appendChild(lead);
    }
    function condense() { stage.classList.toggle('is-compact', win.scrollY > 64); }
    win.addEventListener('scroll', condense, {passive:true});
    condense();
    // Reserve exactly the measured tab bar (including the safe area) and player.
    function reserveSpace() {
      var bottom = nav ? nav.getBoundingClientRect().height : 0;
      doc.documentElement.style.setProperty('--audio-nav', bottom + 'px');
      doc.documentElement.style.setProperty('--audio-bar', (dock.hidden ? stage : dock).getBoundingClientRect().height + 'px');
    }
    if (win.ResizeObserver) {
      var resize = new win.ResizeObserver(reserveSpace);
      resize.observe(dock, {box:'border-box'});
      resize.observe(stage, {box:'border-box'});
      if (nav) resize.observe(nav, {box:'border-box'});
    }
    win.addEventListener('resize', reserveSpace);
    reserveSpace();
    var chronological = false;
    var positions = container.dataset.order.split(',').map(Number);
    var featured = [];
    items.forEach(function (item, i) { featured[positions[i]] = item; });
    if (heard.size) {
      featured = featured.filter(function (item) {return !heard.has(item.audio) && !item.preview;})
        .concat(featured.filter(function (item) {return heard.has(item.audio) && !item.preview;}),
          featured.filter(function (item) {return item.preview;}));
    }
    function unfiltered() { return !edition && !search.value.trim() && category === 'all' && mode.value === 'all'; }
    function results() {
      if (!chronological && unfiltered()) return featured;
      var tracks = edition === 'week' ? week : edition === 'today' ? daily : items;
      return filtered(tracks, search.value, mode.value, category).filter(function (item) {
        return !scene || (item.scenes || []).includes(scene);
      });
    }
    function nextItem() { var index = queue.indexOf(current && current.id); return index + 1 < queue.length ? items.find(function (item) { return item.id === queue[index + 1]; }) : null; }
    function syncRows() {
      placeLead();
      container.querySelectorAll('[data-audio-play]').forEach(function (button) {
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
      if (toggleLabel.textContent !== state.label) {
        toggleLabel.textContent = state.label;
        toggle.setAttribute('aria-label', failed ? '重试播放' : state.label);
      }
      var stateLabel = doc.getElementById('audioState');
      var stateText = failed ? '播放失败' : desired ? '正在播放' : '已暂停';
      if (stateLabel.textContent !== stateText) stateLabel.textContent = stateText;
      if (status.textContent !== state.message) status.textContent = state.message;
      var elapsed = time(state.position), length = durationLabel(current.duration, state.duration);
      doc.getElementById('audioClock').textContent = elapsed + ' / ' + length;
      doc.getElementById('audioElapsed').textContent = elapsed;
      doc.getElementById('audioDuration').textContent = length;
      doc.getElementById('audioLength').textContent = length;
      progress.setAttribute('aria-valuetext', elapsed + '，共 ' + length);
      if (changed) { syncRows(); reflect(); }
      if (win.navigator.mediaSession) { try { win.navigator.mediaSession.playbackState = desired && !state.loading ? 'playing' : 'paused'; } catch (_) {} }
    }, advance, restore);
    function render() {
      selectedFilters();
      var visible = results();
      scenes.hidden = category !== 'business' || !sceneOptions.length;
      scenes.querySelectorAll('button').forEach(function (button) {
        button.setAttribute('aria-pressed', String(scene === button.dataset.scene));
      });
      selection.hidden = !edition && !scene;
      if (!selection.hidden) {
        doc.getElementById('audioSelectionName').textContent = scene || (edition === 'week' ? '本周精选' : '今日听单');
        doc.getElementById('audioSelectionTime').textContent = total(visible);
        doc.getElementById('audioPlaySelection').disabled = !visible.length;
      }
      // Finish the current track, then follow the current selection. A track
      // outside this selection precedes its first result.
      queue = visible.map(function (entry) { return entry.id; });
      if (host) host.queue(visible);
      next.disabled = !nextItem();
      var explore = unfiltered() && visible.length && !visible[0].preview;
      list.setAttribute('aria-label', edition ? (edition === 'week' ? '本周精选' : '今日听单') : (explore && !chronological ? '精选和主题之后，' : '') + '按原文或收录日期从新到旧排列，会议预告置后');
      container.classList.toggle('is-filtered', !unfiltered());
      stage.replaceChildren();
      list.innerHTML = visible.slice(0, limit).map(function (item, i) {
        var html = row(item, i, explore && !chronological);
        if (explore && !i && visible.length > 1) {
          var chooser = !chronological && daily.length ? '<button id="audioDaily" type="button">今日听单 · <span>' + total(daily) + '</span></button>' +
            (week.length ? '<button type="button" id="audioWeek">本周精选</button>' : '') : '<strong>全部音频</strong>';
          var group = '<li class="audio-group">' + chooser +
            '<button type="button" id="audioViewAll">' + (chronological ? '探索主题' : '查看全部') + '<span aria-hidden="true"> ›</span></button></li>';
          return group + html;
        }
        return html;
      }).join('');
      count.textContent = visible.length + ' 篇'; more.hidden = visible.length <= limit; empty.hidden = visible.length > 0;
      if (!visible.length) empty.innerHTML = items.length ? '没有找到匹配的音频。试试其他关键词或筛选条件。' : '暂时没有可播放的音频。<a href="index.html">先读最新资讯</a>';
      syncRows();
    }
    function remoteSelection(item) {
      host.choose(item.id, item, results());
      win.DataHotAudioSync();
    }
    function select(item, autoplay) {
      if (host) { remoteSelection(item); return; }
      controls.pause();
      current = item;
      dock.hidden = false;
      doc.body.classList.add('audio-has-player');
      doc.getElementById('audioArtwork').setAttribute('href', '#art-' + coverName(item));
      title.textContent = title.title = item.title;
      title.href = new URL(item.href, base).href;
      doc.getElementById('audioMiniTitle').textContent = item.shortTitle || item.title;
      expand.setAttribute('aria-description', item.title);
      doc.getElementById('audioOrigin').innerHTML = timestamp(item) + originalLink(item);
      doc.getElementById('audioCategory').textContent = categoryLabels[item.category];
      doc.getElementById('audioSummary').textContent = item.summary;
      var narration = doc.getElementById('audioNarration');
      narration.textContent = item.modeLabel;
      narration.title = item.recording || '';
      controls.select(Object.assign({}, item, {src:new URL(item.audio,base).href}));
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
    container.addEventListener('click', function (event) {
      if (event.target.closest('#audioDaily, #audioWeek')) {
        changeList(event.target.closest('#audioWeek') ? 'week' : 'today');
        doc.getElementById('audioPlaySelection').focus({preventScroll:true}); return;
      }
      if (event.target.closest('#audioViewAll')) {
        chronological = !chronological; limit = PAGE_SIZE; render();
        doc.getElementById('audioViewAll').focus({preventScroll:true});
        list.scrollIntoView({block:'nearest'});
        return;
      }
      var button = event.target.closest('[data-audio-play]'); if (!button) return;
      var item = items.find(function (entry) { return entry.id === button.dataset.audioPlay; }); if (!item) return;
      if (host) { remoteSelection(item); return; }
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
      resetList(); scene = ''; selectCategory(button.dataset.audioCategory); chronological = false; limit = PAGE_SIZE; render();
    }); });
    more.addEventListener('click', function () { limit += PAGE_SIZE; render(); });

    // Keep list context tab-local. Media position belongs to the exact-file player.
    win.DataHotCaptureView = function (link) {
      var row = link.closest('[data-audio-id]');
      var state = {
        q:search.value, category:category, mode:mode.value, edition:edition, scene:scene, chronological:chronological, limit:limit,
        filters:filters.getAttribute('aria-expanded') === 'true',
        expanded:expand.getAttribute('aria-expanded') === 'true',
        row:row && row.dataset.audioId, top:row && row.getBoundingClientRect().top, y:win.scrollY
      };
      return {datahotAudio:state};
    };
    doc.addEventListener('click', function (event) {
      var link = event.target.closest('#audioHome h2 a, #audioNowTitle');
      if (!link || event.defaultPrevented || event.button > 0 ||
          event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      var view = win.DataHotCaptureView(link);
      if (win.DataHotListening) win.DataHotListening.remember(win, link.href, view);
      try {
        win.history.replaceState(Object.assign({}, win.history.state, view), '');
      } catch (_) { /* Native back remains available in restricted browsers. */ }
    });
    function restoreList(saved) {
      search.value = typeof saved.q === 'string' ? saved.q : '';
      mode.value = saved.mode;
      if (!mode.value) mode.value = 'all';
      selectCategory(saved.category);
      scene = sceneOptions.includes(saved.scene) ? saved.scene : '';
      edition = ['today','week'].includes(saved.edition) ? saved.edition : '';
      chronological = saved.chronological === true;
      limit = Number.isInteger(saved.limit) ? Math.max(PAGE_SIZE, Math.min(saved.limit, items.length)) : PAGE_SIZE;
      openFilters(saved.filters === true);
      openPlayer(saved.expanded === true);
    }
    function restorePosition(entry) {
      win.requestAnimationFrame(function () {
        reserveSpace();
        var row = Array.from(container.querySelectorAll('[data-audio-id]')).find(function (node) {
          return node.dataset.audioId === entry.row;
        });
        var link = row ? row.querySelector('h2 a') : !entry.row && !dock.hidden && title;
        if (link) link.focus({preventScroll:true});
        if (row && Number.isFinite(entry.top)) win.scrollBy(0, row.getBoundingClientRect().top - entry.top);
        else if (Number.isFinite(entry.y)) win.scrollTo(0, Math.max(0,entry.y));
      });
    }
    var previous = host ? host.view(win.location) : win.history.state;
    var saved = previous && previous.datahotAudio;
    if (saved) { restoreList(saved); render(); }
    else chooseList(new URL(win.location.href).searchParams.get('list'));
    if (host) {
      win.DataHotAudioSync = function () {
        current = items.find(function (entry) {return entry.id === host.id();});
        desired = host.playing(); syncRows();
      };
      win.DataHotAudioSync();
      if (saved && host.whenVisible) host.whenVisible(doc, function () { restorePosition(saved); });
      else if (saved) restorePosition(saved);
      return;
    }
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
      restorePosition(entry);
    });
    if (win.DataHotListening) reflect = win.DataHotListening.mount(win, {
      playing:function () { return desired; },
      id:function () { return current && current.id; },
      choose:function (id) {
        var item = items.find(function (entry) { return entry.id === id; });
        if (!item) return;
        if (current && current.id === id) controls.toggle();
        else select(item, true);
      },
      collapse:function () {openPlayer(false);},
      returned:function (url, traversing) {
        var target = url.searchParams.get('list') || '';
        if (target !== edition && (traversing || target)) chooseList(target);
      }
    });
    if (win.navigator.mediaSession) {
      [['play',controls.play],['pause',controls.pause],['nexttrack',advance],['seekbackward',back]].forEach(function (entry) { try { win.navigator.mediaSession.setActionHandler(entry[0], entry[1]); } catch (_) {} });
    }
  }
  return {time:time,durationLabel:durationLabel,dailyList:dailyList,filtered:filtered,restored:player.restored,row:row,boot:boot};
});
