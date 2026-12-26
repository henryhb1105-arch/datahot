(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.DataHotHome = api;
  if (root && root.document) api.boot(root);
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  function escapeHtml(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (char) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char];
    });
  }

  function freshnessLabel(generatedAt, now) {
    var generated = Date.parse(generatedAt);
    var current = now == null ? Date.now() : Number(now);
    if (!Number.isFinite(generated) || !Number.isFinite(current)) return "";
    var hours = Math.floor((current - generated) / 3600000);
    if (hours < 24) return "";
    return " · 已 " + Math.floor(hours / 24) + " 天未更新";
  }

  function syncFreshness(doc) {
    doc.querySelectorAll("[data-content-freshness]").forEach(function (node) {
      node.textContent = freshnessLabel(node.dataset.generatedAt);
      node.hidden = !node.textContent;
    });
  }

  function normalizedPage(value) {
    var page = parseInt(value || "1", 10);
    return Number.isFinite(page) && page > 0 ? page : 1;
  }

  function normalizedCategory(value) {
    var category = String(value || "").trim();
    return ["agent", "platform", "bi", "product", "insight"].indexOf(category) >= 0 ? category : "";
  }

  var INSIGHT_TOPICS = ["组织人才", "财务经营", "销售增长", "客户运营", "供应链", "风险管理"];

  function filterStateAfterSelection(state, selection) {
    var next = {
      q: String(state.q || ""),
      topic: String(state.topic || "all"),
      category: normalizedCategory(state.category),
      editorial: Boolean(state.editorial),
      page: 1
    };
    if (selection.all) {
      next.topic = "all"; next.category = ""; next.editorial = false;
    } else if (selection.editorial) {
      next.editorial = !next.editorial;
      next.topic = "all"; next.category = "";
    } else if (selection.category) {
      next.editorial = false;
      next.category = selection.category === next.category ? "" : normalizedCategory(selection.category);
      if (selection.primary) next.topic = "all";
      if (next.category === "insight" && INSIGHT_TOPICS.indexOf(next.topic) < 0) next.topic = "all";
    } else if (selection.topic) {
      next.editorial = false;
      next.topic = selection.topic === next.topic ? "all" : selection.topic;
      if (selection.primary || next.category !== "insight") next.category = "";
      if (next.category === "insight" && next.topic !== "all" && INSIGHT_TOPICS.indexOf(next.topic) < 0) {
        next.category = "";
      }
    }
    return next;
  }

  function stateFromSearch(search) {
    var params = new URLSearchParams(String(search || "").replace(/^\?/, ""));
    var editorial = params.get("view") === "editor";
    return {
      q: String(params.get("q") || "").trim(),
      topic: editorial ? "all" : (String(params.get("topic") || "all").trim() || "all"),
      category: editorial ? "" : normalizedCategory(params.get("category")),
      editorial: editorial,
      page: normalizedPage(params.get("page"))
    };
  }

  function searchForState(state) {
    var params = new URLSearchParams();
    if (state.q) params.set("q", state.q);
    if (state.editorial) params.set("view", "editor");
    if (!state.editorial && state.topic && state.topic !== "all") params.set("topic", state.topic);
    if (!state.editorial && normalizedCategory(state.category)) params.set("category", normalizedCategory(state.category));
    if (normalizedPage(state.page) > 1) params.set("page", String(normalizedPage(state.page)));
    var query = params.toString();
    return query ? "?" + query : "";
  }

  var HOME_HISTORY_KEY = "datahotHome";
  var HOME_TOP_SESSION_KEY = "datahotForceHomeTop";
  function consumeHomeTopRequest(win) {
    try {
      var storage = win && win.sessionStorage;
      if (!storage || storage.getItem(HOME_TOP_SESSION_KEY) !== "1") return false;
      storage.removeItem(HOME_TOP_SESSION_KEY);
      return true;
    } catch (error) {
      return false;
    }
  }

  function shouldShowBackToTop(scrollY, viewportHeight) {
    var height = Math.max(1, Number(viewportHeight) || 0);
    return Math.max(0, Number(scrollY) || 0) > Math.max(720, height * 1.5);
  }

  function preferredScrollBehavior(win) {
    try {
      return win.matchMedia && win.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
    } catch (error) {
      return "auto";
    }
  }

  function isPlainPrimaryClick(event) {
    if (!event || event.defaultPrevented) return false;
    var button = event.button == null ? 0 : event.button;
    return button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey;
  }

  function navigationType(win) {
    try {
      var entries = win.performance && typeof win.performance.getEntriesByType === "function"
        ? win.performance.getEntriesByType("navigation") : [];
      if (entries && entries[0] && entries[0].type) return entries[0].type;
      if (win.performance && win.performance.navigation && win.performance.navigation.type === 2) {
        return "back_forward";
      }
    } catch (error) {}
    return "navigate";
  }

  function shouldRestoreInitialSnapshot(win) {
    return navigationType(win) === "back_forward";
  }

  function historyStateWithSnapshot(currentHistoryState, state, position) {
    var next = currentHistoryState && typeof currentHistoryState === "object"
      ? Object.assign({}, currentHistoryState) : {};
    next[HOME_HISTORY_KEY] = {
      version: 1,
      search: searchForState(state),
      page: normalizedPage(state.page),
      y: Math.max(0, Number(position && position.y) || 0),
      anchor: String(position && position.anchor || ""),
      anchorOffset: Number(position && position.anchorOffset) || 0
    };
    return next;
  }

  function snapshotFromHistory(historyState, state) {
    if (!historyState || typeof historyState !== "object") return null;
    var snapshot = historyState[HOME_HISTORY_KEY];
    if (!snapshot || snapshot.version !== 1) return null;
    if (snapshot.search !== searchForState(state)) return null;
    return {
      version: 1,
      search: snapshot.search,
      page: normalizedPage(snapshot.page),
      y: Math.max(0, Number(snapshot.y) || 0),
      anchor: String(snapshot.anchor || ""),
      anchorOffset: Number(snapshot.anchorOffset) || 0
    };
  }

  function orderedEvents(payload) {
    var map = new Map((payload.events || []).map(function (event) { return [event.event_id, event]; }));
    return (payload.home_event_ids || []).map(function (id) { return map.get(id); }).filter(Boolean);
  }

  function normalizeSearchText(value) {
    return String(value || "").normalize("NFKC").toLocaleLowerCase("zh-CN");
  }

  // Expand explicit rule searches only from article evidence. A recommendation,
  // vendor or generic mention of data quality is not evidence of a DQC check.
  var QUALITY_RULE_QUERY = /^(?:dqc|数据质量(?:规则|检查|校验))$/;
  var QUALITY_RULE_EVIDENCE = /\bdqc\b|数据质量(?:规则|检查|校验)|\bdata quality (?:rules?|checks?|tests?)\b/;
  function matchesTerm(event, text, term) {
    if (term !== "dqc" && text.indexOf(term) >= 0) return true;
    if (!QUALITY_RULE_QUERY.test(term) && term !== "数据治理与质量") return false;
    if (term === "数据治理与质量" && /数据治理|数据质量/.test(event.zh_title)) return true;
    return QUALITY_RULE_EVIDENCE.test(normalizeSearchText([event.zh_title, event.zh_summary].join(" ")));
  }

  function filterEvents(events, state) {
    var topic = state.topic && state.topic !== "all" ? state.topic : "";
    var category = normalizedCategory(state.category);
    var editorial = Boolean(state.editorial);
    var terms = normalizeSearchText(state.q).split(/\s+/).filter(Boolean);
    var filtered = (events || []).filter(function (event) {
      if (editorial && !event.editorial_pick) return false;
      if (category && event.category !== category) return false;
      if (topic && (event.topics || []).indexOf(topic) < 0) return false;
      if (!terms.length) return true;
      var text = normalizeSearchText([event.zh_title, event.zh_summary, event.reason, event.category_label]
        .concat(event.topics || [], event.vendors || [], (event.items || []).map(function (item) { return item.source; }))
        .join(" "));
      return terms.every(function (term) { return matchesTerm(event, text, term); });
    });
    if (editorial) {
      filtered.sort(function (left, right) {
        var byCurated = String(right.curated_at || "").localeCompare(String(left.curated_at || ""));
        return byCurated || String(right.event_id || "").localeCompare(String(left.event_id || ""));
      });
    }
    return filtered;
  }

  function visibleEvents(events, state, pageSize) {
    var filtered = filterEvents(events, state);
    return {
      filtered: filtered,
      visible: filtered.slice(0, normalizedPage(state.page) * pageSize)
    };
  }

  function hasActiveFilter(state) {
    return Boolean(
      String(state && state.q || "") ||
      Boolean(state && state.editorial) ||
      String(state && state.topic || "all") !== "all" ||
      normalizedCategory(state && state.category)
    );
  }

  function renderNoResults() {
    return '<div class="scard filter-error" role="status"><b>没有匹配的事件</b>' +
      '<p>试试减少关键词或调整主题。多个关键词用空格分隔，例如 Snowflake Cortex。</p>' +
      '<div class="filter-error-actions"><button type="button" data-filter-clear>清除搜索与筛选</button></div></div>';
  }

  function renderLoadFailure() {
    return '<div class="scard filter-error" role="status">' +
      '<b>筛选结果加载失败</b><p>当前没有展示未筛选的旧内容，请重试或清除筛选。</p>' +
      '<div class="filter-error-actions"><button type="button" data-filter-retry>重试</button>' +
      '<button type="button" data-filter-clear>清除筛选</button></div></div>';
  }

  function dateParts(value) {
    var date = new Date(value || 0);
    if (Number.isNaN(date.getTime())) return { key: "unknown", head: "未知日期", label: "" };
    var parts = new Intl.DateTimeFormat("zh-CN", {
      timeZone: "Asia/Shanghai", month: "numeric", day: "numeric", weekday: "short"
    }).formatToParts(date).reduce(function (acc, part) { acc[part.type] = part.value; return acc; }, {});
    var key = new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit"
    }).format(date);
    return { key: key, head: parts.month + "月" + parts.day + "日", label: parts.weekday || "" };
  }

  function yearLabel(date) {
    var year = function (d) {return new Date(d.getTime() + 8 * 3600000).getUTCFullYear();};
    return year(date) !== year(new Date()) ? year(date) + "-" : "";
  }

  function absoluteStamp(value) {
    var date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    return yearLabel(date) + new Intl.DateTimeFormat("zh-CN", {
      timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
      hour12: false
    }).format(date).replace(/\//g, "-").replace(/,/g, "").replace(/\s+/g, " ").trim();
  }

  function cardTime(event) {
    if (event.editorial_pick && event.curated_at) {
      var curated = monthDay(event.curated_at);
      if (event.source_date_label) return curated + " 收录 · " + event.source_date_label;
      var published = monthDay(event.published);
      return published ? curated + " 收录 · 原文 " + published : curated + " 收录";
    }
    if (event.source_date_label) return String(event.source_date_label);
    if (event.published) {
      if (event.publication_precision === "day") return "原文 " + dateParts(event.published).key;
      var publishedStamp = absoluteStamp(event.published);
      return publishedStamp ? "原文 " + publishedStamp : "";
    }
    if (event.first_seen) {
      var collectedStamp = absoluteStamp(event.first_seen);
      return collectedStamp ? "收录 " + collectedStamp : "";
    }
    return "";
  }

  function monthDay(value) {
    if (!value) return "";
    var date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    return yearLabel(date) + new Intl.DateTimeFormat("zh-CN", {
      timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit"
    }).format(date).replace(/\//g, "-");
  }

  function cleanReason(value) {
    return String(value || "").replace(/^\s*推荐理由\s*[:：]\s*/, "");
  }

  function topRanksFromIds(value) {
    var ranks = {};
    String(value || "").split(",").filter(Boolean).forEach(function (eventId, index) {
      ranks[eventId] = index + 1;
    });
    return ranks;
  }

  function renderCard(event, topRanks, showRule) {
    var source = event.items && event.items[0] ? event.items[0].source : "";
    var sourceBadge = event.source_badge || "RSS";
    var topics = (event.topics || []).map(function (topic) {
      return '<span class="chip">' + escapeHtml(topic) + "</span>";
    }).join("");
    var vendors = (event.vendors || []).map(function (vendor) {
      return '<span class="vtag">' + escapeHtml(vendor) + "</span>";
    }).join("");
    var pending = event.enrichment_status === "pending";
    var summary = String(event.zh_summary || "");
    if (!pending) {
      var rule = showRule && (summary.match(/[^。！？]+[。！？]?[”’」』]?/gu) || []).find(function (sentence) {
        return QUALITY_RULE_EVIDENCE.test(normalizeSearchText(sentence));
      });
      summary = rule || summary.replace(/^(.{22,}?[。！？][”’」』]?).*$/su, "$1");
    }
    var reviewRequired = Boolean(event.body_gap) && !pending;
    var introduction = '<p class="sum">' + escapeHtml(summary) + '</p>';
    if (event.reason && !pending) {
      var value = Array.from(cleanReason(event.reason)), split = event.reason_break || value.length;
      var short = escapeHtml(value.slice(0,split).join(""));
      var more = split < value.length ? '<span class="reason-more">' + escapeHtml(value.slice(split).join("")) + '</span>' : "";
      var hint = reviewRequired ? "收录理由（正文待核验）" : "为什么值得关注";
      // A rule-specific query should show its matching evidence immediately.
      introduction = '<details class="why"' + (rule ? ' open' : '') + '><summary title="' + hint +
        '"><span class="glance">' + short + more + '</span></summary>' + introduction + '</details>';
    }
    var seenSources = new Set([String(source || "").trim().toLowerCase()]);
    var additionalSources = (event.items || []).slice(1).map(function (item) {
      return String(item.source || "").trim();
    }).filter(function (name) {
      var key = name.toLowerCase();
      if (!name || seenSources.has(key)) return false;
      seenSources.add(key);
      return true;
    }).map(escapeHtml);
    var also = additionalSources.length ? '<div class="also">另有 <b>' +
      additionalSources.length + " 家信源</b>报道：" + additionalSources.join(" · ") + "</div>" : "";
    var status = pending ? "原文待处理" : (reviewRequired ? "正文待核验" : (event.editorial_pick ? "编辑精选" : ""));
    var heat = Number(event.heat || 0);
    var heatLabel = pending ? status : (status ? status + " " + heat : String(heat));
    var statusTitle = pending ? "中文标题、摘要和推荐理由待处理" : "热度分";
    var topRank = topRanks && topRanks[event.event_id];
    var topRankHtml = topRank && !pending ? '<span class="top-rank" aria-label="热点第 ' + topRank +
      ' 名">TOP ' + topRank + "</span>" : "";
    var flameIcon = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 22c4.4 0 8-3.5 8-7.8 0-3.9-2.9-6-4.6-9.1C14.9 3.6 13.4 2.4 12 2c-.4 2.9-1.9 4.4-3.4 6C6.6 9.6 4 11.6 4 15.1 4 19 7.6 22 12 22z"></path></svg>';
    var heartIcon = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 21 3 12A5.8 5.8 0 0 1 12 5 5.8 5.8 0 0 1 21 12Z"></path></svg>';
    var url = "e/" + encodeURIComponent(event.event_id) + ".html";
    var favoriteRecord = {
      event_id: event.event_id,
      title: event.zh_title || "",
      summary: event.zh_summary || "",
      source: source,
      category: event.category || "",
      topics: event.topics || [],
      published: event.published || event.first_seen || "",
      original_url: ""
    };
    var flags = [];
    if (reviewRequired) flags.push("正文待核验");
    if (event.talk_preview === true) flags.push("会议预告");
    if (event.untranslated === true && !pending) flags.push("英文原文");
    var flagHtml = flags.map(function (flag) {
      return '<span class="vtag">' + escapeHtml(flag) + "</span>";
    }).join("");
    return '<div class="item" data-cat="' + escapeHtml(event.category) + '" data-topics="' +
      escapeHtml((event.topics || []).join("|")) + '" data-editorial="' +
      (event.editorial_pick && !pending ? "true" : "false") + '" data-link="' + url +
      '" data-analytics-list="1" data-event-id="' + escapeHtml(event.event_id) +
      '" data-category="' + escapeHtml(event.category) + '" data-source="' + escapeHtml(source) + '">' +
      '<h3><a href="' + url + '">' + escapeHtml(event.zh_title) + "</a></h3>" +
      introduction +
      '<div class="top card-meta"><span class="card-source"><span class="srcbadge">' + escapeHtml(sourceBadge) +
      '</span><span class="card-source-name">' + escapeHtml(source) + '</span><span class="card-time">' +
      escapeHtml(cardTime(event)) + '</span>' + flagHtml + '</span>' + topRankHtml + '<span class="heatnum' + (status && !reviewRequired && !pending ? ' is-featured' : '') +
      '" title="' + statusTitle + '">' + (pending ? '' : flameIcon + ' ') + escapeHtml(heatLabel) + '</span><button class="favbtn" data-fav="' +
      escapeHtml(event.event_id) + '" data-fav-record="' + escapeHtml(JSON.stringify(favoriteRecord)) +
      '" type="button" title="收藏" aria-label="收藏" aria-pressed="false">' + heartIcon + '</button></div>' +
      ((topics || vendors) ? '<div class="vendors">' + topics + vendors + "</div>" : "") + also + "</div>";
  }

  function renderTimeline(events, topRanks, editorialView, query) {
    var showRule = QUALITY_RULE_QUERY.test(normalizeSearchText(query).trim());
    var groups = [], byKey = new Map();
    events.forEach(function (event) {
      var parts = dateParts(
        editorialView && event.editorial_pick ? event.curated_at : (event.published || event.first_seen)
      );
      if (!byKey.has(parts.key)) {
        var group = { parts: parts, events: [] };
        byKey.set(parts.key, group); groups.push(group);
      }
      byKey.get(parts.key).events.push(event);
    });
    groups.sort(function (left, right) { return right.parts.key.localeCompare(left.parts.key); });
    return groups.map(function (group) {
      return '<div class="day" data-day-key="' + escapeHtml(group.parts.key) +
        '"><div class="day-head"><span class="date" data-date-base="' + escapeHtml(group.parts.head) + '">' + escapeHtml(group.parts.head) +
        '</span><span class="info">' + escapeHtml(group.parts.label) + " · " + group.events.length +
        " 个事件</span></div>" + group.events.map(function (event) {
          return renderCard(event, topRanks, showRule);
        }).join("") + "</div>";
    }).join("");
  }

  function syncFilterDisclosure(doc) {
    var more = doc.getElementById("filterMore");
    if (!more) return;
    var labels = Array.from(more.querySelectorAll(".fchip.on")).map(function (chip) { return chip.textContent.trim(); });
    more.classList.toggle("has-selection", labels.length > 0);
    more.querySelector("summary").setAttribute("aria-label", "更多主题" + (labels.length ? "，已选：" + labels.join("、") : ""));
  }

  function initFilterDisclosure(doc) {
    var more = doc.getElementById("filterMore");
    if (!more) return;
    doc.addEventListener("click", function (event) {
      var chip = event.target.closest && event.target.closest(".home-filters .fchip");
      if (chip || !more.contains(event.target)) {
        var returnFocus = chip && more.contains(chip);
        more.open = false;
        syncFilterDisclosure(doc);
        if (returnFocus) more.querySelector("summary").focus();
      }
    });
    doc.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && more.open) {
        more.open = false;
        more.querySelector("summary").focus();
      }
    });
  }

  function boot(win) {
    // Explicit index.html links remain the escape hatch to the public feed.
    try {
      if (/\/$/.test(win.location.pathname) && !win.location.search && !win.location.hash &&
          win.localStorage.getItem("dh_default_home_v1") === "for-you") {
        win.location.replace("for-me.html"); return;
      }
    } catch (_error) {}

    var doc = win.document;
    syncFreshness(doc);
    initFilterDisclosure(doc);
    var config = doc.getElementById("homeDataConfig");
    if (!config) return;
    var root = doc.getElementById("timeline");
    var more = doc.getElementById("loadMore");
    var count = doc.getElementById("rCount");
    var countLabel = doc.getElementById("rCountLabel");
    var filterTools = doc.getElementById("filterTools");
    var qualityPath = doc.getElementById("qualityPath");
    var filterCaption = doc.getElementById("filterSelection");
    var filterReset = doc.getElementById("filterReset");
    var qInput = doc.getElementById("q");
    var qClear = doc.getElementById("qClear");
    var backToTop = doc.getElementById("backToTop");
    var pageSize = Math.max(1, parseInt(config.dataset.pageSize || "20", 10));
    var total = Math.max(0, parseInt(config.dataset.total || "0", 10));
    var topRanks = topRanksFromIds(config.dataset.topIds || "");
    var state = stateFromSearch(win.location.search);
    var payloadPromise = null;
    var retryMore = false;
    var renderVersion = 0;
    var allEvents = null;
    var restoredSnapshot = false;
    var initialTimeline = root.innerHTML;
    var initialMoreText = more ? more.textContent : "";
    var initialMoreHidden = more ? more.hidden : true;
    var forceTopAtBoot = consumeHomeTopRequest(win);
    var restoreInitialSnapshot = shouldRestoreInitialSnapshot(win);

    if ("scrollRestoration" in win.history) win.history.scrollRestoration = "manual";

    function persistUrl() {
      var query = searchForState(state);
      var historyState = win.history.state && typeof win.history.state === "object"
        ? Object.assign({}, win.history.state) : {};
      if (historyState[HOME_HISTORY_KEY] && historyState[HOME_HISTORY_KEY].search !== query) {
        delete historyState[HOME_HISTORY_KEY];
      }
      win.history.replaceState(historyState, "", win.location.pathname + query + win.location.hash);
    }
    function syncTodayLabels() {
      if (!root || typeof root.querySelectorAll !== "function") return;
      var todayKey = dateParts(new Date()).key;
      root.querySelectorAll(".day[data-day-key]").forEach(function (day) {
        var date = day.querySelector && day.querySelector(".date");
        if (!date) return;
        var base = String(date.dataset.dateBase || date.textContent || "").replace(/^今天\s*·\s*/, "");
        date.dataset.dateBase = base;
        date.textContent = (day.dataset.dayKey === todayKey ? "今天 · " : "") + base;
      });
    }
    function setBackToTopVisible(visible) {
      if (!backToTop) return;
      backToTop.classList.toggle("show", visible);
      backToTop.setAttribute("aria-hidden", visible ? "false" : "true");
      backToTop.tabIndex = visible ? 0 : -1;
    }
    function syncBackToTop() {
      var mobile = true;
      try { if (win.matchMedia) mobile = win.matchMedia("(max-width: 600px)").matches; } catch (error) {}
      setBackToTopVisible(mobile && shouldShowBackToTop(win.scrollY, win.innerHeight));
    }
    var backToTopFramePending = false;
    function queueBackToTopSync() {
      if (backToTopFramePending) return;
      backToTopFramePending = true;
      win.requestAnimationFrame(function () {
        backToTopFramePending = false;
        syncBackToTop();
      });
    }
    function scrollHomeToTop(behavior) {
      var historyState = historyStateWithSnapshot(
        win.history.state, state, { y: 0, anchor: "", anchorOffset: 0 }
      );
      win.history.replaceState(
        historyState, "", win.location.pathname + searchForState(state) + win.location.hash
      );
      try {
        win.scrollTo({ top: 0, left: 0, behavior: behavior || preferredScrollBehavior(win) });
      } catch (error) {
        win.scrollTo(0, 0);
      }
      setBackToTopVisible(false);
      if (backToTop && doc.activeElement === backToTop && typeof backToTop.blur === "function") backToTop.blur();
    }
    function positionForCard(card) {
      var anchorCard = card;
      if (!anchorCard) {
        var cards = Array.from(root.querySelectorAll("[data-event-id]"));
        anchorCard = cards.find(function (candidate) {
          return candidate.getBoundingClientRect().bottom > 0;
        }) || cards[0] || null;
      }
      var rect = anchorCard ? anchorCard.getBoundingClientRect() : null;
      return {
        y: win.scrollY || 0,
        anchor: anchorCard ? String(anchorCard.dataset.eventId || "") : "",
        anchorOffset: rect ? rect.top : 0
      };
    }
    var reader = win.DataHotListening && win.DataHotListening.host(win);
    win.DataHotCaptureView = function (link) {
      return historyStateWithSnapshot({}, state, positionForCard(link.closest(".item")));
    };
    function saveHomePosition(card) {
      var historyState = historyStateWithSnapshot(win.history.state, state, positionForCard(card));
      if (!reader && win.DataHotListening) {
        win.DataHotListening.remember(win, card.dataset.link, {datahotHome:historyState[HOME_HISTORY_KEY]});
      }
      win.history.replaceState(
        historyState, "", win.location.pathname + searchForState(state) + win.location.hash
      );
    }
    function restoreHomePosition(snapshot) {
      if (!snapshot || restoredSnapshot) return;
      var apply = function () {
        var y = snapshot.y;
        if (snapshot.anchor && /^[a-z0-9_-]+$/i.test(snapshot.anchor)) {
          var anchor = root.querySelector('[data-event-id="' + snapshot.anchor + '"]');
          if (anchor) {
            y = (win.scrollY || 0) + anchor.getBoundingClientRect().top - snapshot.anchorOffset;
          }
        }
        win.scrollTo(0, Math.max(0, y));
        restoredSnapshot = true;
        syncBackToTop();
      };
      function schedule() { win.requestAnimationFrame(function () { win.requestAnimationFrame(apply); }); }
      if (reader && reader.whenVisible) reader.whenVisible(doc, schedule);
      else schedule();
    }
    function fetchEvents() {
      if (!payloadPromise) {
        payloadPromise = win.fetch(config.dataset.liteUrl, { cache: "default", credentials: "omit" })
          .then(function (response) { if (!response.ok) throw new Error("lite payload " + response.status); return response.json(); })
          .then(function (payload) { allEvents = orderedEvents(payload); return allEvents; })
          .catch(function (error) { payloadPromise = null; throw error; });
      }
      return payloadPromise;
    }
    function syncSearchControls(resultCount, phase) {
      var active = hasActiveFilter(state);
      if (qClear) qClear.style.display = qInput && qInput.value ? "" : "none";
      if (filterTools) filterTools.hidden = !active;
      if (qualityPath) {
        var query = normalizeSearchText(state.q).trim();
        qualityPath.hidden = Boolean(phase || state.editorial || state.category || state.topic !== "all" ||
          !(QUALITY_RULE_QUERY.test(query) || ["数据治理", "数据质量", "数据治理与质量"].includes(query)));
      }
      if (filterCaption) {
        var labels = [];
        if (state.q) labels.push("搜索：“" + state.q + "”");
        if (state.editorial) labels.push("编辑精选");
        if (state.category) labels.push({agent:"Agent",platform:"数据平台",bi:"分析应用",product:"产品动态",insight:"AI分析"}[state.category]);
        if (state.topic !== "all") labels.push(state.topic === "Data Agent" ? "Agent" : state.topic);
        filterCaption.textContent = labels.join(" · ");
      }
      if (count) count.textContent = phase ? "—" : String(resultCount);
      if (countLabel) countLabel.textContent = phase === "loading" ? "正在查找" :
        (phase === "error" ? "加载失败" : (active ? "条匹配" : "条资讯"));
    }
    function restoreInitialTimeline() {
      renderVersion += 1;
      if (timer) win.clearTimeout(timer);

      retryMore = false;
      state = { q: "", topic: "all", category: "", editorial: false, page: 1 };
      if (qInput) qInput.value = "";
      if (qClear) qClear.style.display = "none";
      root.innerHTML = initialTimeline;
      syncTodayLabels();
      syncSearchControls(total);
      if (more) {
        more.disabled = false;
        more.hidden = initialMoreHidden;
        more.textContent = initialMoreText;
      }
      syncChips();
      persistUrl();
      if (typeof win.dhInitFav === "function") win.dhInitFav();
    }
    function refresh() {
      var requestVersion = ++renderVersion;
      var filteredRequest = hasActiveFilter(state);
      syncSearchControls(count ? count.textContent : total, !allEvents && filteredRequest ? "loading" : "");
      if (!allEvents && filteredRequest) {
        root.innerHTML = '<div class="scard" role="status" style="color:var(--sub)">正在加载筛选结果…</div>';
        if (more) more.hidden = true;
      }
      return fetchEvents().then(function (events) {
        if (requestVersion !== renderVersion) return null;
        var result = visibleEvents(events, state, pageSize);
        retryMore = false;
        syncSearchControls(result.filtered.length);
        root.innerHTML = renderTimeline(result.visible, topRanks, state.editorial, state.q) ||
          (qualityPath && !qualityPath.hidden ? "" : renderNoResults());
        syncTodayLabels();
        if (more) {
          more.disabled = false;
          more.hidden = result.visible.length >= result.filtered.length;
          more.textContent = "加载更多（" + result.visible.length + "/" + result.filtered.length + "）";
        }
        if (typeof win.dhInitFav === "function") win.dhInitFav();
        if (win.DataHotAnalytics && typeof win.DataHotAnalytics.observeList === "function") {
          win.DataHotAnalytics.observeList(root);
        }
        persistUrl();
        return result;
      }).catch(function () {
        if (requestVersion !== renderVersion) return null;
        payloadPromise = null;
        allEvents = null;
        if (hasActiveFilter(state)) {
          root.innerHTML = renderLoadFailure();
          syncSearchControls(0, "error");
          if (more) more.hidden = true;
          persistUrl();
        } else if (more) {
          retryMore = true;
          more.hidden = false; more.disabled = false; more.textContent = "加载失败，点击重试";
        }
        return null;
      });
    }

    if (count) count.textContent = String(total);
    if (qInput) qInput.value = state.q;
    syncSearchControls(total);
    function syncChips() {
      doc.querySelectorAll(".home-filters .fchip").forEach(function (chip) {
        var isAll = chip.dataset.topic === "all";
        var isEditorial = chip.dataset.editorial === "true";
        var selected = isAll
          ? (!state.editorial && !state.category && state.topic === "all")
          : (isEditorial ? state.editorial : (chip.dataset.category
            ? chip.dataset.category === state.category
            : chip.dataset.topic === state.topic));
        chip.classList.toggle("on", selected);
        chip.setAttribute("aria-pressed", selected ? "true" : "false");
      });
      syncFilterDisclosure(doc);
    }
    doc.querySelectorAll(".home-filters .fchip").forEach(function (chip) {
      chip.addEventListener("click", function () {
        state = filterStateAfterSelection(state, {
          all: chip.dataset.topic === "all",
          editorial: chip.dataset.editorial === "true",
          primary: chip.dataset.primary === "true",
          category: chip.dataset.category || "",
          topic: (chip.dataset.category || chip.dataset.editorial) ? "" : (chip.dataset.topic || "")
        });
        syncChips();
        refresh();
      });
    });
    syncChips();
    var timer = null;
    if (qInput) qInput.addEventListener("input", function () {
      if (timer) win.clearTimeout(timer);
      if (qClear) qClear.style.display = qInput.value ? "" : "none";
      timer = win.setTimeout(function () { state.q = qInput.value.trim(); state.page = 1; refresh(); }, 160);
    });
    if (filterReset) filterReset.addEventListener("click", function () {
      restoreInitialTimeline();
      if (qInput) qInput.focus();
    });
    if (qClear) qClear.addEventListener("click", function () {
      if (timer) win.clearTimeout(timer);
      qInput.value = ""; state.q = ""; state.page = 1; refresh(); qInput.focus();
    });
    if (more) more.addEventListener("click", function () {
      if (more.disabled) return;
      if (!retryMore) state.page += 1;
      more.disabled = true;
      more.textContent = "正在加载…";
      refresh();
    });
    doc.querySelectorAll("[data-home-top]").forEach(function (link) {
      link.addEventListener("click", function (event) {
        if (!isPlainPrimaryClick(event)) return;
        event.preventDefault();
        scrollHomeToTop(preferredScrollBehavior(win));
      });
    });
    if (backToTop) backToTop.addEventListener("click", function () {
      scrollHomeToTop(preferredScrollBehavior(win));
    });
    win.addEventListener("scroll", queueBackToTopSync, { passive: true });
    win.addEventListener("resize", queueBackToTopSync);
    syncTodayLabels();
    syncBackToTop();

    root.addEventListener("click", function (event) {
      if (event.target.closest && event.target.closest("[data-filter-retry]")) {
        refresh();
      } else if (event.target.closest && event.target.closest("[data-filter-clear]")) {
        restoreInitialTimeline();
        if (qInput) qInput.focus();
      }
    });

    doc.addEventListener("click", function (event) {
      var card = event.target.closest && event.target.closest(".item,.hot");
      if (!card) return;
      var detailLink = event.target.closest && event.target.closest('a[href^="e/"]');
      var cardNavigation = !event.target.closest("a,button,details,summary") && card.dataset.link;
      if (card.classList.contains("item") && (detailLink || cardNavigation)) saveHomePosition(card);
      if (cardNavigation) win.location.href = card.dataset.link;
    });

    var initialSnapshot = reader ? snapshotFromHistory(reader.view(win.location), state)
      : restoreInitialSnapshot ? snapshotFromHistory(win.history.state, state) : null;
    if (!restoreInitialSnapshot && win.history.state && win.history.state[HOME_HISTORY_KEY]) {
      var cleanHistoryState = Object.assign({}, win.history.state);
      delete cleanHistoryState[HOME_HISTORY_KEY];
      win.history.replaceState(
        cleanHistoryState, "", win.location.pathname + searchForState(state) + win.location.hash
      );
    }
    var initialRender = null;
    if (state.q || state.topic !== "all" || state.category || state.editorial || state.page > 1) initialRender = refresh();
    else {
      var prefetch = function () { fetchEvents().catch(function () {}); };
      if (typeof win.requestIdleCallback === "function") win.requestIdleCallback(prefetch, { timeout: 1500 });
      else win.setTimeout(prefetch, 500);
    }
    if (forceTopAtBoot) {
      if (initialRender) initialRender.then(function () { scrollHomeToTop("auto"); });
      else scrollHomeToTop("auto");
    } else if (initialSnapshot) {
      if (initialRender) initialRender.then(function () { restoreHomePosition(initialSnapshot); });
      else restoreHomePosition(initialSnapshot);
    }
    win.addEventListener("pageshow", function (event) {
      syncFreshness(doc);
      if (consumeHomeTopRequest(win)) {
        restoredSnapshot = false;
        scrollHomeToTop("auto");
        return;
      }
      if (!event.persisted) return;
      restoredSnapshot = false;
      var snapshot = snapshotFromHistory(win.history.state, state);
      if (snapshot) restoreHomePosition(snapshot);
    });
  }

  return {
    freshnessLabel: freshnessLabel,
    escapeHtml: escapeHtml,
    stateFromSearch: stateFromSearch,
    searchForState: searchForState,
    historyStateWithSnapshot: historyStateWithSnapshot,
    snapshotFromHistory: snapshotFromHistory,
    filterStateAfterSelection: filterStateAfterSelection,
    orderedEvents: orderedEvents,
    filterEvents: filterEvents,
    visibleEvents: visibleEvents,
    hasActiveFilter: hasActiveFilter,
    initFilterDisclosure: initFilterDisclosure,
    syncFilterDisclosure: syncFilterDisclosure,
    consumeHomeTopRequest: consumeHomeTopRequest,
    shouldShowBackToTop: shouldShowBackToTop,
    preferredScrollBehavior: preferredScrollBehavior,
    isPlainPrimaryClick: isPlainPrimaryClick,
    navigationType: navigationType,
    shouldRestoreInitialSnapshot: shouldRestoreInitialSnapshot,
    renderLoadFailure: renderLoadFailure,
    renderNoResults: renderNoResults,
    topRanksFromIds: topRanksFromIds,
    renderTimeline: renderTimeline,
    boot: boot
  };
});
