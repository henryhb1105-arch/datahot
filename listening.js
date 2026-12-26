// Keep the playing media element in its original document. Only same-site,
// generated reader pages can be opened here, and only after the reader plays.
(function () {
  'use strict';
  // A standalone detail can become the playback host after leaving a list.
  // Its reader frame cannot see the previous document's history entry.
  // Transfer only that clicked view to this tab and consume it immediately.
  var VIEW_KEY = 'dh_listening_view_v1';
  function remember(win, href, state) {
    try {
      var target = new URL(href, win.location.href);
      if (target.origin !== win.location.origin || !/\/e\/[a-z0-9_-]+\.html$/i.test(target.pathname)) return;
      win.sessionStorage.setItem(VIEW_KEY, JSON.stringify({
        list:win.location.href, story:target.pathname, state:state, at:Date.now()
      }));
    } catch (_) { /* A storage restriction must never block a normal link. */ }
  }
  function previousList(win) {
    try {
      var saved = win.sessionStorage.getItem(VIEW_KEY);
      if (!saved) return null;
      win.sessionStorage.removeItem(VIEW_KEY);
      var value = JSON.parse(saved), from = new URL(value.list);
      from.hash = '';
      if (value.story === win.location.pathname && from.origin === win.location.origin &&
          from.href === win.document.referrer && Date.now() - value.at < 120000) return value;
    } catch (_) {}
    return null;
  }
  function mount(win, player) {
    var doc = win.document, history = win.history, initial = new URL(win.location.href);
    var story = doc.body.dataset.page === 'detail';
    var base = new URL(story ? '../' : './', initial), title = doc.title;
    var frame = doc.createElement('iframe'), onPage = false, focus, y = 0;
    var caption = doc.querySelector('.tabbar');
    var views = new Map();
    function key(url) { return url.pathname + url.search; }
    function keep(url, state) {
      if (!url || !state) return;
      if (views.size >= 8) views.delete(views.keys().next().value);
      views.set(key(url), state);
    }
    player.view = function (url) { return views.get(key(url)); };
    // Restore filters as soon as the list is built, but never measure a row
    // while the hidden reader still has a zero-width layout.
    player.whenVisible = function (child, restore) {
      if (child !== frame.contentDocument) return;
      if (frame.hidden) child.addEventListener('datahot:visible', restore, {once:true});
      else restore();
    };
    var entry = story && previousList(win);
    if (entry) {
      var listURL = readerURL(entry.list);
      keep(listURL, entry.state);
      // Audio can now start before detail.js has resolved the Back link.
      var back = doc.querySelector('[data-smart-back]');
      if (back && listURL) back.href = listURL.href;
    }
    win.DataHotListening.active = player;
    frame.id = 'listeningPage';
    frame.title = '边听边读';
    frame.hidden = true;
    var loadingBack = doc.createElement('button');
    loadingBack.type = 'button';
    loadingBack.className = 'listening-back';
    loadingBack.setAttribute('aria-label', '返回');
    loadingBack.textContent = '←';
    loadingBack.addEventListener('click', function () {
      loadingBack.disabled = true;
      history.back();
    });
    function space() {
      if (!story) return;
      var transport = doc.querySelector('.story-transport');
      doc.documentElement.style.setProperty('--audio-nav', (caption ? caption.getBoundingClientRect().height : 0) + 'px');
      doc.documentElement.style.setProperty('--audio-bar', (transport ? transport.getBoundingClientRect().height : 0) + 'px');
    }
    if (story && win.ResizeObserver) {
      var observer = new win.ResizeObserver(space);
      if (caption) observer.observe(caption);
      observer.observe(doc.querySelector('.story-transport'));
    }
    var links = Array.from(doc.querySelectorAll('.tabbar a, .more-sheet a, .sidebar a, .site-footer a'));
    var relative = links.map(function (a) { return a.getAttribute('href'); });
    function readerURL(href) {
      var url = new URL(href, base);
      if (url.origin !== base.origin || url.username || url.password || !url.pathname.startsWith(base.pathname)) return null;
      var path = url.pathname.slice(base.pathname.length);
      if (!path && (url.search || url.hash)) {
        url.pathname += 'index.html';
        return url;
      }
      if (!/^(?:(?:e|topics|cases|studies|products)\/)?[a-z0-9-]+\.html$/i.test(path)) return null;
      return url;
    }
    function highlight(path) {
      links.forEach(function (a) {
        var selected = new URL(a.href).pathname === path;
        if (selected) a.setAttribute('aria-current','page');
        else a.removeAttribute('aria-current');
        a.classList.toggle('on', selected);
      });
    }
    function navigate(url, traversing) {
      var audio = url.pathname === initial.pathname;
      if (!onPage && !audio) {
        focus = doc.activeElement;
        y = win.scrollY;
      }
      var previous = win.location.href;
      if (!frame.isConnected) doc.body.append(frame, loadingBack);
      if (!traversing && url.href !== previous) {
        if (onPage && !frame.hidden && frame.contentDocument) {
          history.replaceState({listening:true, readerY:frame.contentWindow.scrollY}, '', previous);
        }
        history.pushState({listening:true}, '', url.href);
      }
      onPage = !audio;
      links.forEach(function (a,i) {
        a.setAttribute('href', audio ? relative[i] : new URL(relative[i], base).href);
      });
      doc.body.classList.toggle('listening-open', onPage);
      // Never expose a partially parsed standalone page, including on the
      // first paint or when moving directly from one article to another.
      frame.hidden = true;
      loadingBack.hidden = audio;
      loadingBack.disabled = false;
      space();
      highlight(url.pathname);
      if (audio) {
        doc.title = title;
        frame.contentWindow.location.replace('about:blank');
        player.returned(url, traversing);
        win.scrollTo(0, y);
        if (focus && focus.isConnected) focus.focus({preventScroll:true});
      } else {
        player.collapse();
        frame.contentWindow.location.replace(url.href);
      }
    }
    function handle(event) {
      if ((!onPage && !player.playing()) || event.defaultPrevented || event.button > 0 ||
          event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      var a = event.target.closest('a[href]');
      var owner = event.target.ownerDocument;
      if (onPage && owner === frame.contentDocument && owner.defaultView.DataHotCaptureView &&
          event.target.closest('.item, [data-audio-id]')) {
        keep(readerURL(owner.URL), owner.defaultView.DataHotCaptureView(event.target));
      }
      var card = !a && !event.target.closest('button,details,summary') && event.target.closest('[data-link]');
      if (card && onPage && card.ownerDocument === frame.contentDocument) {
        var detail = readerURL(new URL(card.dataset.link, card.ownerDocument.URL));
        if (!detail) return;
        event.preventDefault();
        event.stopPropagation();
        navigate(detail, false);
        return;
      }
      if (!a || a.target === '_blank' || a.hasAttribute('download')) return;
      var url = readerURL(a.href);
      if (!url) return;
      if (onPage && a.hasAttribute('data-smart-back')) {
        event.preventDefault();
        history.back();
        return;
      }
      if (url.pathname === win.location.pathname && url.search === win.location.search && url.hash) {
        if (onPage && a.ownerDocument === frame.contentDocument) {
          // A local heading belongs to this article, not to a second page in
          // the outer Back stack. Preserve address-bar sharing of the anchor.
          var target = a.ownerDocument.getElementById(url.hash.slice(1));
          if (target) {
            event.preventDefault();
            if (target.tagName === 'DETAILS') target.open = true;
            target.scrollIntoView();
            frame.contentWindow.history.replaceState(null,'',url.href);
          }
        }
        return;
      }
      event.preventDefault();
      if (a.closest('.more-sheet')) doc.querySelector('[data-more-close]').click();
      if (url.href !== win.location.href) navigate(url, false);
    }
    function reflectPlayer() {
      if (!onPage || frame.hidden || !frame.contentDocument) return;
      var child = frame.contentDocument;
      var open = child.querySelector('[data-tts-open]');
      if (frame.contentWindow.DataHotAudioSync) frame.contentWindow.DataHotAudioSync();
      if (!open) return;
      var label = player.playing() && player.id() === child.body.dataset.eventId ? '暂停' : '朗读';
      open.setAttribute('aria-label', label);
      open.setAttribute('title', label);
      open.querySelector('[data-tts-open-label]').textContent = label;
    }
    function ready(child) {
      if (!onPage || !frame.hidden || loadingBack.disabled || !child || child !== frame.contentDocument) return;
      var url = readerURL(child.URL);
      if (!url || url.pathname !== win.location.pathname) return;
      if (url.pathname === initial.pathname) { navigate(url, false); return; }
      if (url.href !== win.location.href) history.replaceState(history.state, '', url.href);
      child.documentElement.classList.add('listening-child');
      var bar = child.querySelector('.tabbar');
      if (bar) bar.style.display = 'none';
      doc.title = frame.title = child.title;
      var readerY = history.state && history.state.readerY;
      if (readerY > 0 && !player.view(url)) frame.contentWindow.requestAnimationFrame(function () {
        if (child === frame.contentDocument) frame.contentWindow.scrollTo(0,readerY);
      });
      child.addEventListener('click', handle, true);
      var open = child.querySelector('[data-tts-open]');
      if (open) {
        open.addEventListener('click', function (event) {
          event.stopImmediatePropagation();
          event.preventDefault();
          var media = child.querySelector('[data-tts-audio]'), panel = child.querySelector('[data-tts-player]');
          if (!panel || !media) return;
          player.choose(child.body.dataset.eventId, {
            id:child.body.dataset.eventId, title:child.querySelector('h1').textContent,
            duration:Number(panel.dataset.duration), audio:media.dataset.src.replace(/^\.\.\//, '')
          });
          reflectPlayer();
        }, true);
      }
      // Keep visible filters and fragment links shareable, also after reload.
      var pane = frame.contentWindow, replace = pane.history.replaceState.bind(pane.history);
      function reflectURL() {
        if (onPage && child === frame.contentDocument && url.pathname === win.location.pathname && readerURL(child.URL)) {
          history.replaceState(history.state, '', child.URL);
        }
      }
      pane.history.replaceState = function () { replace.apply(null, arguments); reflectURL(); };
      pane.addEventListener('hashchange', reflectURL);
      loadingBack.hidden = true;
      frame.hidden = false;
      reflectPlayer();
      frame.focus({preventScroll:true});
      child.dispatchEvent(new pane.Event('datahot:visible'));
    }
    // The final deferred script runs before slow images finish. The load
    // fallback covers older cached pages without installing handlers twice.
    frame.dataHotReady = ready;
    frame.addEventListener('load', function () { ready(frame.contentDocument); });
    win.addEventListener('click', handle, true);
    win.addEventListener('popstate', function (event) {
      var url = readerURL(win.location.href);
      if (url && (onPage || event.state && event.state.listening)) navigate(url, true);
    });
    return reflectPlayer;
  }
  function host(win) {
    try { return win.parent !== win && win.parent.DataHotListening && win.parent.DataHotListening.active; }
    catch (_) { return null; }
  }
  window.DataHotListening = {mount:mount, host:host, remember:remember};
})();
