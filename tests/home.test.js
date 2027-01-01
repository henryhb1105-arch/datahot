"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const home = require("../pipeline/assets/home.js");
const detail = require("../pipeline/assets/detail.js");

test("freshness is based on the successful data timestamp and tolerates clock skew", () => {
  const generated = "2026-09-16T01:02:09+08:00";
  const now = Date.parse(generated);
  assert.equal(home.freshnessLabel(generated, now + 23 * 3600000), "");
  assert.equal(home.freshnessLabel(generated, now + 72 * 3600000), " · 已 3 天未更新");
  assert.equal(home.freshnessLabel(generated, now - 3600000), "");
  assert.equal(home.freshnessLabel("invalid", now), "");
});

function event(id, topic = "Agent", source = "Source") {
  return {
    event_id: id.toString(16).padStart(12, "0"), zh_title: `Title ${id}`,
    zh_summary: id === 2 ? "semantic layer" : "summary", reason: "reason",
    category: "platform", category_label: "平台", vendors: [], topics: [topic],
    heat: 50, star: false, published: "2026-08-11T12:00:00+08:00",
    first_seen: "2026-08-11T12:00:00+08:00", items: [{ source }]
  };
}

test("URL state preserves query, topic, category, editorial view and page", () => {
  const state = home.stateFromSearch("?q=semantic&topic=组织人才&category=insight&page=3");
  assert.deepEqual(state, { q: "semantic", topic: "组织人才", category: "insight", editorial: false, page: 3 });
  assert.equal(home.searchForState(state), "?q=semantic&topic=%E7%BB%84%E7%BB%87%E4%BA%BA%E6%89%8D&category=insight&page=3");
  assert.equal(home.stateFromSearch("?category=unknown").category, "");
  const editorial = home.stateFromSearch("?q=context&view=editor&topic=Data+Agent&category=agent&page=2");
  assert.deepEqual(editorial, { q: "context", topic: "all", category: "", editorial: true, page: 2 });
  assert.equal(home.searchForState(editorial), "?q=context&view=editor&page=2");
});

test("home position belongs to the current history entry and matching filter state", () => {
  const state = { q: "", topic: "Data Agent", category: "", page: 3 };
  const historyState = home.historyStateWithSnapshot(
    { unrelated: "kept" }, state,
    { y: 1480, anchor: "00abc123def0", anchorOffset: 92 }
  );
  assert.equal(historyState.unrelated, "kept");
  assert.deepEqual(home.snapshotFromHistory(historyState, state), {
    version: 1,
    search: "?topic=Data+Agent&page=3",
    page: 3,
    y: 1480,
    anchor: "00abc123def0",
    anchorOffset: 92
  });
  assert.equal(home.snapshotFromHistory(historyState, { ...state, topic: "实时分析" }), null);
  assert.equal(home.snapshotFromHistory(null, state), null);
});

test("mobile back-to-top appears only after a meaningful scroll distance", () => {
  assert.equal(home.shouldShowBackToTop(720, 400), false);
  assert.equal(home.shouldShowBackToTop(721, 400), true);
  assert.equal(home.shouldShowBackToTop(1266, 844), false);
  assert.equal(home.shouldShowBackToTop(1267, 844), true);
});

test("home-top request is one-shot and safe when storage is unavailable", () => {
  const values = new Map([["datahotForceHomeTop", "1"]]);
  const sessionStorage = {
    getItem: (key) => values.get(key) || null,
    removeItem: (key) => values.delete(key)
  };
  assert.equal(home.consumeHomeTopRequest({ sessionStorage }), true);
  assert.equal(home.consumeHomeTopRequest({ sessionStorage }), false);
  assert.equal(home.consumeHomeTopRequest({
    get sessionStorage() { throw new Error("blocked"); }
  }), false);
});

test("scroll behavior honors reduced motion and modified clicks remain native", () => {
  assert.equal(home.preferredScrollBehavior({ matchMedia: () => ({ matches: false }) }), "smooth");
  assert.equal(home.preferredScrollBehavior({ matchMedia: () => ({ matches: true }) }), "auto");
  assert.equal(home.isPlainPrimaryClick({ button: 0 }), true);
  assert.equal(home.isPlainPrimaryClick({ button: 0, metaKey: true }), false);
  assert.equal(home.isPlainPrimaryClick({ button: 1 }), false);
});

test("saved home position is eligible only for browser history traversal", () => {
  assert.equal(home.shouldRestoreInitialSnapshot({
    performance: { getEntriesByType: () => [{ type: "back_forward" }] }
  }), true);
  assert.equal(home.shouldRestoreInitialSnapshot({
    performance: { getEntriesByType: () => [{ type: "reload" }] }
  }), false);
  assert.equal(home.shouldRestoreInitialSnapshot({
    performance: { getEntriesByType: () => [{ type: "navigate" }] }
  }), false);
  assert.equal(home.shouldRestoreInitialSnapshot({
    performance: { navigation: { type: 2 } }
  }), true);
});

function scrollRestoreWindow(type) {
  const timeline = {
    innerHTML: "STATIC TIMELINE",
    querySelectorAll: () => [],
    addEventListener() {}
  };
  const state = home.historyStateWithSnapshot(
    { unrelated: "kept" },
    { q: "", topic: "all", category: "", page: 1 },
    { y: 1480, anchor: "", anchorOffset: 0 }
  );
  const scrollCalls = [];
  const win = {
    document: {
      getElementById: (id) => id === "homeDataConfig"
        ? { dataset: { pageSize: "20", total: "3", liteUrl: "data/latest-lite.json" } }
        : (id === "timeline" ? timeline : (id === "rCount" ? { textContent: "3" } : null)),
      querySelectorAll: () => [],
      addEventListener() {},
      activeElement: null
    },
    location: { href: "https://example.com/datahot/index.html", search: "", pathname: "/datahot/index.html", hash: "" },
    history: {
      state,
      scrollRestoration: "auto",
      replaceState(next, _title, url) { this.state = next; this.url = url; }
    },
    performance: { getEntriesByType: () => [{ type }] },
    requestAnimationFrame(callback) { callback(); },
    addEventListener() {},
    matchMedia: () => ({ matches: false }),
    scrollY: 0,
    innerHeight: 844,
    scrollTo(...args) { scrollCalls.push(args); }
  };
  return { win, scrollCalls };
}

test("reload discards stale detail-return position while back-forward restores it", () => {
  const reload = scrollRestoreWindow("reload");
  home.boot(reload.win);
  assert.deepEqual(reload.scrollCalls, []);
  assert.equal(reload.win.history.state.datahotHome, undefined);
  assert.equal(reload.win.history.state.unrelated, "kept");

  const back = scrollRestoreWindow("back_forward");
  home.boot(back.win);
  assert.deepEqual(back.scrollCalls, [[0, 1480]]);
});

test("detail return accepts same-site reading entries and keeps home intent separate", () => {
  const current = "https://example.com/datahot/e/89e262591ce7.html";
  assert.equal(detail.shouldUseHistoryBack(
    "https://example.com/datahot/index.html?topic=Data+Agent&page=3", current, 4
  ), true);
  assert.equal(detail.shouldUseHistoryBack("https://example.com/datahot/", current, 2), true);
  for (const page of ["audio.html", "audio.html?qa=1", "hot.html", "for-me.html", "favorites.html", "cases.html", "cases/compare.html"]) {
    assert.equal(detail.shouldUseHistoryBack("https://example.com/datahot/" + page, current, 4), true);
    assert.equal(detail.shouldUseHistoryBack("https://example.com/datahot/" + page, current, 4, true), false);
  }
  for (const retired of ["sources.html", "topics.html", "topics/data-agent.html"]) {
    assert.equal(detail.shouldUseHistoryBack("https://example.com/datahot/" + retired, current, 4), false);
  }
  assert.equal(detail.shouldUseHistoryBack("https://outside.example/article", current, 4), false);
  assert.equal(detail.shouldUseHistoryBack("https://example.com/datahot/index.html", current, 1), false);
  assert.equal(detail.shouldUseHistoryBack("", current, 4), false);
  for (const source of ["https://example.com/datahot/weekly/2026-W48.html", "https://example.com/datahot/weekly.html", "https://example.com/other/hot.html", "https://example.com/datahot/e/other.html", "https://example.com/datahot/redirect.html?url=https://outside.example", "https://user:password@example.com/datahot/hot.html", "javascript:alert(1)", "/datahot/hot.html"]) {
    assert.equal(detail.readingReturnUrl(source, current), "");
  }
  assert.equal(detail.readingReturnUrl("https://example.com/datahot/index.html?q=SchemaAdvisor&category=agent", current), "https://example.com/datahot/index.html?q=SchemaAdvisor&category=agent");
});

function detailReturnWindow(referrer, historyLength = 4) {
  const listeners = {}, clickHandlers = {}, timers = new Map();
  let backCalls = 0, timerId = 0;
  const links = ["back", "home"].map(kind => ({
    href: "https://example.com/datahot/index.html",
    hasAttribute: name => kind === "back" && name === "data-smart-back",
    addEventListener: (name, callback) => { if (name === "click") clickHandlers[kind] = callback; }
  }));
  const win = {
    document: { referrer, querySelectorAll: () => links },
    location: { href: "https://example.com/datahot/e/abc123.html#articleBodyTitle", pathname: "/datahot/e/abc123.html", assign(url) { this.assigned = url; } },
    history: { length: historyLength, back() { backCalls++; } },
    addEventListener: (name, handler) => { listeners[name] = handler; },
    setTimeout: callback => { timers.set(++timerId, callback); return timerId; },
    clearTimeout: id => timers.delete(id)
  };
  detail.boot(win);
  return { win, links, listeners, clickHandlers, timers, backCalls: () => backCalls };
}

test("an audio article returns to its library without repurposing Latest", () => {
  const referrer = "https://example.com/datahot/audio.html?qa=1";
  const ctx = detailReturnWindow(referrer);
  assert.equal(ctx.links[0].href, referrer);
  assert.equal(ctx.links[1].href, "https://example.com/datahot/index.html");
  ctx.clickHandlers.home({ preventDefault() { assert.fail("latest must remain a home link"); } });
  ctx.clickHandlers.back({ preventDefault() {} });
  assert.equal(ctx.backCalls(), 1);
  for (const bad of ["https://outside.example/datahot/audio.html", "https://example.com/other/audio.html"]) {
    assert.equal(detailReturnWindow(bad).links[0].href, "https://example.com/datahot/index.html");
  }
});

test("filtered reading cards stop at a complete sentence without shortening pending publisher copy", () => {
  const lead = "上新了。数据湖支持多种分析引擎，团队可以从同一份数据里验证结论。";
  const article = {...event(1), zh_summary:lead + "详情里还有相关技术说明。"};
  assert.ok(home.renderTimeline([article]).includes('<p class="sum">' + lead + '</p>'));
  const pending = {...article, enrichment_status:"pending"};
  assert.ok(home.renderTimeline([pending]).includes('<p class="sum">' + pending.zh_summary + '</p>'));
});

test("top return traverses article hash entries one at a time and latest stays a home link", () => {
  const context = detailReturnWindow("https://example.com/datahot/hot.html");
  assert.equal(context.links[0].href, "https://example.com/datahot/hot.html");
  assert.equal(context.links[1].href, "https://example.com/datahot/index.html");
  context.clickHandlers.home({ preventDefault() { assert.fail("latest must remain a home link"); } });
  assert.equal(context.backCalls(), 0);
  context.clickHandlers.back({ preventDefault() {} });
  assert.equal(context.backCalls(), 1);
  context.listeners.popstate();
  assert.equal(context.backCalls(), 2);
  context.listeners.popstate();
  assert.equal(context.backCalls(), 3);
  context.listeners.pagehide();
  assert.equal(context.timers.size, 0);
  context.listeners.pageshow();
  context.listeners.popstate();
  assert.equal(context.backCalls(), 3, "restored detail must not keep traversing");
});

test("detail new-tab and exhausted fragment history use a validated source without storage", () => {
  const source = "https://example.com/datahot/favorites.html?q=agent";
  const newTab = detailReturnWindow(source, 1);
  assert.equal(newTab.links[0].href, source);
  newTab.clickHandlers.back({ preventDefault() { assert.fail("new tab uses its safe href"); } });
  assert.equal(newTab.backCalls(), 0);
  const fragmentsOnly = detailReturnWindow(source, 3);
  fragmentsOnly.clickHandlers.back({ preventDefault() {} });
  [...fragmentsOnly.timers.values()][0]();
  assert.equal(fragmentsOnly.win.location.assigned, source);
  const external = detailReturnWindow("https://outside.example/article");
  assert.equal(external.links[0].href, "https://example.com/datahot/index.html");
  external.clickHandlers.back({ preventDefault() { assert.fail("external source retains static fallback"); } });
  assert.equal(external.backCalls(), 0);
});

test("detail reading progress is clamped to the article body", () => {
  assert.equal(detail.readingProgress(50, 100, 1000, 500), 0);
  assert.equal(detail.readingProgress(350, 100, 1000, 500), 0.5);
  assert.equal(detail.readingProgress(900, 100, 1000, 500), 1);
  assert.equal(detail.readingProgress(100, 100, 300, 500), 1);
});

test("detail table hint appears only for an unscrolled overflowing table", () => {
  assert.deepEqual(detail.tableScrollState(0, 360, 496), {
    overflow: true, scrolled: false, atEnd: false
  });
  assert.deepEqual(detail.tableScrollState(12, 360, 496), {
    overflow: true, scrolled: true, atEnd: false
  });
  assert.deepEqual(detail.tableScrollState(136, 360, 496), {
    overflow: true, scrolled: true, atEnd: true
  });
  assert.deepEqual(detail.tableScrollState(0, 500, 496), {
    overflow: false, scrolled: false, atEnd: true
  });
});

test("smart detail return prevents the fallback link and goes back once", () => {
  const clickHandlers = [];
  let backCalls = 0;
  let prevented = false;
  const links = [0, 1, 2, 3].map(() => ({
    addEventListener: (name, handler) => { if (name === "click") clickHandlers.push(handler); }
  }));
  detail.boot({
    document: {
      referrer: "https://example.com/datahot/index.html?topic=Data+Agent&page=3",
      querySelectorAll: () => links
    },
    location: { href: "https://example.com/datahot/e/89e262591ce7.html" },
    history: { length: 3, back: () => { backCalls += 1; } }
  });
  assert.equal(clickHandlers.length, 4);
  clickHandlers[2]({ preventDefault: () => { prevented = true; } });
  assert.equal(prevented, true);
  assert.equal(backCalls, 1);
});

test("smart detail return preserves normal new-tab and modified clicks", () => {
  let clickHandler = null;
  let backCalls = 0;
  detail.boot({
    document: {
      referrer: "https://example.com/datahot/index.html?topic=Data+Agent",
      querySelectorAll: () => [{ addEventListener: (_name, handler) => { clickHandler = handler; } }]
    },
    location: { href: "https://example.com/datahot/e/89e262591ce7.html" },
    history: { length: 3, back: () => { backCalls += 1; } }
  });
  clickHandler({ metaKey: true, preventDefault: () => assert.fail("must not prevent") });
  clickHandler({ button: 1, preventDefault: () => assert.fail("must not prevent") });
  assert.equal(backCalls, 0);
});

test("pagination and filtering operate on lite metadata", () => {
  const events = [event(1), event(2, "BI"), event(3, "BI")];
  const result = home.visibleEvents(events, { q: "semantic", topic: "BI", page: 1 }, 1);
  assert.equal(result.filtered.length, 1);
  assert.equal(result.visible[0].event_id, events[1].event_id);
  const page2 = home.visibleEvents(events, { q: "", topic: "BI", page: 2 }, 1);
  assert.equal(page2.visible.length, 2);
});

test("category and topic filters compose before progressive pagination", () => {
  const insight = event(10, "组织人才");
  insight.category = "insight";
  const otherInsight = event(11, "风险管理");
  otherInsight.category = "insight";
  const technical = event(12, "组织人才");
  const result = home.visibleEvents(
    [insight, otherInsight, technical],
    { q: "", topic: "组织人才", category: "insight", page: 1 },
    20
  );
  assert.deepEqual(result.filtered.map((item) => item.event_id), [insight.event_id]);
});

test("filter selection avoids incompatible empty category/topic combinations", () => {
  const fromSemantic = home.filterStateAfterSelection(
    { q: "", topic: "语义层", category: "", page: 2 },
    { category: "insight" }
  );
  assert.deepEqual(fromSemantic, { q: "", topic: "all", category: "insight", editorial: false, page: 1 });
  const withBusinessScene = home.filterStateAfterSelection(fromSemantic, { topic: "组织人才" });
  assert.deepEqual(withBusinessScene, { q: "", topic: "组织人才", category: "insight", editorial: false, page: 1 });
  const backToTechnical = home.filterStateAfterSelection(withBusinessScene, { topic: "语义层" });
  assert.deepEqual(backToTechnical, { q: "", topic: "语义层", category: "", editorial: false, page: 1 });
  const editorView = home.filterStateAfterSelection(backToTechnical, { editorial: true });
  assert.deepEqual(editorView, { q: "", topic: "all", category: "", editorial: true, page: 1 });
  const backToAll = home.filterStateAfterSelection(editorView, { editorial: true });
  assert.deepEqual(backToAll, { q: "", topic: "all", category: "", editorial: false, page: 1 });
});

test("payload order is explicit and rendering escapes untrusted text", () => {
  const first = event(1); const second = event(2);
  first.zh_title = "<script>alert(1)</script>";
  const ordered = home.orderedEvents({ events: [first, second], home_event_ids: [second.event_id, first.event_id] });
  assert.equal(ordered[0].event_id, second.event_id);
  const html = home.renderTimeline(ordered);
  assert.doesNotMatch(html, /<script>alert/);
  assert.match(html, /&lt;script&gt;alert/);
  assert.match(html, /data-day-key="2026-08-11"/);
  assert.match(html, /data-date-base="8月11日"/);
});

test("quality stars stay internal and do not masquerade as editorial selection", () => {
  const item = event(20, "Agent", "Google BigQuery Release Notes With A Very Long Name");
  item.star = true;
  item.heat = 59;
  item.source_badge = "RSS";
  const html = home.renderTimeline([item]);
  assert.match(html, /class="top card-meta"/);
  assert.match(html, /class="card-source"/);
  assert.match(html, /class="card-source-name">Google BigQuery Release Notes/);
  assert.match(html, /class="srcbadge">RSS<\/span>/);
  assert.match(html, /class="heatnum"[^>]*><svg[^>]*>.* 59<\/span>/);
  assert.doesNotMatch(html, /编辑精选|精选 59/);
  assert.match(html, /class="favbtn"[^>]*data-fav-record="\{&quot;event_id&quot;:&quot;000000000014&quot;/);
  assert.match(html, /class="favbtn"[^>]*type="button" title="收藏" aria-label="收藏" aria-pressed="false"><svg/);
  assert.doesNotMatch(html, />☆<\/button>/);
  assert.doesNotMatch(html, /<span class="star">精选<\/span>/);
});

function testAcrossBeijingNewYear(name, check) {
  test(name, (t) => {
    t.mock.timers.enable({ apis: ["Date"], now: Date.parse("2026-12-31T15:59:59Z") });
    check("");
    t.mock.timers.setTime(Date.parse("2026-12-31T16:00:00Z"));
    check("2026-");
  });
}

function firstCardTime(html) {
  return html.match(/<span class="card-time">([^<]*)<\/span>/)?.[1];
}

testAcrossBeijingNewYear("editorial view filters and orders by collection time while retaining original date", (year) => {
  const newestPick = event(41, "Data Agent", "a16z");
  newestPick.published = "2026-03-10T22:00:21+08:00";
  newestPick.editorial_pick = true;
  newestPick.curated_at = "2026-09-04T09:55:00+08:00";
  newestPick.items.push({ source: "X 线索·@JasonSCui" });
  const olderPick = event(42, "BI", "Tableau");
  olderPick.editorial_pick = true;
  olderPick.curated_at = "2026-08-12T08:20:00+08:00";
  const automatic = event(43, "Data Agent", "Automatic Feed");
  automatic.published = "2026-09-04T10:00:00+08:00";

  const result = home.visibleEvents(
    [olderPick, automatic, newestPick],
    { q: "", topic: "all", category: "", editorial: true, page: 1 },
    20
  );
  assert.deepEqual(result.filtered.map((item) => item.event_id), [newestPick.event_id, olderPick.event_id]);
  const html = home.renderTimeline(result.visible, {}, true);
  assert.match(html, /data-day-key="2026-09-04"/);
  assert.match(html, /data-day-key="2026-08-12"/);
  assert.match(html, /data-editorial="true"/);
  assert.match(html, /编辑精选 50/);
  assert.equal(firstCardTime(html), `${year}09-04 收录 · 原文 ${year}03-10`);
  assert.match(html, /X 线索·@JasonSCui/);
  assert.doesNotMatch(html, /Automatic Feed/);
});

test("dynamic timeline preserves TOP ranks after filtering or loading more", () => {
  const first = event(31);
  const second = event(32);
  const ranks = home.topRanksFromIds(`${first.event_id},${second.event_id}`);
  const html = home.renderTimeline([first, second], ranks);

  assert.deepEqual(ranks, { [first.event_id]: 1, [second.event_id]: 2 });
  assert.match(html, /aria-label="热点第 1 名">TOP 1<\/span>/);
  assert.match(html, /aria-label="热点第 2 名">TOP 2<\/span>/);
});

test("timeline grouping uses publication date before ingestion date", () => {
  const item = event(4);
  item.published = "2026-08-10T23:00:00+08:00";
  item.first_seen = "2026-08-11T09:00:00+08:00";
  const html = home.renderTimeline([item]);
  assert.match(html, /data-day-key="2026-08-10"/);
  assert.doesNotMatch(html, /data-day-key="2026-08-11"/);
});

test("filter failure view never presents stale results as filtered content", () => {
  assert.equal(home.hasActiveFilter({ q: "", topic: "all", category: "" }), false);
  assert.equal(home.hasActiveFilter({ q: "", topic: "Data Agent", category: "" }), true);
  assert.equal(home.hasActiveFilter({ q: "", topic: "all", category: "", editorial: true }), true);
  const html = home.renderLoadFailure();
  assert.match(html, /筛选结果加载失败/);
  assert.match(html, /当前没有展示未筛选的旧内容/);
  assert.match(html, /data-filter-retry/);
  assert.match(html, /data-filter-clear/);
});

function failingHomeWindow() {
  const listeners = {};
  const elements = {
    homeDataConfig: { dataset: { pageSize: "20", total: "3", liteUrl: "data/latest-lite.json" } },
    timeline: {
      innerHTML: "STATIC UNFILTERED CONTENT",
      querySelectorAll: () => [],
      addEventListener: (name, handler) => { listeners[name] = handler; }
    },
    loadMore: { hidden: false, disabled: false, textContent: "加载更多（20/3）", addEventListener(name, handler) { listeners.moreClick = handler; } },
    rCount: { textContent: "3" },
    rCountLabel: { textContent: "条资讯" },
    filterTools: { hidden: true },
    filterSelection: { textContent: "" },
    filterReset: { addEventListener(_name, handler) { listeners.reset = handler; } },
    q: { value: "", addEventListener(_name, handler) { listeners.input = handler; }, focus() { this.focused = true; } },
    qClear: { style: {}, addEventListener(_name, handler) { listeners.clear = handler; } }
  };
  let rejectFetch = true;
  const win = {
    document: {
      getElementById: (id) => elements[id],
      querySelectorAll: () => [],
      addEventListener() {}
    },
    location: { search: "?topic=Data+Agent", pathname: "/datahot/index.html", hash: "" },
    history: { state: null, replaceState(state, _title, url) { this.state = state; this.url = url; } },
    fetch() {
      if (rejectFetch) return Promise.reject(new Error("offline"));
      const item = event(1, "Data Agent");
      return Promise.resolve({ ok: true, json: () => Promise.resolve({ events: [item], home_event_ids: [item.event_id] }) });
    },
    setTimeout, clearTimeout,
    addEventListener() {},
    scrollY: 0,
    scrollTo() {},
    requestAnimationFrame(callback) { callback(); }
  };
  return { win, elements, listeners, allowFetch() { rejectFetch = false; } };
}

test("static feeds need no data on idle, on the timer fallback or after an empty search", () => {
  for (const idle of [true, false]) {
    const { win, listeners, elements } = failingHomeWindow();
    win.location.search = "?utm_source=bookmark&page=1";
    let requests = 0;
    win.fetch = () => { requests++; return Promise.reject(new Error("unexpected fetch")); };
    if (idle) win.requestIdleCallback = callback => callback();
    win.setTimeout = callback => callback();
    home.boot(win);
    assert.equal(requests, 0);
    elements.q.value = "   ";
    listeners.input();
    listeners.clear();
    assert.equal(requests, 0);
    assert.equal(elements.timeline.innerHTML, "STATIC UNFILTERED CONTENT");
  }
});

test("search shares the first in-flight request, and clearing it ignores a late result", async () => {
  const { win, listeners, elements } = failingHomeWindow();
  win.location.search = "";
  win.setTimeout = callback => callback();
  let favorites = 0;
  const observed = [];
  win.dhInitFav = () => { favorites++; };
  win.DataHotAnalytics = { observeList: root => observed.push(root.innerHTML) };
  let requests = 0, release;
  win.fetch = () => {
    requests++;
    return new Promise(resolve => { release = resolve; });
  };
  home.boot(win);
  for (const query of ["Title", "Title 1"]) {
    elements.q.value = query;
    listeners.input();
    assert.match(elements.timeline.innerHTML, /正在加载筛选结果/);
  }
  assert.equal(requests, 1);
  listeners.clear();
  assert.equal(win.history.url, "/datahot/index.html");
  assert.equal(elements.loadMore.disabled, false);
  assert.equal(elements.loadMore.hidden, false);
  assert.equal(elements.rCount.textContent, "3");
  assert.equal(favorites, 1);
  assert.deepEqual(observed, ["STATIC UNFILTERED CONTENT"]);
  const item = event(1);
  release({ ok: true, json: () => ({ events: [item], home_event_ids: [item.event_id] }) });
  await new Promise(setImmediate);
  assert.equal(elements.timeline.innerHTML, "STATIC UNFILTERED CONTENT");
  elements.q.value = "Title";
  listeners.input();
  await new Promise(setImmediate);
  assert.equal(requests, 1);
  assert.equal(favorites, 2);
  assert.equal(observed.length, 2);
  assert.equal(observed[1], elements.timeline.innerHTML);
  assert.match(elements.timeline.innerHTML, /Title 1/);
});

test("direct search, category, topic, editorial and page links immediately fetch once", async () => {
  for (const query of ["?q=Title", "?category=platform", "?topic=Data+Agent", "?view=editor", "?page=2"]) {
    const fixture = failingHomeWindow();
    fixture.allowFetch();
    fixture.win.location.search = query;
    const fetch = fixture.win.fetch;
    const requests = [];
    fixture.win.fetch = url => { requests.push(url); return fetch(); };
    home.boot(fixture.win);
    assert.deepEqual(requests, ["data/latest-lite.json"]);
    await new Promise(setImmediate);
    assert.equal(fixture.win.history.url, "/datahot/index.html" + query);
    assert.equal(requests.length, 1);
  }
});

test("failed filtered request replaces static list and retry can recover", async () => {
  const fixture = failingHomeWindow();
  home.boot(fixture.win);
  await new Promise(setImmediate);
  assert.doesNotMatch(fixture.elements.timeline.innerHTML, /STATIC UNFILTERED CONTENT/);
  assert.match(fixture.elements.timeline.innerHTML, /筛选结果加载失败/);
  assert.equal(fixture.elements.loadMore.hidden, true);
  assert.equal(fixture.elements.rCount.textContent, "—");

  fixture.allowFetch();
  fixture.listeners.click({ target: { closest: (selector) => selector === "[data-filter-retry]" ? {} : null } });
  await new Promise(setImmediate);
  await new Promise(setImmediate);
  assert.match(fixture.elements.timeline.innerHTML, /Title 1/);
  assert.doesNotMatch(fixture.elements.timeline.innerHTML, /筛选结果加载失败/);
});

test("clear-filter recovery restores the known unfiltered first page", async () => {
  const fixture = failingHomeWindow();
  home.boot(fixture.win);
  await new Promise(setImmediate);
  fixture.listeners.click({ target: { closest: (selector) => selector === "[data-filter-clear]" ? {} : null } });
  assert.equal(fixture.elements.timeline.innerHTML, "STATIC UNFILTERED CONTENT");
  assert.equal(fixture.win.history.url, "/datahot/index.html");
  assert.equal(fixture.elements.rCount.textContent, "3");
  assert.equal(fixture.elements.q.focused, true);
});

test("feed shows the judgment before metadata, keeping supporting text under the disclosure", () => {
  const item = event(1);
  item.reason = 'A < B & source evidence';
  const html = home.renderTimeline([item]);
  assert.ok(html.indexOf('<h3>') < html.indexOf('class="sum"'));
  assert.ok(html.indexOf('class="sum"') < html.indexOf('class="top card-meta"'));
  assert.match(html, /<details class="why"><summary title="为什么值得关注"><span class="glance">A &lt; B &amp; source evidence<\/span><\/summary><p class="sum">/);
  assert.ok(html.indexOf('class="why"') < html.indexOf('class="top card-meta"'));
});

test("a dated archive result preserves a natural preview and the year of publication", () => {
  const item = event(1);
  item.reason = '供应链交付与核验，<未核验>';
  item.reason_break = Array.from('供应链交付与核验').length;
  item.published = '2022-11-01T00:00:00+08:00';
  item.publication_precision = "day";
  const html = home.renderTimeline([item]);
  assert.match(html, /原文 2022-11-01<\/span>/);
  assert.match(html, /供应链交付与核验<span class="reason-more">，&lt;未核验&gt;<\/span>/);
  delete item.publication_precision;
  assert.match(home.renderTimeline([item]), /原文 2022-11-01 00:00/);
});

test("opening a recommendation disclosure never navigates the surrounding card", () => {
  const { win } = scrollRestoreWindow('navigate');
  const clicks = [];
  win.document.addEventListener = (type, handler) => { if (type === 'click') clicks.push(handler); };
  home.boot(win);
  const card = { dataset: { link: 'e/000000000001.html' }, classList: { contains: () => true } };
  const target = { closest: (selector) => selector === '.item,.hot' ? card :
    (selector.includes('details') ? {} : null) };
  clicks.forEach(handler => handler({ target }));
  assert.equal(win.location.href, 'https://example.com/datahot/index.html');
});

test("primary filters reset old topics while preserving search and canonical URLs", () => {
  const next = home.filterStateAfterSelection({q:"dbt",topic:"组织人才",category:"insight",page:3}, {category:"platform",primary:true});
  assert.deepEqual(next,{q:"dbt",topic:"all",category:"platform",editorial:false,page:1});
  assert.equal(home.searchForState(next),"?q=dbt&category=platform");
  const topic = home.filterStateAfterSelection(next,{topic:"语义层"});
  assert.equal(topic.category, "");
  assert.equal(topic.topic,"语义层");
  const agent = home.filterStateAfterSelection(next,{topic:"Data Agent",primary:true});
  assert.equal(agent.category, "");
  assert.equal(agent.topic,"Data Agent");
});

test("More shows the hidden active filter, closes with Escape or selection and restores focus", () => {
  let focused = 0, selected = [{textContent:"语义层"}], label = "";
  const summary = {setAttribute:(_name,value)=>{label=value;},focus:()=>focused++};
  const caption = {};
  const chip = {};
  const more = {open:true,classList:{toggle:()=>{}},querySelectorAll:()=>selected,querySelector:()=>summary,contains:node=>node===chip};
  const listeners = {};
  const doc = {getElementById:id=>id==="filterMore"?more:caption,addEventListener:(name,fn)=>listeners[name]=fn};
  home.initFilterDisclosure(doc);
  home.syncFilterDisclosure(doc);
  assert.match(label,/语义层/);
  listeners.keydown({key:"Escape"});
  assert.equal(more.open,false);
  assert.equal(focused,1);
  more.open=true;chip.closest=()=>chip;
  listeners.click({target:chip});
  assert.equal(more.open,false);
  assert.equal(focused,2);
  more.open=true;
  listeners.click({target:{closest:()=>null}});
  assert.equal(more.open,false);
  assert.equal(focused,2);
  selected=[];home.syncFilterDisclosure(doc);
  assert.equal(label,"更多主题");
});

// Shared navigation feedback regression coverage.
const nav = require('../pipeline/assets/navigation.js');
const location = {href:'https://datahot.xiahongbin.com/index.html'};
const link = {href:'https://datahot.xiahongbin.com/for-me.html',target:'',hasAttribute:()=>false};
test('only ordinary same-origin route changes show pending navigation',()=>{
  assert.equal(nav.isNavigation({},link,location),true);
  for(const event of [{ctrlKey:true},{metaKey:true},{button:1},{defaultPrevented:true}]) assert.equal(nav.isNavigation(event,link,location),false);
  assert.equal(nav.isNavigation({}, {...link,href:location.href+'#timeline'},location),false);
  assert.equal(nav.isNavigation({}, {...link,href:'https://example.com'},location),false);
});
test('navigation feedback clears on back-forward restoration and timeout',()=>{
 const events={}, winEvents={}, classes=new Set(), attrs={}; let timeout;
 const status={hidden:true,setAttribute(){}};
 const target={...link,textContent:'关注',classList:{add:x=>classes.add(x),remove:x=>classes.delete(x)},setAttribute:(k,v)=>attrs[k]=v,removeAttribute:k=>delete attrs[k]};
 const win={location,document:{createElement:()=>status,body:{appendChild(){}},addEventListener:(k,fn)=>events[k]=fn},addEventListener:(k,fn)=>winEvents[k]=fn,setTimeout:fn=>{timeout=fn;return 1;},clearTimeout(){}};
 nav.boot(win); events.click({target:{closest:()=>target}});
 assert.equal(status.hidden,false); assert.equal(attrs['aria-busy'],'true'); assert.ok(classes.has('is-pending'));
 winEvents.pageshow();assert.equal(status.hidden,true);assert.equal(classes.size,0);
 events.click({target:{closest:()=>target}});timeout();assert.equal(status.hidden,true);assert.equal(attrs['aria-busy'],undefined);
});


test("search combines words across fields regardless of order, whitespace and width", () => {
  const rows = [
    {...event(1), zh_title:"Cortex Search 更新", vendors:["Snowflake"], zh_summary:"语义检索"},
    {...event(2), zh_title:"Snowflake 存储更新"},
    {...event(3), zh_title:"ＣＯＲＴＥＸ 更新", vendors:["Snowflake"]}
  ];
  for (const q of ["Snowflake Cortex", "cortex snowflake", "  Snowflake   Cortex  ", "Ｓｎｏｗｆｌａｋｅ　Ｃｏｒｔｅｘ", "Cortex\tSnowflake\n"]) {
    assert.deepEqual(home.filterEvents(rows,{q}).map(x=>x.event_id),[rows[0].event_id,rows[2].event_id]);
  }
  assert.deepEqual(home.filterEvents(rows,{q:"语义检索 Snowflake"}),[rows[0]]);
  assert.deepEqual(home.filterEvents(rows,{q:"Cortex unknown"}),[]);
  assert.deepEqual(home.filterEvents(rows,{q:"   "}),rows);
  assert.deepEqual(home.filterEvents(rows,{q:"Snowflake Cortex",topic:"missing"}),[]);
  assert.deepEqual(home.filterEvents(rows,{q:"Snowflake Cortex",category:"insight"}),[]);
  assert.deepEqual(home.filterEvents(rows,{q:"Snowflake Cortex",editorial:true}),[]);
  assert.deepEqual(home.filterEvents(rows,{q:"Cortex"}).map(x=>x.event_id),[rows[0].event_id,rows[2].event_id]);
});

test("empty search results explain matching and offer the existing reset action", () => {
  const html = home.renderNoResults();
  assert.match(html,/role="status"/);
  assert.match(html,/多个关键词用空格分隔/);
  assert.match(html,/<button type="button" data-filter-clear>清除搜索与筛选<\/button>/);
});

test("unfiltered load-more failure retries the same page and retains existing cards", async () => {
  const fixture = failingHomeWindow();
  fixture.win.location.search = "";
  home.boot(fixture.win);
  fixture.listeners.moreClick();
  await new Promise(setImmediate);
  assert.equal(fixture.elements.timeline.innerHTML, "STATIC UNFILTERED CONTENT");
  assert.equal(fixture.elements.loadMore.disabled, false);
  assert.match(fixture.elements.loadMore.textContent, /点击重试/);
  fixture.allowFetch();
  fixture.listeners.moreClick();
  await new Promise(setImmediate);
  assert.match(fixture.win.history.url, /page=2/);
  assert.doesNotMatch(fixture.win.history.url, /page=3/);
  assert.match(fixture.elements.timeline.innerHTML, /Title 1/);
});

testAcrossBeijingNewYear("pending source verification is visible on dynamically rendered timeline cards", (year) => {
  const pending = { ...event(99), body_gap: "全文没有取到或只有很短的片段，阅读时请打开来源核对。" };
  const html = home.renderTimeline([pending]);
  assert.match(html, /正文待核验/);
  assert.match(html, /收录理由（正文待核验）/);
  assert.equal(firstCardTime(html), `原文 ${year}08-11 12:00`);
  assert.doesNotMatch(html, /heatnum is-featured/);
  const normal = home.renderTimeline([{ ...pending, body_gap: "" }]);
  assert.doesNotMatch(normal, /正文待核验/);
  const falsePositive = home.renderTimeline([{ ...event(98), body_review_required: true }]);
  assert.doesNotMatch(falsePositive, /正文待核验/);
});

testAcrossBeijingNewYear("talk previews and untranslated originals are labeled on the card", (year) => {
  const html = home.renderTimeline([{ ...event(97), talk_preview: true, untranslated: true, zh_summary: "中文摘要" }]);
  assert.match(html, /会议预告/);
  assert.match(html, /英文原文/);
  assert.doesNotMatch(html, /未翻译/);
  assert.match(html, /中文摘要/);
  const collected = home.renderTimeline([{ ...event(96), published: "", first_seen: "2026-08-11T12:00:00+08:00" }]);
  assert.equal(firstCardTime(collected), `收录 ${year}08-11 12:00`);
});

test("pending originals show raw copy and an explicit status instead of ranking or recommendations", () => {
  const pending = {
    ...event(99), enrichment_status: "pending", body_review_required: true, editorial_pick: true,
    zh_title: 'Raw <title> & "news"', zh_summary: 'Raw <script>alert("x")</script> summary',
    heat: 97, reason: "STALE_RECOMMENDATION"
  };
  const ranks = { [pending.event_id]: 1 };
  const html = home.renderTimeline([pending], ranks);
  assert.match(html, />原文待处理<\/span>/);
  assert.match(html, /title="中文标题、摘要和推荐理由待处理"/);
  assert.match(html, /Raw &lt;title&gt; &amp; &quot;news&quot;/);
  assert.match(html, /Raw &lt;script&gt;alert\(&quot;x&quot;\)&lt;\/script&gt; summary/);
  assert.match(html, new RegExp('href="e/' + pending.event_id + '\\.html"'));
  assert.match(html, /data-editorial="false"/);
  assert.doesNotMatch(html, /STALE_RECOMMENDATION|class="why"|is-featured|class="top-rank"/);
  assert.doesNotMatch(html, /热度分|97|<script>/);

  const normal = home.renderTimeline([
    { ...pending, enrichment_status: "complete", body_review_required: false }
  ], ranks);
  assert.doesNotMatch(normal, /原文待处理/);
  assert.match(normal, /class="heatnum is-featured"/);
  assert.match(normal, /编辑精选 97/);
  assert.match(normal, /STALE_RECOMMENDATION/);
  assert.match(normal, /class="top-rank"/);
});

test("pending originals without a source summary do not invent a fallback summary or score", () => {
  const pending = { ...event(99), enrichment_status: "pending", zh_summary: "", reason: "" };
  delete pending.heat;
  const html = home.renderTimeline([pending]);
  assert.match(html, /<p class="sum"><\/p>/);
  assert.match(html, />原文待处理<\/span>/);
  assert.doesNotMatch(html, /热度分|class="why"/);
});


test("additional sources count independent displayed publishers once", () => {
  const item = event(101, "Agent", "Primary");
  item.items.push({source:" primary "}, {source:"Independent & Co"},
    {source:"INDEPENDENT & CO"}, {source:""}, {source:"中文信源"});
  const html = home.renderTimeline([item]);
  assert.match(html, /2 家信源/);
  assert.match(html, /Independent &amp; Co · 中文信源/);
  item.items = Array(41).fill({source:"Primary"});
  assert.doesNotMatch(home.renderTimeline([item]), /class="also"/);
});


test("search feedback distinguishes loading, failure, success and reset", async () => {
  const fixture = failingHomeWindow();
  fixture.win.location.search = "?q=Title&topic=Data+Agent";
  home.boot(fixture.win);
  assert.equal(fixture.elements.rCountLabel.textContent, "正在查找");
  assert.equal(fixture.elements.rCount.textContent, "—");
  assert.equal(fixture.elements.filterTools.hidden, false);
  assert.equal(fixture.elements.filterSelection.textContent, "搜索：“Title” · Agent");
  assert.equal(fixture.elements.qClear.style.display, "");
  await new Promise(setImmediate);
  assert.equal(fixture.elements.rCountLabel.textContent, "加载失败");
  fixture.allowFetch();
  fixture.listeners.click({ target: { closest: selector => selector === "[data-filter-retry]" ? {} : null } });
  await new Promise(setImmediate);
  assert.equal(fixture.elements.rCount.textContent, "1");
  assert.equal(fixture.elements.rCountLabel.textContent, "条匹配");
  fixture.listeners.clear();
  await new Promise(setImmediate);
  assert.equal(fixture.win.history.url, "/datahot/index.html?topic=Data+Agent");
  assert.equal(fixture.elements.filterSelection.textContent, "Agent");
  fixture.listeners.reset();
  assert.equal(fixture.win.history.url, "/datahot/index.html");
  assert.equal(fixture.elements.filterTools.hidden, true);
  assert.equal(fixture.elements.rCountLabel.textContent, "条资讯");
  assert.equal(fixture.elements.rCount.textContent, "3");
});

test("reset survives late search success or failure and cancels pending input", async () => {
  for (const fail of [false, true]) {
    const fixture = failingHomeWindow();
    let settle;
    fixture.win.fetch = () => new Promise((resolve, reject) => {
      settle = () => fail ? reject(new Error("offline")) : resolve({ok:true,json:async()=>({events:[],home_event_ids:[]})});
    });
    const timers = new Map();
    fixture.win.setTimeout = handler => {timers.set(1,handler);return 1;};
    fixture.win.clearTimeout = id => timers.delete(id);
    home.boot(fixture.win);
    fixture.elements.q.value = "new query";
    fixture.listeners.input();
    assert.equal(timers.size, 1);
    fixture.listeners.reset();
    assert.equal(timers.size, 0);
    settle();
    await new Promise(setImmediate);
    assert.equal(fixture.elements.timeline.innerHTML, "STATIC UNFILTERED CONTENT");
    assert.equal(fixture.elements.rCount.textContent, "3");
    assert.equal(fixture.elements.rCountLabel.textContent, "条资讯");
    assert.equal(fixture.elements.filterTools.hidden, true);
    assert.equal(fixture.win.history.url, "/datahot/index.html");
  }
});

test("empty search reports zero matches without losing the active conditions", async () => {
  const fixture = failingHomeWindow();
  fixture.win.location.search = "?q=missing&category=platform";
  fixture.allowFetch();
  home.boot(fixture.win);
  await new Promise(setImmediate);
  assert.equal(fixture.elements.rCount.textContent, "0");
  assert.equal(fixture.elements.rCountLabel.textContent, "条匹配");
  assert.equal(fixture.elements.filterSelection.textContent, "搜索：“missing” · 数据平台");
  assert.equal(fixture.elements.filterTools.hidden, false);
  assert.match(fixture.elements.timeline.innerHTML, /没有匹配的事件/);
});

function navigationViewportFixture() {
  const handlers = {}, viewportHandlers = {}, styles = {}, classes = new Set();
  const frames = new Map(), timers = new Map(); let sequence = 0;
  const bar = { style: {setProperty:(key,value)=>styles[key]=value}, classList:{add:key=>classes.add(key),remove:key=>classes.delete(key)}};
  const viewport = {width:390,height:844,offsetTop:0,offsetLeft:0,scale:1,addEventListener:(name,fn)=>viewportHandlers[name]=fn};
  const win = {document:{querySelector:()=>bar},visualViewport:viewport,innerHeight:844,
    addEventListener:(name,fn)=>handlers[name]=fn,
    requestAnimationFrame:fn=>{frames.set(++sequence,fn);return sequence;},
    setTimeout:fn=>{timers.set(++sequence,fn);return sequence;},clearTimeout:id=>timers.delete(id)};
  const flush = () => {const pending=[...frames.values()];frames.clear();pending.forEach(fn=>fn());};
  return {win,viewport,styles,classes,handlers,viewportHandlers,frames,timers,flush};
}

test('bottom navigation follows unfold and refold when layout viewport remains stale', () => {
  const f=navigationViewportFixture(); nav.syncViewport(f.win);
  assert.equal(f.styles['--nav-viewport-bottom'],'844px');
  Object.assign(f.viewport,{width:768,height:1024}); f.viewportHandlers.resize(); f.flush();
  assert.equal(f.win.innerHeight,844); // Host has not updated its layout viewport.
  assert.equal(f.styles['--nav-viewport-bottom'],'1024px');
  assert.equal(f.styles['--nav-viewport-width'],'768px');
  Object.assign(f.viewport,{width:390,height:844}); f.viewportHandlers.resize(); f.flush();
  assert.equal(f.styles['--nav-viewport-bottom'],'844px');
  assert.equal(f.styles['--nav-viewport-width'],'390px');
});

test('bottom navigation recovers after keyboard close, panning and delayed rotation metrics', () => {
  const f=navigationViewportFixture(); nav.syncViewport(f.win);
  Object.assign(f.viewport,{height:480,offsetTop:40});f.viewportHandlers.resize();f.flush();
  assert.equal(f.styles['--nav-viewport-bottom'],'520px');
  Object.assign(f.viewport,{height:844,offsetTop:0});f.viewportHandlers.scroll();f.flush();
  assert.equal(f.styles['--nav-viewport-bottom'],'844px');
  f.handlers.orientationchange();f.flush();
  Object.assign(f.viewport,{width:844,height:390,offsetLeft:12});
  [...f.timers.values()].forEach(fn=>fn());f.flush();
  assert.equal(f.styles['--nav-viewport-bottom'],'390px');
  assert.equal(f.styles['--nav-viewport-left'],'12px');
  assert.equal(f.styles['--nav-viewport-width'],'844px');
  f.handlers.pageshow();f.flush();assert.ok(f.classes.has('viewport-anchored'));
});

test('viewport anchoring coalesces events and leaves pinch zoom and unsupported browsers native', () => {
  const f=navigationViewportFixture();nav.syncViewport(f.win);
  for(let i=0;i<20;i++)f.viewportHandlers.scroll();
  assert.equal(f.frames.size,1);f.flush();
  f.viewport.scale=2;f.viewportHandlers.resize();f.flush();assert.equal(f.classes.size,0);
  f.viewport.scale=1;f.viewportHandlers.resize();f.flush();assert.equal(f.classes.size,1);
  f.viewport.height=0;f.viewportHandlers.resize();f.flush();assert.equal(f.classes.size,0);
  assert.doesNotThrow(()=>nav.syncViewport({document:{},visualViewport:null}));
});

test("DQC matches concrete rule evidence, keeps active filters, and shows the relevant sentence", () => {
  const intro = "这篇实践记录了如何在数据目录中登记并查询外部表。";
  const rule = "用 Snowflake 数据配置数据质量规则并发布结果。";
  const item = { ...event(1), zh_summary: intro + rule };
  const other = { ...event(2), zh_title: "数据治理工具选型" };
  const rows = [
    item, other,
    { ...event(3), zh_title: "重视数据质量", reason: "可以考虑 DQC 规则" },
    { ...event(4), zh_summary: "ADQC2", vendors: ["DQC"] }
  ];
  for (const q of ["DQC", " dQc ", "ＤＱＣ", "数据质量检查", "数据质量规则", "DQC Snowflake"]) {
    assert.deepEqual(home.filterEvents(rows, { q }), [item]);
  }
  assert.deepEqual(home.filterEvents(rows, { q: "数据治理与质量" }), [item, other, rows[2]]);
  for (const filters of [{ topic: "湖仓" }, { category: "bi" }, { editorial: true }, { q: "DQC PostgreSQL" }]) {
    assert.deepEqual(home.filterEvents(rows, { q: "DQC", ...filters }), []);
  }
  assert.ok(home.renderTimeline([item]).includes('<p class="sum">' + intro + '</p>'));
  assert.ok(home.renderTimeline([item], {}, false, "dqc").includes('<p class="sum">' + rule + '</p>'));
  assert.equal(item.zh_summary, intro + rule);
});

test("the quality guide stays separate from event counts and clears on reset", async () => {
  for (const [search, shown] of [["?q=dQc", true], ["?q=数据治理与质量", true], ["?q=数据质量检查", true],
    ["?q=质量", false], ["?q=DQC&category=bi", false], ["?q=IDQC", false]]) {
    const f = failingHomeWindow();
    f.elements.qualityPath = { hidden: true };
    f.win.location.search = search;
    f.allowFetch();
    home.boot(f.win);
    await new Promise(setImmediate);
    assert.equal(f.elements.rCount.textContent, "0");
    assert.equal(f.elements.qualityPath.hidden, !shown);
    assert.equal(f.elements.timeline.innerHTML.includes("没有匹配的事件"), !shown);
    f.listeners.reset();
    assert.equal(f.elements.qualityPath.hidden, true);
    assert.equal(f.elements.rCount.textContent, "3");
  }
});
