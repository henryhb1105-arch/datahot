(function (root, factory) {
  "use strict";
  var api = factory(typeof module === "object" && module.exports ? require("./reading-profile.js") : root.DataHotReading, typeof module === "object" && module.exports ? require("./content-affinity.js") : root.DataHotAffinity);
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.DataHotForMe = api;
  if (root && root.document) api.boot(root);
})(typeof globalThis !== "undefined" ? globalThis : this, function (reading, affinity) {
  "use strict";

  // Reconstruct the exact object payload; missing sparse values stay absent.
  function decode(payload) {
    if (Array.isArray(payload.events)) return payload;
    if (payload.transport !== "datahot-columns-v1" ||
        !Number.isSafeInteger(payload.count) || payload.count < 0 || payload.count > 100000 ||
        !payload.meta || !payload.columns) throw new Error("Invalid lite transport");
    var events = Array.from({length: payload.count}, function () { return {}; });
    Object.keys(payload.columns).forEach(function (key) {
      if (["__proto__", "constructor", "prototype"].indexOf(key) >= 0) throw new Error("Unsafe column");
      var column = payload.columns[key];
      if (Array.isArray(column)) {
        if (column.length !== events.length) throw new Error("Invalid column length");
        column.forEach(function (value, i) { events[i][key] = value; });
      } else {
        if (!column || !Array.isArray(column.rows) || !Array.isArray(column.values) ||
            column.rows.length !== column.values.length) throw new Error("Invalid sparse column");
        var previous = -1;
        column.rows.forEach(function (i, j) {
          if (!Number.isInteger(i) || i <= previous || i >= events.length) throw new Error("Invalid row");
          previous = i;
          events[i][key] = column.values[j];
        });
      }
    });
    return Object.assign({}, payload.meta, {events: events});
  }

  var STORAGE_KEY = "dh_for_me_v1";
  var SESSION_BASELINE_KEY = "dh_for_me_session_baseline_v1";
  var FAVORITES_KEY = "dh_favs";
  var FEEDBACK_KEY = "dh_content_feedback_v1";
  var EXPOSURE_KEY = "dh_for_me_exposure_v1", VISIT_KEY = "dh_for_me_visit_v1", ROUND_KEY = "dh_for_me_round_v1";
  var DAY = 86400000, VISIT_GAP = 30 * 60000, REVALIDATE_GAP = 5 * 60000;

  // Apply only the user's changes to the latest stored value. An unchanged
  // stale field must neither overwrite another tab nor resurrect a deletion.
  function mergeStateChange(before, after, latest) {
    before = normalizeState(before); after = normalizeState(after); latest = normalizeState(latest);
    ["tasks", "topics", "vendors", "products", "dismissed"].forEach(function(key) {
      var removed = before[key].filter(function(id) {return after[key].indexOf(id)<0;});
      var added = after[key].filter(function(id) {return before[key].indexOf(id)<0;});
      latest[key] = uniqueStrings(latest[key].filter(function(id) {return removed.indexOf(id)<0;}).concat(added), key==="dismissed"?200:50);
    });
    new Set(Object.keys(before.read).concat(Object.keys(after.read))).forEach(function(id) {
      if (before.read[id] === after.read[id]) return;
      if (after.read[id]) latest.read[id] = after.read[id]; else delete latest.read[id];
    });
    ["setupDone", "lastVisit"].forEach(function(key) {if(before[key]!==after[key]) latest[key]=after[key];});
    return normalizeState(latest);
  }
  function localDay(now) {var d=new Date(now);return [d.getFullYear(),d.getMonth()+1,d.getDate()].join("-");}
  function visitState(raw, now, preserve) {
    raw = raw && typeof raw==="object" ? raw : {};
    var valid = Number.isFinite(raw.id) && raw.id>0 && raw.id<=now;
    var previous = (Array.isArray(raw.previous)?raw.previous:[]).filter(function(t){return Number.isFinite(t)&&t>now-14*DAY&&t<now;}).slice(-2);
    if (valid && (preserve || (raw.day===localDay(now) && now-Number(raw.lastActive)<VISIT_GAP))) {
      return {id:raw.id,day:raw.day,lastActive:now,previous:previous};
    }
    if (valid && raw.id>now-14*DAY && previous.indexOf(raw.id)<0) previous.push(raw.id);
    return {id:now,day:localDay(now),lastActive:now,previous:previous.slice(-2)};
  }
  function normalizeExposure(raw, now) {
    var entries = {}, source = raw && raw.entries || {};
    Object.keys(source).filter(function(id){return /^[A-Za-z0-9_-]{1,64}$/.test(id);}).map(function(id) {
      var row=source[id]||{};
      function times(values) {return Array.from(new Set((Array.isArray(values)?values:[]).filter(function(t){return Number.isFinite(t)&&t>now-14*DAY&&t<=now;}))).sort(function(a,b){return a-b;}).slice(-4);}
      return {id:id,seen:times(row.seen),lead:times(row.lead)};
    }).filter(function(row){return row.seen.length;}).sort(function(a,b){return b.seen[b.seen.length-1]-a.seen[a.seen.length-1];}).slice(0,200).forEach(function(row) {entries[row.id]={seen:row.seen,lead:row.lead};});
    return {version:1,entries:entries};
  }
  function recordExposure(raw, id, visit, lead, now) {
    var clean=normalizeExposure(raw,now);
    if (!/^[A-Za-z0-9_-]{1,64}$/.test(id)) return clean;
    var row=clean.entries[id]||{seen:[],lead:[]};
    if(row.seen.indexOf(visit)<0) row.seen.push(visit);
    if(lead&&row.lead.indexOf(visit)<0) row.lead.push(visit);
    clean.entries[id]=row;return normalizeExposure(clean,now);
  }
  function exposureSeconds(previous, input) {
    return input.visible && input.focused && input.ratio>=0.5
      ? Math.min(3,previous+Math.max(0,Math.min(1,input.elapsed||0))) : 0;
  }
  function fatigue(event, state) {
    var prior=state.visit && state.visit.previous || [], row=state.exposure && state.exposure.entries[event.event_id];
    if (state.reading && state.reading.enabled===false || prior.length<2 || !row) return 0;
    return prior.every(function(id){return row.lead.indexOf(id)>=0;}) ? 8 : 0;
  }
  function completeIntroduction(event) {
    return event.enrichment_status!=="pending" && event.body_review_required!==true && String(event.zh_summary||"").trim().length>0;
  }
  // A repeated lead can yield only to a close, qualified alternative. Keep
  // every other item's relative order and retain the original article.
  function rotateLead(list, state, now) {
    if(list.length<2 || !completeIntroduction(list[0]) || !fatigue(list[0],state)) return list;
    var first=list[0], firstScore=scoreEvent(first,state,now), firstQuality=Number(first.quality_score)||Number(first.importance)||50;
    var next=list.findIndex(function(event,index) {
      var quality=Number(event.quality_score)||Number(event.importance)||50;
      return index>0 && completeIntroduction(event) && !isRead(event,state) && !fatigue(event,state) &&
        (!personal(state)||relevant(event,state)) && quality>=firstQuality-10 &&
        Math.abs(scoreEvent(event,state,now)-firstScore)<=8;
    });
    return next<0 ? list : [list[next]].concat(list.slice(0,next),list.slice(next+1));
  }
  function preferenceKey(state) {return JSON.stringify([state.tasks,state.topics,state.vendors,state.products]);}
  function snapshotGroups(grouped) {
    var result={};["must","feed","work","discovery","ranked"].forEach(function(key){result[key]=(key!=="ranked" && grouped.queues ? grouped.queues[key] : grouped[key]).map(function(e){return e.event_id;});});return result;
  }
  function restoreGroups(snapshot, events, state) {
    var byId=new Map(events.map(function(e){return [e.event_id,e];})), result={};
    ["must","feed","work","discovery","ranked"].forEach(function(key){
      result[key]=uniqueStrings(snapshot[key],1000).map(function(id){return byId.get(id);}).filter(function(e){
        return e && state.dismissed.indexOf(e.event_id)<0 && e.promotion_suppressed!==true && e.enrichment_status!=="rejected" &&
          (key==="ranked" || (!isRead(e,state) && !(state.reading && state.reading.muted||[]).includes("article:"+e.event_id)));
      });
    });return result;
  }
  var TOPIC_PRIORITY = [
    "Data Agent", "平台AI化", "语义层", "ChatBI", "BI变局", "实时分析", "湖仓",
    "数据人", "组织人才", "财务经营", "销售增长", "客户运营", "供应链", "风险管理"
  ];

  var TASKS = [
    {id: "agent", label: "搭建 Data Agent", topics: ["Data Agent", "语义层", "ChatBI"], pattern: /agent|智能体|语义层|工具调用|评测/i},
    {id: "platform", label: "数据平台选型", topics: ["湖仓", "实时分析", "平台AI化"], pattern: /成本|性能|迁移|兼容|湖仓|benchmark|pricing/i},
    {id:"practice", label:"找业务实践", topics:TOPIC_PRIORITY.slice(8), pattern:/业务决策|工业质检|智能制造|运营实践|经营分析|业务落地/},
    {id: "design", label: "研究 AI 产品设计", topics: ["ChatBI", "BI变局"], pattern: /交互|产品设计|界面|用户体验|体验设计|dashboard|copilot/i}
  ];
  var DEFAULT_HOME_KEY = "dh_default_home_v1";
  // Selection terms such as pricing also occur in unrelated software announcements.
  var PLATFORM_CONTEXT = /数据平台|数据库|数仓|湖仓|数据仓库|数据湖|数据管道|查询引擎|实时分析|\b(?:data\s+(?:platform|warehouse|lake|pipeline|analytics)|databases?|lakehouse|SQL|ETL|ELT|Snowflake|Databricks|BigQuery|Redshift|ClickHouse|DuckDB|PostgreSQL|MySQL|dbt|Trino|Doris|StarRocks)\b/i;
  function taskReasons(event, state) {
    var text = [event.zh_title, event.zh_summary].join(" ");
    return TASKS.filter(function (task) {
      return (state.tasks || []).indexOf(task.id) >= 0 &&
        (task.topics.some(function (topic) { return (event.topics || []).indexOf(topic) >= 0; }) || (task.pattern.test(text) && (task.id !== "platform" || PLATFORM_CONTEXT.test(text))));
    }).map(function (task) { return {kind: "task", value: task.id}; });
  }
  function isRead(event, state) { return Boolean(state.read[event.event_id] || (state.reading && state.reading.enabled && state.reading.entries[event.event_id])); }
  function inferred(event, state) { return affinity ? affinity.match(event, state.affinity) : []; }
  function relevant(event, state) { return matchReasons(event, state).length > 0 || inferred(event, state).length > 0; }
  function personal(state) { return follows(state).length > 0 || (state.tasks || []).length > 0 || Object.keys(state.affinity && state.affinity.matches || {}).length > 0; }
  function readingOrder(unread, state, now, personalized, baseline) {
    if (!state.frontPage || !state.frontPage.length) return unread;
    var front = new Set(state.frontPage.slice(0,5));
    var recent = now - 7 * DAY, since = Date.parse(baseline);
    var eligible = unread.filter(function (event) {
      return eventTime(event) >= recent && eventTime(event) <= now &&
        completeIntroduction(event) && !event.talk_preview;
    });
    if (!eligible.length) return unread;
    var selected = [], seen = new Set(), publishers = new Map();
    function take(entries, sourceCap, count) {
      entries.some(function (event) {
        if (selected.length >= count) return true;
        var source = primarySource(event);
        if (seen.has(event.event_id) || (publishers.get(source)||0) >= sourceCap) return false;
        selected.push(event); seen.add(event.event_id);
        publishers.set(source, (publishers.get(source)||0)+1);
        return false;
      });
    }
    if (personalized) {
      // Explicit follows take precedence over differences from the public feed.
      take(eligible.filter(function (e) {return eventTime(e,'published') > since;}), 1, 2);
    } else {
      var fresh = eligible.filter(function (e) {return !front.has(e.event_id);});
      take(fresh.filter(function (e) {
        return (e.topics||[]).some(function (t) {return TOPIC_PRIORITY.slice(8).includes(t);});
      }), 1, 1);
      take(fresh, 1, 3);
      take(fresh, 2, 3);
      take(fresh, Infinity, 3);
    }
    take(eligible, 1, 5);
    take(eligible, 2, 5);
    return selected.concat(unread.filter(function (e) {return !seen.has(e.event_id);}));
  }
  function sections(events, state, now, baseline) {
    var personalized = personal(state);
    var allRanked = rankEvents(events, state, now, false);
    var ranked = personalized ? allRanked.filter(function (event) { return relevant(event, state); }) : allRanked;
    var unread = ranked.filter(function (event) { return !isRead(event, state); });
    unread = readingOrder(unread, state, now, personalized, baseline);
    var cutoff = now - 7 * 86400000;
    var picks = unread.filter(function(event) {
      return event.enrichment_status !== "pending" && event.body_review_required !== true &&
        String(event.zh_summary || "").trim().length > 0 &&
        (eventTime(event) >= cutoff || inferred(event,state).length);
    });
    var must = rotateLead(picks, state, now).slice(0, 3), used = new Set(must.map(function (event) {return event.event_id;}));
    var updates = unread.filter(function (event) {
      return !used.has(event.event_id) && (baseline ? isNewSince(event, baseline) : eventTime(event, "first_seen") >= cutoff);
    }).slice(0, 12);
    updates.forEach(function (event) {used.add(event.event_id);});
    var work = unread.filter(function (event) {
      return !used.has(event.event_id) && ((event.focus || {}).practical || event.shelf === "reference" || taskReasons(event, state).length);
    }).slice(0, 6);
    work.forEach(function (event) {used.add(event.event_id);});
    var discovery = personalized ? allRanked.filter(function (event) {
      return !isRead(event, state) && !used.has(event.event_id) && !relevant(event, state) && eventTime(event) >= cutoff;
    }).slice(0, 2) : [];
    var feed = personalized ? updates : unread.filter(function(event){return !must.some(function(item){return item.event_id===event.event_id;});}).slice(0,12);
    if(!must.length) {
      if(feed.length) feed=rotateLead(feed,state,now);
      else if(work.length) work=rotateLead(work,state,now);
      else discovery=rotateLead(discovery,state,now);
    }
    // Seed every visible group before allocating reserves, so a hidden group
    // or a future priority pick cannot steal a card already shown elsewhere.
    var queues={must:must.slice(),feed:feed.slice(),work:personalized?work.slice():[],discovery:discovery.slice()};
    var assigned=new Set([].concat(queues.must,queues.feed,queues.work,queues.discovery).map(function(e){return e.event_id;}));
    allRanked.forEach(function(event) {
      if(assigned.has(event.event_id) || isRead(event,state)) return;
      var target="";
      if(personalized && !relevant(event,state)) {if(eventTime(event)>=cutoff) target="discovery";}
      else if(completeIntroduction(event) && (eventTime(event)>=cutoff || inferred(event,state).length)) target="must";
      else if(!personalized || (baseline ? isNewSince(event,baseline) : eventTime(event,"first_seen")>=cutoff)) target="feed";
      else if((event.focus||{}).practical || event.shelf==="reference" || taskReasons(event,state).length) target="work";
      if(target) {queues[target].push(event);assigned.add(event.event_id);}
    });
    return {must: must, updates: updates, feed:feed, work: work, discovery: discovery, ranked: ranked,queues:queues};
  }

  function uniqueStrings(values, maximum) {
    var seen = Object.create(null);
    return (Array.isArray(values) ? values : []).reduce(function (output, value) {
      var clean = String(value || "").trim().slice(0, 80);
      if (!clean || seen[clean] || output.length >= maximum) return output;
      seen[clean] = true;
      output.push(clean);
      return output;
    }, []);
  }

  function normalizeState(raw) {
    var source = raw && typeof raw === "object" ? raw : {};
    var read = {};
    Object.keys(source.read && typeof source.read === "object" ? source.read : {}).slice(-500).forEach(function (id) {
      if (/^[A-Za-z0-9_-]{1,64}$/.test(id)) read[id] = String(source.read[id] || "").slice(0, 40);
    });
    return {
      version: 1,
      tasks: uniqueStrings(source.tasks, 3).filter(function (id) {return TASKS.some(function (t) {return t.id === id;});}),
      setupDone: source.setupDone === true,
      topics: uniqueStrings(source.topics, 50),
      vendors: uniqueStrings(source.vendors, 50),
      products: uniqueStrings(source.products, 50).filter(function (id) { return /^[a-z][a-z0-9-]{1,63}$/.test(id); }),
      dismissed: uniqueStrings(source.dismissed, 200),
      read: read,
      lastVisit: /^\d{4}-\d{2}-\d{2}T/.test(String(source.lastVisit || "")) ? String(source.lastVisit) : ""
    };
  }

  function follows(state) {
    return (state.products || []).map(function (value) { return { kind: "product", value: value }; })
      .concat(state.topics.map(function (value) { return { kind: "topic", value: value }; }))
      .concat(state.vendors.map(function (value) { return { kind: "vendor", value: value }; }));
  }

  function eventTime(event, field) {
    var value = field ? event[field] : (event.published || event.first_seen);
    var parsed = Date.parse(String(value || ""));
    return Number.isFinite(parsed) ? parsed : 0;
  }

  function matchReasons(event, state) {
    var topics = Array.isArray(event.topics) ? event.topics : [];
    var vendors = Array.isArray(event.vendors) ? event.vendors : [];
    return taskReasons(event, state).concat(state.topics.filter(function (value) { return topics.indexOf(value) >= 0; }).map(function (value) {
      return { kind: "topic", value: value };
    }).concat(state.vendors.filter(function (value) { return vendors.indexOf(value) >= 0; }).map(function (value) {
      return { kind: "vendor", value: value };
    })).concat((state.products || []).filter(function (value) { return (event.product_ids || []).indexOf(value) >= 0; }).map(function (value) {
      return { kind: "product", value: value };
    })));
  }

  function normalizeFeedbackStore(raw) {
    var source = raw && typeof raw === "object" ? raw : {};
    var entries = {};
    Object.keys(source.entries && typeof source.entries === "object" ? source.entries : {}).slice(-300).forEach(function (id) {
      var row = source.entries[id];
      if (!/^[a-f0-9]{12}$/.test(id) || !row || ["useful", "not_useful"].indexOf(row.value) < 0) return;
      entries[id] = {
        value: row.value, reason: String(row.reason || ""),
        topics: uniqueStrings(row.topics, 8), vendors: uniqueStrings(row.vendors, 8),
        source: String(row.source || "").trim().slice(0, 80)
      };
    });
    return { version: 1, entries: entries };
  }

  function overlap(left, right) {
    var wanted = new Set(Array.isArray(right) ? right : []);
    return (Array.isArray(left) ? left : []).filter(function (value) { return wanted.has(value); }).length;
  }

  function primarySource(event) {
    return event.items && event.items[0] ? String(event.items[0].source || "") : "";
  }

  function feedbackSignal(event, feedback) {
    var entries = feedback && feedback.entries && typeof feedback.entries === "object" ? feedback.entries : {};
    var eventId = String(event.event_id || "");
    var signal = 0;
    Object.keys(entries).forEach(function (id) {
      var row = entries[id];
      var positive = row.value === "useful";
      if (id === eventId) {
        signal += positive ? 45 : -100;
        return;
      }
      // Generalize feedback through article content, never a shared broad label.
    });
    return Math.max(-100, Math.min(45, signal));
  }

  function fitScore(event, state, feedback) {
    var explicit = Math.min(state.affinity && state.affinity.positive ? 18 : 45, matchReasons(event, state).length * 35);
    return Math.max(0, Math.min(100, 50 + explicit + feedbackSignal(event, feedback)));
  }

  function scoreEvent(event, state, now) {
    var ageDays = Math.max(0, (now - eventTime(event)) / 86400000);
    var freshness = Math.max(0, 18 - ageDays * 1.7);
    var quality = Math.max(0, Math.min(100, Number(event.quality_score) || Number(event.importance) || 50));
    var trend = Math.max(0, Math.min(100, Number(event.trend_score) || Number(event.heat) || 0));
    var fit = fitScore(event, state, state.feedback);
    var sourceBonus = Math.min(12, Math.max(0, ((event.items || []).length - 1) * 4));
    var favoriteBonus = state.favorites && state.favorites.indexOf(String(event.event_id || "")) >= 0 ? 10 : 0;
    var direction = !personal(state) && event.focus && Number.isInteger(event.focus.priority) && event.focus.priority>=0 && event.focus.priority<=5
      ? Math.max(0, 5-event.focus.priority)*0.6 + (event.focus.practical?1:0) : 0;
    return quality * 0.4 + trend * (state.affinity && state.affinity.positive ? 0.1 : 0.25) + fit + freshness + sourceBonus + favoriteBonus + direction + (affinity ? affinity.score(event, state.affinity) : 0);
  }

  function rankEvents(events, state, now, requireMatch) {
    var dismissed = new Set(state.dismissed || []);
    return (Array.isArray(events) ? events : []).filter(function (event) {
      var id = String(event.event_id || "");
      if (!/^[A-Za-z0-9_-]{1,64}$/.test(id) || dismissed.has(id) || event.promotion_suppressed === true || event.enrichment_status === "rejected") return false;
      return !requireMatch || relevant(event, state);
    }).map(function (event) {
      return { event: event, score: scoreEvent(event, state, now), time: eventTime(event) };
    }).sort(function (left, right) {
      var a = left.event, b = right.event;
      if (isRead(a, state) !== isRead(b, state)) return isRead(a, state) ? 1 : -1;
      var score = right.score - left.score;
      if (score) return score;
      return right.time - left.time || String(a.event_id).localeCompare(String(b.event_id));
    }).map(function (row) { return row.event; });
  }

  function isNewSince(event, baseline) {
    if (!baseline) return false;
    var since = Date.parse(baseline);
    if (!Number.isFinite(since)) return false;
    return eventTime(event, "first_seen") > since;
  }

  // Collection time is not publication time: an older reference can be newly added.
  function readerContext(event, baseline) {
    var published = eventTime(event, "published");
    var collected = eventTime(event, "first_seen");
    var date = published || collected ? new Date((published || collected) + 8 * 3600000).toISOString().slice(0,10) : "";
    return {
      badge: isNewSince(event, baseline) ? "新收录" : "",
      date: date,
      dateLabel: event.source_date_label || (date ? (published ? "发布 " : "收录 ") + date : "日期未注明"),
      reason: event.enrichment_status === "pending" ? "中文摘要与推荐理由尚未生成" : event.body_gap || ""
    };
  }

  function buildSuggestions(events, products) {
    var topicCounts = Object.create(null);
    var vendorCounts = Object.create(null);
    (events || []).forEach(function (event) {
      uniqueStrings(event.topics, 10).forEach(function (value) { topicCounts[value] = (topicCounts[value] || 0) + 1; });
      uniqueStrings(event.vendors, 10).forEach(function (value) { vendorCounts[value] = (vendorCounts[value] || 0) + 1; });
    });
    var topics = Object.keys(topicCounts).sort(function (a, b) {
      var ai = TOPIC_PRIORITY.indexOf(a); var bi = TOPIC_PRIORITY.indexOf(b);
      ai = ai < 0 ? 999 : ai; bi = bi < 0 ? 999 : bi;
      return ai - bi || topicCounts[b] - topicCounts[a] || a.localeCompare(b);
    }).slice(0, TOPIC_PRIORITY.length).map(function (value) { return { kind: "topic", value: value, count: topicCounts[value] }; });
    var vendors = Object.keys(vendorCounts).sort(function (a, b) {
      return vendorCounts[b] - vendorCounts[a] || a.localeCompare(b);
    }).slice(0, 8).map(function (value) { return { kind: "vendor", value: value, count: vendorCounts[value] }; });
    return (products || []).map(function (product) {
      return { kind: "product", value: product.id, label: product.name };
    }).concat(topics, vendors);
  }

  function boot(win) {
    var doc = win.document;
    var config = doc.getElementById("forMeDataConfig");
    if (!config) return;
    var storage = null; var session = null;
    try { storage = win.localStorage; session = win.sessionStorage; } catch (_error) {}

    function loadJson(store, key, fallback) {
      if (!store) return fallback;
      try { return JSON.parse(store.getItem(key) || "null") || fallback; } catch (_error) { return fallback; }
    }
    function saveJson(store, key, value) {
      if (!store) return false;
      try { store.setItem(key, JSON.stringify(value)); return true; } catch (_error) { return false; }
    }
    function setSession(key, value) {
      if (!session) return;
      try { session.setItem(key, value); } catch (_error) {}
    }
    function getSession(key) {
      if (!session) return "";
      try { return session.getItem(key) || ""; } catch (_error) { return ""; }
    }

    var state = normalizeState(loadJson(storage, STORAGE_KEY, {}));
    var savedState = normalizeState(state);
    state.favorites = uniqueStrings(loadJson(storage, FAVORITES_KEY, []), 500);
    state.feedback = normalizeFeedbackStore(loadJson(storage, FEEDBACK_KEY, {}));
    var baseline = getSession(SESSION_BASELINE_KEY);
    if (!baseline) {
      baseline = state.lastVisit;
      setSession(SESSION_BASELINE_KEY, baseline || "first");
    } else if (baseline === "first") {
      baseline = "";
    }
    state.lastVisit = new Date().toISOString();
    saveState();

    try {
      var followParam = new URL(win.location.href).searchParams.get("follow") || "";
      var separator = followParam.indexOf(":");
      if (separator > 0) {
        var kind = followParam.slice(0, separator);
        var value = followParam.slice(separator + 1).trim().slice(0, 80);
        if ((kind === "topic" || kind === "vendor" || (kind === "product" && /^[a-z][a-z0-9-]{1,63}$/.test(value))) && value) addFollow(kind, value);
        if (win.history && win.history.replaceState) win.history.replaceState({}, "", win.location.pathname + win.location.hash);
      }
    } catch (_error) {}

    var refs = {
      work: doc.getElementById("fmWork"), workList: doc.getElementById("fmWorkList"), readList: doc.getElementById("fmReadList"),
      notice: doc.getElementById("fmNotice"),
      loading: doc.getElementById("fmLoading"), content: doc.getElementById("fmContent"), error: doc.getElementById("fmError"),
      setup: doc.getElementById("fmSetup"), suggestions: doc.getElementById("fmSuggestions"), progress: doc.getElementById("fmProgress"),
      customize: doc.getElementById("fmCustomize"), visit: doc.getElementById("fmVisit"), newCount: doc.getElementById("fmNewCount"),
      must: doc.getElementById("fmMust"), mustList: doc.getElementById("fmMustList"), feed: doc.getElementById("fmFeed"),
      feedList: doc.getElementById("fmFeedList"), watch: doc.getElementById("fmWatch"), discovery: doc.getElementById("fmDiscovery"),
      discoveryList: doc.getElementById("fmDiscoveryList"), empty: doc.getElementById("fmEmpty")
    };
    var events = [], frontPage = [];
    var products = [], productNames = {};
    var setupOpen = false;
    var settingsDialog = doc.getElementById("fmSettings");
    var setupStep = 1;
    var now = Date.now(), storedRound = loadJson(session, ROUND_KEY, null);
    var navigation = win.performance && win.performance.getEntriesByType("navigation")[0];
    var historyReturn = navigation && navigation.type === "back_forward";
    var keepRound = storedRound && storedRound.version===2 && storedRound.visit && storedRound.groups &&
      (historyReturn || (storedRound.visit.day === localDay(now) && now - storedRound.lastActive < VISIT_GAP));
    var round = keepRound ? storedRound : makeRound(visitState(loadJson(storage, VISIT_KEY, {}), now, false));
    var storedExposure=loadJson(storage,EXPOSURE_KEY,{});
    var exposureMemory = normalizeExposure(storedExposure, now);
    if(storedExposure.entries && JSON.stringify(storedExposure)!==JSON.stringify(exposureMemory)) saveJson(storage,EXPOSURE_KEY,exposureMemory);
    var exposureObserver = null, exposureTimer = null, exposureCards = [], lastTick = 0;
    var lastFetch = 0, lastFetchFailed = false, fetching = null, etag = "", ready = false, localSignature = "", lastTouch = 0, departed = false;
    round.lastActive = now;
    var sharedVisit=loadJson(storage,VISIT_KEY,{});
    if(!sharedVisit.id || sharedVisit.id<=round.visit.id) saveJson(storage, VISIT_KEY, round.visit);
    saveRound();

    function makeRound(visit) {return {version:2,visit:visit,time:Date.now(),lastActive:Date.now(),groups:null,preferences:preferenceKey(state),personalized:false};}
    function saveRound() {saveJson(session, ROUND_KEY, round);}
    function touchRound() {
      if(!round) return;
      var time=Date.now();round.lastActive=time;
      // An older tab must not replace a newer visit started by another tab.
      var shared=loadJson(storage,VISIT_KEY,round.visit);
      if(shared.id===round.visit.id) {shared.lastActive=time;saveJson(storage,VISIT_KEY,shared);}
      saveRound();lastTouch=time;
    }
    function stopExposure() {
      if(exposureObserver) exposureObserver.disconnect();
      if(exposureTimer) win.clearInterval(exposureTimer);
      exposureObserver=null;exposureTimer=null;exposureCards=[];
    }
    function observeExposure() {
      stopExposure();
      if(!win.IntersectionObserver || !ready || !state.reading || !state.reading.enabled) return;
      var lead="";
      [refs.must,refs.feed,refs.work,refs.discovery].forEach(function(section) {
        if(section.hidden) return;
        section.querySelectorAll(".fm-signal").forEach(function(node) {
          if(!lead) lead=node.dataset.eventId;
          exposureCards.push({node:node,id:node.dataset.eventId,ratio:0,seconds:0,done:false});
        });
      });
      exposureObserver=new win.IntersectionObserver(function(entries) {
        entries.forEach(function(entry) {var card=exposureCards.find(function(row){return row.node===entry.target;});if(card) {card.ratio=entry.isIntersecting?entry.intersectionRatio:0;if(card.ratio<0.5) card.seconds=0;}});
      },{threshold:[0,0.5,1]});
      exposureCards.forEach(function(card){exposureObserver.observe(card.node);});
      lastTick=win.performance.now();
      exposureTimer=win.setInterval(function() {
        var tick=win.performance.now(), elapsed=(tick-lastTick)/1000;lastTick=tick;
        var allowed=doc.visibilityState==="visible" && doc.hasFocus() && !settingsDialog.open;
        exposureCards.forEach(function(card) {
          if(card.done) return;
          card.seconds=exposureSeconds(card.seconds,{visible:allowed,focused:allowed,ratio:card.ratio,elapsed:elapsed});
          if(card.seconds<3) return;
          card.done=true;
          // Read the latest store at the moment of writing, not an old tab snapshot.
          var current=loadJson(storage,EXPOSURE_KEY,exposureMemory);
          exposureMemory=recordExposure(current,card.id,round.visit.id,card.id===lead,Date.now());
          saveJson(storage,EXPOSURE_KEY,exposureMemory);
        });
      },250);
    }
    function localStateSignature() {
      return JSON.stringify([normalizeState(state),state.feedback,state.favorites,state.reading]);
    }
    function refreshLocal() {
      var latest=normalizeState(loadJson(storage,STORAGE_KEY,savedState));
      Object.assign(state,latest);savedState=normalizeState(latest);
      state.feedback=normalizeFeedbackStore(loadJson(storage,FEEDBACK_KEY,{}));
      state.favorites=win.DataHotFavorites?win.DataHotFavorites.readRecords(storage).map(function(r){return r.event_id;}):uniqueStrings(loadJson(storage,FAVORITES_KEY,[]),500);
      if(reading) {
        var previousReading=state.reading;state.reading=reading.load(storage);
        if(previousReading && (previousReading.enabled!==state.reading.enabled ||
          (Object.keys(previousReading.entries).length && !Object.keys(state.reading.entries).length))) round.groups=null;
      }
      if(ready && localStateSignature()!==localSignature) render();
    }
    function resume(preserve) {
      refreshLocal();
      if(!ready) return;
      var time=Date.now();
      if(!preserve && (round.visit.day!==localDay(time) || time-round.lastActive>=VISIT_GAP)) {
        startRound();
      } else touchRound();
    }
    function startRound() {
      if(fetching) return fetching;
      var proposed=visitState(loadJson(storage,VISIT_KEY,round.visit),Date.now(),false);
      return loadData(true).then(function() {
        baseline=state.lastVisit;setSession(SESSION_BASELINE_KEY,baseline||"first");
        state.lastVisit=new Date().toISOString();saveState();
        round=makeRound(proposed);exposureMemory=normalizeExposure(loadJson(storage,EXPOSURE_KEY,exposureMemory),Date.now());
        saveJson(storage,VISIT_KEY,proposed);render();touchRound();
      }).catch(function() { /* Keep the current readable snapshot on network failure. */ });
    }
    function loadData(revalidate) {
      if(fetching) return fetching;
      if(revalidate && Date.now()-lastFetch<REVALIDATE_GAP) return lastFetchFailed ? Promise.reject(new Error("Revalidation cooling down")) : Promise.resolve();
      var url=new URL(config.dataset.liteUrl||"data/latest-lite.json",win.location.href);
      if(url.origin!==win.location.origin) return Promise.reject(new Error("Expected same-origin catalog"));
      if(revalidate) url.searchParams.delete("v");
      var options={credentials:"same-origin"};
      if(revalidate) {options.cache="no-cache";if(etag) options.headers={"If-None-Match":etag};}
      lastFetch=Date.now();
      fetching=win.fetch(url.href,options).then(function(response) {
        if(response.status===304 && ready) {lastFetchFailed=false;return null;}
        if(!response.ok) throw new Error("HTTP "+response.status);
        etag=response.headers.get("ETag")||etag;
        return response.json();
      }).then(function(payload) {
        if(!payload) return;
        payload=decode(payload);
        var nextEvents=Array.isArray(payload.events)?payload.events:[];
        if(!nextEvents.length && events.length) throw new Error("Empty replacement catalog");
        events=nextEvents;lastFetchFailed=false;
        frontPage=(payload.home_event_ids || []).slice(0,5);
        products=(Array.isArray(payload.products)?payload.products:[]).filter(function(p){return p&&/^[a-z][a-z0-9-]{1,63}$/.test(p.id)&&typeof p.name==="string";});
        productNames={};products.forEach(function(p){productNames[p.id]=p.name;});
      }).catch(function(error){lastFetchFailed=true;throw error;}).finally(function(){fetching=null;});
      return fetching;
    }


    function kindLabel(kind) { return kind === "product" ? "产品" : (kind === "topic" ? "主题" : "厂商"); }
    function followLabel(follow) { if (follow.kind === "task") return TASKS.find(function(t) {return t.id === follow.value;}).label; return follow.kind === "product" ? (productNames[follow.value] || follow.value) : follow.value; }
    function followList(kind) { return kind === "product" ? state.products : (kind === "topic" ? state.topics : state.vendors); }

    function saveState() {
      var clean = mergeStateChange(savedState, state, loadJson(storage, STORAGE_KEY, savedState));
      Object.assign(state, clean);savedState=normalizeState(clean);
      saveJson(storage, STORAGE_KEY, clean);
    }
    function isFollowing(kind, value) {
      return followList(kind).indexOf(value) >= 0;
    }
    function addFollow(kind, value) {
      var list = followList(kind);
      if (list.indexOf(value) < 0) list.push(value);
      saveState();
    }
    function removeFollow(kind, value) {
      var list = followList(kind);
      var index = list.indexOf(value);
      if (index >= 0) list.splice(index, 1);
      saveState();
    }
    function element(tag, className, text) {
      var node = doc.createElement(tag);
      if (className) node.className = className;
      if (text !== undefined) node.textContent = text;
      return node;
    }
    function relativeVisit(value) {
      var time = Date.parse(value || "");
      if (!Number.isFinite(time)) return "首次为你整理 · 从近 7 天开始";
      var minutes = Math.max(1, Math.floor((Date.now() - time) / 60000));
      if (minutes < 60) return "距离上次访问约 " + minutes + " 分钟";
      var hours = Math.floor(minutes / 60);
      if (hours < 24) return "距离上次访问约 " + hours + " 小时";
      return "距离上次访问约 " + Math.floor(hours / 24) + " 天";
    }
    function card(event, priority) {
      var id = String(event.event_id || "");
      var article = element("article", "fm-signal" + (state.read[id] ? " is-read" : ""));
      article.dataset.eventId = id;
      article.dataset.category = String(event.category || "");
      article.dataset.source = primarySource(event);
      var top = element("div", "fm-signal-top");
      var focusLabel = event.focus && event.focus.id !== "other" ? event.focus.label : "";
      var badge = element("span", "fm-signal-badge", event.enrichment_status === "pending" ? "原文待处理" : event.talk_preview === true ? "会议预告" : event.body_gap ? "正文待核验" : (priority ? "优先推荐" : String(focusLabel || event.category_label || "动态")));
      if (event.untranslated === true && event.enrichment_status !== "pending") top.appendChild(element("span", "fm-signal-badge", "未翻译"));
      top.appendChild(badge);
      var contextInfo = readerContext(event, baseline);
      if (contextInfo.badge) {
        var newBadge = element("span", "fm-new", contextInfo.badge);
        newBadge.title = "上次访问后收录";
        top.appendChild(newBadge);
      }
      var date = element(contextInfo.date ? "time" : "span", "fm-date", contextInfo.dateLabel);
      if (contextInfo.date) date.dateTime = contextInfo.date;
      top.insertBefore(date, top.firstChild);
      var sourceText = (event.items || []).length > 1 ? (event.items.length + " 个来源") : (primarySource(event) || "DataHot");
      var source = element("span", "fm-source", primarySource(event) || sourceText);
      top.insertBefore(source, top.firstChild);

      var title = String(event.zh_title || "未命名变化"), split = title.indexOf("：") + 1;
      var link = element("a", "fm-signal-title", title);
      if (split && split < title.length) {
        var heading = element("span");
        heading.appendChild(element("span", "fm-clause", title.slice(0, split)));
        heading.appendChild(element("span", "fm-clause", title.slice(split)));
        link.replaceChildren(heading);
      }
      link.href = "e/" + encodeURIComponent(id) + ".html";
      article.appendChild(link);
      var summary = String(event.zh_summary || "");
      if (event.enrichment_status !== "pending") summary = summary.replace(/^(.{22,}?[。！？][”’」』]?).*$/su, "$1");
      var description = summary ? element("p", "fm-signal-summary", summary) : null;
      if (description && (!event.reason || event.enrichment_status === "pending")) article.appendChild(description);

      var reasons = matchReasons(event, state), learned = inferred(event, state)[0];
      var why = learned
        ? "接着你" + (learned.reason === "阅读" ? "读过" : learned.reason === "收藏" ? "收藏" : "认为有用") + "的《" + String(learned.sourceTitle || "文章").slice(0,55) + "》 · 共同讨论：" + learned.value
        : reasons.length ? "与你选择的 " + reasons.map(followLabel).join("、") + " 相关"
        : contextInfo.reason;
      if (event.reason && event.enrichment_status !== "pending") {
        var disclosure = element("details", "fm-introduction");
        var short = element("summary", "fm-glance");
        var impact = element("span", "fm-impact");
        if (event.body_gap) impact.appendChild(element("b", "", "原收录理由（待核验）"));
        var text = Array.from(String(event.reason).replace(/^\s*推荐理由\s*[:：]\s*/, ""));
        var cut = event.reason_break || text.length;
        impact.appendChild(doc.createTextNode(text.slice(0,cut).join("")));
        if (cut < text.length) impact.appendChild(element("span", "reason-more", text.slice(cut).join("")));
        short.appendChild(impact);
        disclosure.appendChild(short);
        if (description) disclosure.appendChild(description);
        article.appendChild(disclosure);
      }
      article.appendChild(top);
      if (why) article.appendChild(element("div", "fm-why", why));

      var actions = element("div", "fm-actions");
      var read = element("button", "fm-action", isRead(event, state) ? "已读" : "标记已读");
      read.type = "button"; read.dataset.action = "read"; read.setAttribute("aria-pressed", isRead(event, state) ? "true" : "false");
      read.addEventListener("click", function () {
        if (isRead(event, state)) {
          delete state.read[id];
          if (reading) {var local = reading.load(storage);delete local.entries[id];reading.save(storage, local);}
        } else state.read[id] = new Date().toISOString();
        saveState(); render();
      });
      var favorite = state.favorites.indexOf(id) >= 0;
      var save = element("button", "fm-action", favorite ? "已收藏" : "收藏");
      save.type = "button"; save.dataset.action = "favorite"; save.setAttribute("aria-pressed", favorite ? "true" : "false");
      save.addEventListener("click", function () {
        var favorites = win.DataHotFavorites;
        if (favorites) {
          var result = favorites.toggleRecords(favorites.readRecords(storage), favorites.eventSnapshot(event), new Date());
          if (!favorites.writeRecords(storage, result.records)) {
            save.textContent = "保存失败，请重试";
            return;
          }
          state.favorites = result.records.map(function (record) { return record.event_id; });
          if (win.dhInitFav) win.dhInitFav();
          win.dispatchEvent(new win.CustomEvent("datahot:favorites-change", { detail:{action:result.action,record:result.record} }));
        } else {
          var index = state.favorites.indexOf(id);
          if (index >= 0) state.favorites.splice(index, 1); else state.favorites.push(id);
          saveJson(storage, FAVORITES_KEY, state.favorites);
        }
        render();
      });
      var dismiss = element("button", "fm-action fm-dismiss", "不感兴趣");
      dismiss.type = "button"; dismiss.dataset.action = "dismiss";
      dismiss.addEventListener("click", function () {
        state.dismissed.push(id); state.dismissed = uniqueStrings(state.dismissed, 200); saveState(); render();
        refs.notice.hidden = false; refs.notice.querySelector("button").hidden = false; refs.notice.querySelector("span").textContent = "已隐藏，并减少内容相近的推荐";
        refs.notice.querySelector("button").onclick = function () {state.dismissed = state.dismissed.filter(function(value) {return value !== id;}); saveState(); render(); refs.notice.hidden = true;};
      });
      actions.appendChild(read); actions.appendChild(save); actions.appendChild(dismiss);
      if (learned) {
        var less = element("button", "fm-action", "少推相似内容");
        less.type = "button";less.dataset.action = "reduce";
        less.onclick = function() {
          var local = reading.load(storage);local.muted.push(learned.key);
          if (!reading.save(storage, local)) {showNotice("浏览器未允许保存，设置没有改变。");return;}
          render();showNotice("已减少内容相近的推荐，其他方向不受影响", function(){var current=reading.load(storage);current.muted=current.muted.filter(function(key){return key!==learned.key;});reading.save(storage,current);render();});
        };
        actions.appendChild(less);
      }
      article.appendChild(actions);
      return article;
    }
    function renderCards(container, list, limit, priority) {
      container.replaceChildren();
      list.slice(0, limit).forEach(function (event) { container.appendChild(card(event, priority)); });
    }
    function renderSuggestions() {
      refs.suggestions.replaceChildren();
      buildSuggestions(events, products).forEach(function (suggestion) {
        var selected = isFollowing(suggestion.kind, suggestion.value);
        var button = element("button", "fm-follow-chip" + (selected ? " on" : ""));
        button.type = "button";
        button.dataset.kind = suggestion.kind;
        button.dataset.value = suggestion.value;
        button.setAttribute("aria-pressed", selected ? "true" : "false");
        button.appendChild(element("span", "fm-follow-kind", kindLabel(suggestion.kind)));
        button.appendChild(element("span", "", suggestion.label || suggestion.value));
        button.addEventListener("click", function () {
          if (isFollowing(suggestion.kind, suggestion.value)) removeFollow(suggestion.kind, suggestion.value);
          else addFollow(suggestion.kind, suggestion.value);
          render();
        });
        refs.suggestions.appendChild(button);
      });
    }
    function renderWatch(ranked) {
      refs.watch.replaceChildren();
      var updates = doc.getElementById("fmFollowingChanges");
      if (!updates) {
        updates = element("details", "fm-following-changes");
        updates.id = "fmFollowingChanges";
        refs.must.before(updates);
      }
      updates.replaceChildren();
      var lead = element("summary", "");
      updates.appendChild(lead);
      var changed = new Set();
      var after = Date.parse(baseline) || Date.now() - 7 * DAY;
      follows(state).forEach(function (follow) {
        var related = ranked.filter(function (event) {
          return matchReasons(event, { products: follow.kind === "product" ? [follow.value] : [], topics: follow.kind === "topic" ? [follow.value] : [], vendors: follow.kind === "vendor" ? [follow.value] : [] }).length;
        });
        related.sort(function (a, b) { return eventTime(b) - eventTime(a); });
        var added = related.filter(function (event) {
          return !isRead(event,state) && eventTime(event, "published") > after &&
            eventTime(event, "published") <= Date.now() && !event.talk_preview;
        });
        var list = element("section", "fm-change-list");
        var heading = element("h3","",followLabel(follow) + " · " + added.length);
        list.appendChild(heading);
        added.forEach(function (event) {
          var link = element("a","",String(event.zh_title));
          link.href = "e/" + encodeURIComponent(event.event_id) + ".html";
          if (event.reason) link.appendChild(element("span","",String(event.reason).split(/(?<=[。！？])/u)[0]));
          list.appendChild(link); changed.add(event.event_id);
        });
        if (added.length) updates.appendChild(list);
        var row = element("div", "fm-watch-row");
        var label = element("div", "fm-watch-label");
        label.appendChild(element("span", "fm-follow-kind", kindLabel(follow.kind)));
        var name = element(follow.kind === "product" ? "a" : "b", "", followLabel(follow));
        if (follow.kind === "product") name.href = "products/" + follow.value + ".html";
        label.appendChild(name);
        label.appendChild(element("span", "fm-watch-count", related.length + " 条相关变化" + (related[0] ? " · 最新：" + String(related[0].zh_title || "") : "")));
        var remove = element("button", "fm-watch-remove", "取消关注");
        remove.type = "button";
        remove.addEventListener("click", function () { removeFollow(follow.kind, follow.value); setupOpen = true; render(); });
        row.appendChild(label); row.appendChild(remove); refs.watch.appendChild(row);
      });
      updates.hidden = !changed.size;
      lead.textContent = (baseline ? "上次来过后" : "最近 7 天") + " · 关注的变化 " + changed.size;

    }
    function render() {
      if(!ready) return;
      var followed = follows(state);
      if (reading) {state.reading = reading.load(storage);state.affinity = affinity.profile(events, state, Date.now());}
      var now = Date.now();
      state.visit=round.visit;state.exposure=exposureMemory;state.frontPage=frontPage;
      if(round.preferences!==preferenceKey(state)) {round.groups=null;round.preferences=preferenceKey(state);}
      if(!round.groups) {
        round.personalized=personal(state);
        round.groups=snapshotGroups(sections(events,state,round.time,baseline));
      }
      var personalized=round.personalized;
      var grouped=restoreGroups(round.groups,events,state);
      saveRound();
      var ranked = grouped.ranked;
      var newCount = personalized ? ranked.filter(function (event) { return (baseline ? isNewSince(event, baseline) : eventTime(event, "first_seen") >= now - 7 * 86400000) && !isRead(event, state); }).length : 0;
      refs.visit.textContent = relativeVisit(baseline);
      refs.newCount.textContent = personalized ? String(newCount) : "—";
      refs.progress.textContent = personalized
        ? "已选 " + state.tasks.length + " 项工作 · 关注 " + followed.length + " 个对象"
        : "选择工作或关注对象，也可以跳过";
      refs.setup.hidden = !setupOpen;
      refs.customize.setAttribute("aria-expanded", setupOpen ? "true" : "false");
      refs.customize.textContent = "推荐设置";
      if (setupOpen && !settingsDialog.open) settingsDialog.showModal();
      if (!setupOpen && settingsDialog.open) settingsDialog.close();
      if (reading) {
        doc.getElementById("fmBehaviorEnabled").checked = state.reading.enabled;
        var count = Object.keys(state.reading.entries).length;
        doc.getElementById("fmBehaviorStatus").textContent = !state.reading.enabled
          ? "已暂停阅读、曝光记录与行为推荐；主动关注仍有效。"
          : (count ? "已记录 " + count + " 篇有效阅读，按文章的具体问题匹配。" : "认真阅读后按内容学习，短点不算已读。") +
            "多次看见同一首篇后，有质量相近且相关的内容时会适度轮换；仅保存在此浏览器。";
      }
      renderSuggestions();

      var must = grouped.must;
      var feed = grouped.feed;
      refs.must.querySelector("h2").textContent = personalized ? "为你挑选" : "近期精选";
      refs.must.querySelector("p").hidden = !personalized;
      refs.must.querySelector("p").textContent = personalized ? "相关内容优先" : "";
      renderCards(refs.mustList, must, 3, personalized);
      refs.feed.hidden = !feed.length;
      doc.getElementById("fmFeedTitle").textContent = personalized ? "你关注的新收录" : "继续发现";
      refs.feed.querySelector(".fm-section-head p").hidden = !personalized;
      renderCards(refs.feedList, feed, 12, false);
      refs.must.hidden = !must.length;
      refs.empty.hidden = Boolean(must.length || feed.length || (personalized && grouped.work.length) || grouped.discovery.length);

      var discovery = grouped.discovery;
      refs.work.hidden = !personalized || !grouped.work.length;
      renderCards(refs.workList, grouped.work, 6, false);
      if (!grouped.work.length) refs.workList.textContent = "暂时没有更多匹配的工作参考，可调整兴趣或浏览案例库。";
      if (!feed.length) refs.feedList.textContent = "暂时没有更多未读的新变化。";
      var readEvents=ranked.filter(function(e) {return isRead(e, state);});
      renderCards(refs.readList, readEvents, 12, false);
      refs.readList.closest("details").hidden=!readEvents.length;
      renderSetup();
      // Keep reading content ahead of preference management, including after all matches are read.
      refs.work.after(refs.discovery);
      var continuing = personalized && !must.length && !feed.length && !grouped.work.length;
      refs.discovery.querySelector("h2").textContent = continuing ? "继续发现" : "顺便看看";
      refs.discovery.querySelector(".fm-section-head p").textContent = continuing
        ? "暂时没有更多匹配的未读内容 · 看看关注范围外的新变化"
        : "关注范围之外的近期内容，最多 2 条";
      refs.discovery.hidden = !discovery.length;
      renderCards(refs.discoveryList, discovery, 2, false);
      refs.watch.closest("section").hidden = !followed.length;
      renderWatch(ranked);
      localSignature=localStateSignature();
      observeExposure();
    }

    function showNotice(message, undo) {
      refs.notice.hidden=false;refs.notice.querySelector("span").textContent=message;
      var button=refs.notice.querySelector("button");button.hidden=!undo;
      button.onclick=function(){if(undo) undo();refs.notice.hidden=true;};
    }
    if (reading) {
      doc.getElementById("fmBehaviorEnabled").onchange=function(){
        var local=reading.load(storage);local.enabled=this.checked;
        if (!reading.save(storage,local)) showNotice("浏览器未允许保存，设置没有改变。");
        else round.groups=null;
        render();
      };
      doc.getElementById("fmClearReading").onclick=function(){
        var local=reading.load(storage);local.entries={};local.muted=[];
        if (reading.save(storage,local)) {
          exposureMemory=normalizeExposure({},Date.now());
          var exposureCleared=saveJson(storage,EXPOSURE_KEY,exposureMemory);round.groups=null;
          render();showNotice(exposureCleared
            ? "已清除阅读与曝光记录；收藏、反馈和主动关注仍保留。"
            : "阅读记录已清除，但浏览器未允许清除曝光记录。请重试。");
        }
        else showNotice("浏览器未允许清除，记录没有改变。");
      };
    }
    win.addEventListener("storage",function(event) {
      if(event.key===null || [STORAGE_KEY,FAVORITES_KEY,FEEDBACK_KEY,"dh_reading_v1"].indexOf(event.key)>=0) refreshLocal();
      if(event.key===EXPOSURE_KEY) exposureMemory=normalizeExposure(loadJson(storage,EXPOSURE_KEY,{}),Date.now());
    });
    // A restored BFCache document can receive focus/visibility before pageshow.
    // Let pageshow preserve its reading round before ordinary focus may refresh it.
    win.addEventListener("pageshow",function(event){departed=false;resume(Boolean(event.persisted)||historyReturn);if(ready) observeExposure();});
    win.addEventListener("focus",function(){if(!departed) resume(false);});
    win.addEventListener("pagehide",function(){departed=true;touchRound();stopExposure();});
    win.addEventListener("blur",function(){touchRound();exposureCards.forEach(function(card){card.seconds=0;});});
    doc.addEventListener("visibilitychange",function(){
      if(doc.visibilityState==="hidden") {touchRound();exposureCards.forEach(function(card){card.seconds=0;});}
      else if(!departed) resume(false);
    });
    ["pointerdown","keydown","scroll"].forEach(function(name){doc.addEventListener(name,function(){if(Date.now()-lastTouch>10000) touchRound();},{passive:true});});

    function renderSetup() {
      doc.getElementById("fmTaskStep").hidden = setupStep !== 1;
      doc.getElementById("fmFollowStep").hidden = setupStep !== 2;
      var tasks = doc.getElementById("fmTasks"); tasks.replaceChildren();
      TASKS.forEach(function(task) {
        var selected = state.tasks.indexOf(task.id) >= 0;
        var button = element("button", "fm-follow-chip" + (selected ? " on" : ""), task.label);
        button.type = "button"; button.dataset.task = task.id; button.setAttribute("aria-pressed", String(selected));
        button.onclick = function() {state.tasks = selected ? state.tasks.filter(function(id) {return id !== task.id;}) : state.tasks.concat(task.id);saveState();render();doc.querySelector('[data-task="' + task.id + '"]').focus();};
        tasks.appendChild(button);
      });
    }
    function clearSettingsHash() {if(win.location.hash==="#reading-settings") win.history.replaceState(null,"",win.location.pathname+win.location.search);}
    function finishSetup() {clearSettingsHash();setupOpen = false;state.setupDone = true;saveState();render();refs.customize.focus();}
    doc.getElementById("fmNext").onclick = function() {setupStep = 2;renderSetup();doc.getElementById("fmBack").focus();};
    doc.getElementById("fmBack").onclick = function() {setupStep = 1;renderSetup();doc.getElementById("fmNext").focus();};
    doc.getElementById("fmDone").onclick = finishSetup;
    doc.getElementById("fmSkip").onclick = finishSetup;
    doc.getElementById("fmReset").onclick = function() {state.tasks=[];state.topics=[];state.vendors=[];state.products=[];state.setupDone=false;setupOpen=true;setupStep=1;saveState();render();};

    refs.customize.addEventListener("click", function () { setupOpen = true; render(); settingsDialog.scrollTop=0; });
    doc.getElementById("fmCloseSettings").onclick = finishSetup;
    settingsDialog.addEventListener("cancel", function () {clearSettingsHash();setupOpen=false;});
    settingsDialog.addEventListener("close", function () {if(settingsDialog.open) return;setupOpen=false;refs.setup.hidden=true;refs.customize.setAttribute("aria-expanded","false");refs.customize.focus();});
    settingsDialog.addEventListener("click", function(event) {
      var rect=settingsDialog.getBoundingClientRect();
      if(event.target===settingsDialog && (event.clientX<rect.left || event.clientX>rect.right || event.clientY<rect.top || event.clientY>rect.bottom)) finishSetup();
    });
    function openReadingSettings() {
      if(win.location.hash!=="#reading-settings") return;
      setupOpen=true;render();
      var settings=doc.getElementById("reading-settings");settings.open=true;
      settings.scrollIntoView({block:"start"});doc.getElementById("fmBehaviorEnabled").focus({preventScroll:true});
    }
    win.addEventListener("hashchange",openReadingSettings);
    refs.error.querySelector("button").addEventListener("click", function () { win.location.reload(); });
    win.addEventListener("datahot:feedback", function () {
      state.feedback = normalizeFeedbackStore(loadJson(storage, FEEDBACK_KEY, {}));
      render();
    });
    win.addEventListener("datahot:favorites-change", function () {
      state.favorites = win.DataHotFavorites ? win.DataHotFavorites.readRecords(storage).map(function (r) { return r.event_id; }) : uniqueStrings(loadJson(storage, FAVORITES_KEY, []), 500);
      render();
    });
    loadData(false).then(function() {
      ready=true;refs.loading.hidden=true;refs.content.hidden=false;render();
      openReadingSettings();
    }).catch(function() {refs.loading.hidden=true;refs.error.hidden=false;});
  }

  return {
    decodePayload: decode, readingOrder: readingOrder,
    STORAGE_KEY: STORAGE_KEY, EXPOSURE_KEY: EXPOSURE_KEY, VISIT_KEY: VISIT_KEY, ROUND_KEY: ROUND_KEY,
    mergeStateChange:mergeStateChange, visitState:visitState, normalizeExposure:normalizeExposure,
    recordExposure:recordExposure, exposureSeconds:exposureSeconds, rotateLead:rotateLead,
    snapshotGroups:snapshotGroups, restoreGroups:restoreGroups,
    TASKS: TASKS, sections: sections, taskReasons: taskReasons, isRead: isRead,
    normalizeState: normalizeState,
    matchReasons: matchReasons,
    normalizeFeedbackStore: normalizeFeedbackStore,
    feedbackSignal: feedbackSignal,
    fitScore: fitScore,
    scoreEvent: scoreEvent,
    rankEvents: rankEvents,
    isNewSince: isNewSince,
    readerContext: readerContext,
    buildSuggestions: buildSuggestions,
    boot: boot
  };
});
