(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.DataHotTTS = api;
  if (root && root.document) api.boot(root);
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  var RESUME_KEY = "dh_audio_resume_v1", RATE_KEY = "datahot_tts_rate_v1";
  var RATES = [1, 1.2, 1.5, 2];

  function formatTime(value) {
    var seconds = Math.max(0, Math.floor(Number(value) || 0));
    return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
  }
  function safeRate(value) {
    var rate = Number(value);
    return RATES.includes(rate) ? rate : 1;
  }
  function checkpoint(value, duration) {
    // The published duration is rounded to whole seconds. A finished file
    // must restart on replay, including legacy checkpoints at its last frame.
    return Number.isFinite(value) && value > 0 && value < duration - 0.5 ? value : 0;
  }
  function readState(value) {
    try {
      var saved = JSON.parse(value);
      if (saved && typeof saved === "object" && !Array.isArray(saved)) return saved;
    } catch (_) {}
    return {};
  }
  function matches(record, item) {
    return record && record.id === item.id && record.audio === item.audio;
  }
  function restoreRecord(saved, items) {
    var item = items.find(function (entry) { return matches(saved, entry); });
    return item ? {item:item, position:checkpoint(saved.position, item.duration), rate:safeRate(saved.rate)} : null;
  }

  function restored(value, items) { return restoreRecord(readState(value), items); }

  // Keep the old single-track fields at the top level. Only unfinished
  // earlier tracks need extra space. No URL read from storage is ever played.
  function resumeStore(win) {
    var memory = {}, unavailable = false;
    function read() {
      if (!unavailable) {
        try { memory = readState(win.localStorage.getItem(RESUME_KEY)); }
        catch (_) { unavailable = true; }
      }
      return memory;
    }
    function entries(state) {
      return [state].concat(Array.isArray(state.earlier) ? state.earlier : []);
    }
    function rate() {
      var saved = read();
      if (saved.rate != null) return safeRate(saved.rate);
      try { return safeRate(win.localStorage.getItem(RATE_KEY)); }
      catch (_) { return 1; }
    }
    function position(item) {
      var found = entries(read()).find(function (record) { return matches(record, item); });
      return checkpoint(found && found.position, item.duration);
    }
    function save(item, seconds, speed) {
      var earlier = entries(read()).filter(function (r) {
        return r && r.id !== item.id && typeof r.id === "string" && typeof r.audio === "string" &&
          Number.isFinite(r.position) && r.position > 0;
      }).slice(0, 199).map(function (r) {
        return {id:r.id, audio:r.audio, position:r.position};
      });
      memory = {id:item.id, audio:item.audio, position:checkpoint(seconds, item.duration), rate:safeRate(speed), earlier:earlier};
      if (unavailable) return;
      try {
        win.localStorage.setItem(RESUME_KEY, JSON.stringify(memory));
        win.localStorage.setItem(RATE_KEY, String(memory.rate));
      } catch (_) { unavailable = true; }
    }
    function latest(items) {
      var resume = restoreRecord(read(), items);
      return resume && resume.item;
    }
    return {latest:latest, rate:rate, position:position, save:save};
  }

  // Both entry points use the same media lifecycle. Restoring a selection
  // updates only the UI. Assigning src waits for an explicit play action.
  function controller(win, audio, rate, progress, onChange, onEnd, onReturn) {
    var store = resumeStore(win);
    var item, pending = 0, loaded = false, wanted = false, failed = false, loading = false;
    var ticket = 0, lastSave = 0;
    function duration() { return loaded && Number.isFinite(audio.duration) ? audio.duration : item.duration; }
    function position() { return loaded ? audio.currentTime : pending; }
    function save(force) {
      if (!item || (!force && Date.now() - lastSave < 4000)) return;
      lastSave = Date.now();
      store.save(item, position(), rate.value);
    }
    function sync() {
      if (!item) return;
      var total = duration(), seconds = position();
      progress.max = total || 1;
      progress.value = seconds;
      progress.setAttribute("aria-valuetext", formatTime(seconds) + "，共 " + formatTime(total));
      var played = Math.min(100, 100 * seconds / (total || 1)) + "%";
      progress.style.setProperty("--played", played);
      onChange({
        wanted:wanted, loading:loading, failed:failed, position:seconds, duration:total, played:played,
        label:failed ? "重试" : wanted ? "暂停" : seconds > 0 ? "继续" : "播放",
        message:failed ? "暂时无法播放，请重试" : loading && wanted ? "正在加载…" : ""
      });
    }
    function pause() {
      if (!wanted) return;
      ++ticket;
      wanted = loading = false;
      audio.pause();
      save(true);
      sync();
    }
    function select(entry) {
      pause();
      ++ticket;
      item = entry;
      failed = loaded = loading = false;
      pending = store.position(item);
      rate.value = String(store.rate());
      // A fresh src is needed even on a BFCache return to the same file.
      if (audio.hasAttribute("src")) { audio.removeAttribute("src"); audio.load(); }
      audio.playbackRate = Number(rate.value);
      sync();
    }
    function fail() {
      if (!item || failed) return;
      ++ticket;
      pending = position();
      if (wanted) save(true);
      failed = true;
      loaded = wanted = loading = false;
      audio.pause();
      sync();
    }
    function play() {
      if (!item || wanted) return;
      var attempt = ++ticket;
      wanted = loading = true;
      try {
        if (failed || !audio.hasAttribute("src")) {
          failed = false;
          audio.src = item.src || item.audio;
          audio.playbackRate = Number(rate.value);
        }
        save(true);
        sync();
        var request = audio.play();
        if (request && request.catch) request.catch(function () {
          if (attempt === ticket && wanted) fail();
        });
      } catch (_) { fail(); }
    }
    function toggle() { if (wanted) pause(); else play(); }
    function seek(seconds) {
      if (!item) return;
      pending = Math.max(0, Math.min(seconds, duration()));
      if (loaded) audio.currentTime = pending;
      save(true);
      sync();
    }
    progress.addEventListener("input", function () { seek(Number(progress.value)); });
    rate.addEventListener("change", function () {
      audio.playbackRate = safeRate(rate.value);
      save(true);
    });
    audio.addEventListener("loadedmetadata", function () {
      loaded = true;
      if (pending > 0) audio.currentTime = checkpoint(pending, duration());
      audio.playbackRate = safeRate(rate.value);
      sync();
    });
    audio.addEventListener("timeupdate", function () {
      if (!loaded) return;
      sync();
      if (wanted) save(false);
    });
    audio.addEventListener("playing", function () {
      if (!wanted) { audio.pause(); return; }
      loading = false;
      sync();
    });
    audio.addEventListener("waiting", function () { if (wanted) { loading = true; sync(); } });
    audio.addEventListener("pause", function () { if (audio.paused && !audio.ended && !audio.error) pause(); });
    audio.addEventListener("error", fail);
    audio.addEventListener("ended", function () {
      var advance = wanted;
      wanted = loading = failed = false;
      pending = audio.currentTime = 0;
      save(true);
      sync();
      if (advance && onEnd) onEnd();
    });
    win.addEventListener("pagehide", pause);
    win.addEventListener("pageshow", function (event) {
      if (event.persisted) {
        if (onReturn) onReturn();
        else if (item) select(item);
      }
    });
    return {select:select, play:play, pause:pause, toggle:toggle, sync:sync,
      skip:function (delta) { if (item) seek(position() + delta); },
      latest:store.latest};
  }

  function boot(win) {
    var doc = win.document;
    var player = doc.querySelector("[data-tts-player]");
    if (!player) return null;
    var open = doc.querySelector("[data-tts-open]");
    var audio = player.querySelector("[data-tts-audio]");
    var progress = player.querySelector("[data-tts-progress]");
    var time = player.querySelector("[data-tts-time]");
    var status = player.querySelector("[data-tts-status]");
    var rate = player.querySelector("[data-tts-rate]");
    var label = open.querySelector("[data-tts-open-label]");
    var src = audio.dataset.src;
    var item = {id:player.dataset.id, audio:src.slice(3), src:src, duration:Number(player.dataset.duration)};
    var controls = controller(win, audio, rate, progress, function (state) {
      var action = state.label === "播放" ? "朗读" : state.label;
      label.textContent = action;
      open.setAttribute("aria-label", action);
      open.setAttribute("title", action);
      time.textContent = formatTime(state.position) + " / " + formatTime(state.duration);
      if (status.textContent !== state.message) status.textContent = state.message;
    });
    function toggle() {
      if (player.hidden) {
        player.hidden = false;
        open.setAttribute("aria-expanded", "true");
        controls.select(item);
      }
      controls.toggle();
    }
    open.addEventListener("click", toggle);
    return controls;
  }

  return {boot:boot, controller:controller, restored:restored, resumeStore:resumeStore,
    formatTime:formatTime, safeRate:safeRate, rates:RATES.slice()};
});
