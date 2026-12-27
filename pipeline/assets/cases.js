(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.DataHotCases = api;
  if (root && root.document) api.boot(root);
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  function normalized(value) {
    return String(value == null ? "" : value).trim().toLocaleLowerCase();
  }

  function questionsFor(record) {
    var value = record && record.designQuestions;
    if (Array.isArray(value)) return value.map(String).filter(Boolean);
    return String(value || "").split("|").filter(Boolean);
  }

  function matchesCase(record, state) {
    record = record || {};
    state = state || {};
    var query = normalized(state.query);
    if (state.category && state.category !== "all" && record.category !== state.category) return false;
    if (state.tag && record.tag !== state.tag) return false;
    var product = String(state.product || "");
    var task = String(state.task || "");
    var question = String(state.question || "");
    if (product && String(record.productType || "") !== product) return false;
    if (task && String(record.taskType || "") !== task) return false;
    if (question && questionsFor(record).indexOf(question) === -1) return false;
    if (!query) return true;
    var text = normalized(record.searchText);
    return text.replace(/\s+/g, "").includes(query.replace(/\s+/g, "")) ||
      query.split(/\s+/).every(function (term) { return text.includes(term); });
  }

  function filterCases(records, state) {
    return (records || []).filter(function (record) { return matchesCase(record, state); });
  }

  function emptyState(category) {
    return { category: category || "", query: "", tag: "", question: "", product: "", task: "" };
  }

  function stateFromUrl(href, records) {
    var params = new URL(href, "https://datahot.xiahongbin.com/").searchParams;
    var state = emptyState();
    var category = params.get("category");
    state.query = (params.get("q") || "").trim();
    if (category && records.some(function (record) { return record.category === category; })) {
      state.category = category;
      var tag = params.get("tag");
      if (tag && records.some(function (record) { return record.category === category && record.tag === tag; })) state.tag = tag;
      return state;
    }
    if (category === "all") state.category = "all";
    // Older study and reading pages link here using just ?question=...
    ["question", "product", "task"].forEach(function (key) {
      var value = params.get(key);
      if (value && records.some(function (record) {
        return key === "question" ? questionsFor(record).includes(value) : record[key + "Type"] === value;
      })) {
        state[key] = value;
        state.category = "all";
      }
    });
    return state;
  }

  function pathForState(href, state) {
    var url = new URL(href, "https://datahot.xiahongbin.com/");
    ["category", "tag", "question", "product", "task", "q"].forEach(function (key) {
      var value = key === "q" ? state.query : state[key];
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    });
    return url.pathname + url.search + url.hash;
  }

  function selectedAfterToggle(current, id, maximum) {
    var values = (current || []).slice();
    var index = values.indexOf(id);
    if (index !== -1) {
      values.splice(index, 1);
      return values;
    }
    if (values.length >= (maximum || 3)) return values;
    values.push(id);
    return values;
  }

  function clearNode(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  function boot(win) {
    var doc = win && win.document;
    if (!doc || typeof doc.querySelector !== "function") return;
    var page = doc.querySelector("[data-cases-page]");
    if (!page) return;
    var cards = Array.from(page.querySelectorAll("[data-case-card]"));
    var search = page.querySelector("[data-case-search]");
    var counts = Array.from(page.querySelectorAll("[data-case-count]"));
    var empty = page.querySelector("[data-case-empty]");
    var reset = page.querySelector("[data-case-reset]");
    var buttons = Array.from(page.querySelectorAll("[data-case-filter-kind]"));
    var moreFilters = page.querySelector("[data-case-more-filters]");
    var moreSummary = moreFilters && moreFilters.querySelector("summary");
    var compareBar = doc.querySelector("[data-case-compare-bar]");
    var compareStatus = doc.querySelector("[data-case-compare-status]");
    var compareClear = doc.querySelector("[data-case-compare-clear]");
    var compareOpen = doc.querySelector("[data-case-compare-open]");
    var compareDialog = doc.querySelector("[data-case-compare-dialog]");
    var compareClose = doc.querySelector("[data-case-compare-close]");
    var compareContent = doc.querySelector("[data-case-compare-content]");
    var grid = page.querySelector("[data-case-grid]");
    var heading = page.querySelector("[data-case-heading]");
    var head = page.querySelector(".head");
    var searchButton = head.querySelector(".icon-search");
    var chooser = page.querySelector(".chooser");
    var toolbar = page.querySelector("[data-case-toolbar]");
    var names = Object.create(null);
    page.querySelectorAll("[data-category-link]").forEach(function (link) {
      names[link.getAttribute("data-category-link")] = link.querySelector("strong").textContent;
    });
    var records = cards.map(recordFor);
    var state = stateFromUrl(win.location.href, records);
    var previous = win.history.state || {};
    var selectedIds = Array.isArray(previous.caseComparison) ? previous.caseComparison.filter(function (id) {
      return records.some(function (record) { return id === record.id; });
    }).slice(0, 3) : [];
    var limitMessage = "";

    function recordFor(card) {
      return {
        element: card,
        id: card.getAttribute("data-case-id") || "",
        category: card.getAttribute("data-case-category") || "",
        tag: card.getAttribute("data-case-tag") || "",
        productType: card.getAttribute("data-product-type") || "",
        taskType: card.getAttribute("data-task-type") || "",
        designQuestions: card.getAttribute("data-design-questions") || "",
        searchText: card.getAttribute("data-search") || "",
        product: card.getAttribute("data-compare-product") || "",
        problem: card.getAttribute("data-compare-problem") || "",
        pattern: card.getAttribute("data-compare-pattern") || "",
        modules: card.getAttribute("data-compare-modules") || "",
        takeaway: card.getAttribute("data-compare-takeaway") || "",
        tradeoff: card.getAttribute("data-compare-tradeoff") || "",
        url: card.getAttribute("data-compare-url") || ""
      };
    }

    function syncFilters() {
      buttons.forEach(function (button) {
        var kind = button.getAttribute("data-case-filter-kind");
        var value = button.getAttribute("data-case-filter-value") || "";
        var on = value === state[kind];
        if (kind === "tag") {
          button.hidden = !!value && !records.some(function (record) {
            return record.category === state.category && record.tag === value;
          });
        }
        button.classList.toggle("active", on);
        button.setAttribute("aria-pressed", String(on));
      });
      var filters = [state.question, state.product, state.task].filter(Boolean);
      moreSummary.textContent = filters.length ? filters.join(" · ") : "更多筛选";
      reset.hidden = !(filters.length || state.query || state.tag);
    }

    function updateUrl() {
      try {
        win.history.replaceState(win.history.state, "", pathForState(win.location.href, state));
      } catch (_) {
        // A local-file preview can still filter without access to history.
      }
    }

    function showSearch(open) {
      head.classList.toggle("is-searching", open);
      searchButton.setAttribute("aria-expanded", String(open));
      searchButton.setAttribute("aria-label", open ? "关闭搜索" : "搜索");
      searchButton.querySelector(".search-open").hidden = open;
      searchButton.querySelector(".search-close").hidden = !open;
    }

    function render() {
      var home = !state.category && !state.query;
      var all = !home && (!state.category || state.category === "all");
      var title = home ? "案例" : all ? "全部案例" : names[state.category];
      page.classList.toggle("is-home", home);
      page.classList.toggle("is-list", !home);
      page.classList.toggle("is-all", all);
      head.classList.toggle("home-head", home);
      head.classList.toggle("stack", !home);
      heading.classList.toggle("headmark", home);
      heading.classList.toggle("bread", !home);
      heading.querySelector("h1").textContent = title;
      doc.title = title + " · DataHot";
      page.querySelectorAll("[data-home-only]").forEach(function (node) { node.hidden = !home; });
      page.querySelectorAll("[data-list-only]").forEach(function (node) { node.hidden = home; });
      page.querySelectorAll("[data-all-only]").forEach(function (node) { node.hidden = !all; });
      if (!all) moreFilters.open = false;
      chooser.hidden = home || all;
      toolbar.hidden = !all && !state.query;
      grid.classList.toggle("front", home);
      grid.classList.toggle("shelf", !home);
      grid.setAttribute("aria-label", home ? "精选案例" : title);

      var visible = records.filter(function (record) {
        return home ? record.element.hasAttribute("data-front") : matchesCase(record, state);
      });
      records.forEach(function (record) {
        var card = record.element;
        card.hidden = !visible.includes(record);
        card.classList.toggle("featured", record === visible[0]);
        card.classList.toggle("last", record === visible[visible.length - 1]);
        var media = card.querySelector(".photobox");
        media.classList.toggle("home", home);
        media.classList.toggle("list", !home);
        card.querySelector("[data-card-classification]").textContent = home ? names[record.category] : record.tag;
        card.querySelector("[data-case-image]").setAttribute("data-image-group", card.hidden ? "filtered" : "library");
      });
      counts.forEach(function (count) { count.textContent = String(visible.length); });
      empty.hidden = home || visible.length > 0;
      syncFilters();
      updateCompareBar();
    }

    function updateCompareBar() {
      cards.forEach(function (card) {
        var record = recordFor(card);
        var selected = selectedIds.indexOf(record.id) !== -1;
        var toggle = card.querySelector("[data-case-compare-toggle]");
        if (!toggle) return;
        toggle.setAttribute("aria-pressed", selected ? "true" : "false");
        toggle.textContent = selected ? "已加入" : "加入对比";
      });
      if (compareBar) compareBar.hidden = !page.classList.contains("is-all") || selectedIds.length === 0;
      if (compareOpen) compareOpen.disabled = selectedIds.length < 2;
      if (compareStatus) {
        clearNode(compareStatus);
        var bold = doc.createElement("b");
        bold.textContent = "已选 " + selectedIds.length + " / 3";
        compareStatus.appendChild(bold);
        compareStatus.appendChild(doc.createTextNode(
          limitMessage || (selectedIds.length < 2 ? "至少选择 2 个案例" : "可以开始比较")
        ));
      }
    }

    function selectedRecords() {
      return selectedIds.map(function (id) {
        var card = cards.find(function (candidate) {
          return (candidate.getAttribute("data-case-id") || "") === id;
        });
        return card ? recordFor(card) : null;
      }).filter(Boolean);
    }

    function appendCell(row, tagName, value) {
      var cell = doc.createElement(tagName);
      cell.textContent = value || "—";
      row.appendChild(cell);
      return cell;
    }

    function renderComparison() {
      if (!compareContent) return;
      clearNode(compareContent);
      var records = selectedRecords();
      var table = doc.createElement("table");
      table.className = "case-compare-table";
      var head = doc.createElement("thead");
      var headRow = doc.createElement("tr");
      appendCell(headRow, "th", "比较维度");
      records.forEach(function (record) {
        var cell = appendCell(headRow, "th", "");
        clearNode(cell);
        var link = doc.createElement("a");
        link.href = record.url;
        link.textContent = record.product;
        cell.appendChild(link);
      });
      head.appendChild(headRow);
      table.appendChild(head);
      var body = doc.createElement("tbody");
      [
        ["要解决的问题", "problem"],
        ["核心设计模式", "pattern"],
        ["关键模块", "modules"],
        ["可以借鉴", "takeaway"],
        ["代价与边界", "tradeoff"]
      ].forEach(function (definition) {
        var row = doc.createElement("tr");
        appendCell(row, "th", definition[0]);
        records.forEach(function (record) {
          var cell = appendCell(row, "td", "");
          clearNode(cell);
          var productLink = doc.createElement("a");
          productLink.className = "case-compare-product";
          productLink.href = record.url;
          productLink.textContent = record.product;
          cell.appendChild(productLink);
          var content = doc.createElement("p");
          content.textContent = record[definition[1]] || "—";
          cell.appendChild(content);
        });
        body.appendChild(row);
      });
      table.appendChild(body);
      compareContent.appendChild(table);
    }

    function closeComparison() {
      if (!compareDialog) return;
      if (typeof compareDialog.close === "function") compareDialog.close();
      else compareDialog.removeAttribute("open");
    }

    function applyFilters() {
      updateUrl();
      render();
    }

    function closeSearch() {
      search.value = state.query = "";
      showSearch(false);
      applyFilters();
      searchButton.focus();
    }

    searchButton.addEventListener("click", function () {
      if (head.classList.contains("is-searching")) return closeSearch();
      showSearch(true);
      search.focus();
    });
    search.addEventListener("input", function () {
      state.query = search.value.trim();
      if (state.query) showSearch(true);
      applyFilters();
    });
    search.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && head.classList.contains("is-searching")) {
        event.preventDefault();
        closeSearch();
      }
    });
    buttons.forEach(function (button) {
      button.addEventListener("click", function () {
        var kind = button.getAttribute("data-case-filter-kind");
        if (!["product", "task", "question", "tag"].includes(kind)) return;
        state[kind] = button.getAttribute("data-case-filter-value") || "";
        if (kind !== "tag") {
          state.category = "all";
          moreFilters.open = false;
          moreSummary.focus();
        }
        applyFilters();
      });
    });
    doc.addEventListener("click", function (event) {
      if (!moreFilters.contains(event.target)) moreFilters.open = false;
    });
    moreFilters.addEventListener("keydown", function (event) {
      if (event.key === "Escape") {
        moreFilters.open = false;
        moreSummary.focus();
      }
    });
    reset.addEventListener("click", function () {
      state = emptyState(state.category);
      search.value = "";
      moreFilters.open = false;
      showSearch(false);
      applyFilters();
    });
    // Navigation uses ordinary links. Preserve the viewport even when a browser
    // rebuilds this document instead of restoring it from its back/forward cache.
    win.addEventListener("pagehide", function () {
      try {
        var saved = Object.assign({}, win.history.state, { caseScroll: win.scrollY, caseComparison: selectedIds });
        win.history.replaceState(saved, "");
      } catch (_) {}
    });
    win.addEventListener("pageshow", function (event) {
      if (typeof win.dhInitFav === "function") win.dhInitFav();
      if (!event.persisted && previous.caseScroll > 0) {
        win.requestAnimationFrame(function () { win.scrollTo(0, previous.caseScroll); });
      }
    });
    cards.forEach(function (card) {
      var toggle = card.querySelector("[data-case-compare-toggle]");
      if (!toggle) return;
      toggle.addEventListener("click", function () {
        var id = card.getAttribute("data-case-id") || "";
        var wasSelected = selectedIds.indexOf(id) !== -1;
        var next = selectedAfterToggle(selectedIds, id, 3);
        limitMessage = !wasSelected && next.length === selectedIds.length
          ? "最多选择 3 个案例，请先移除一个"
          : "";
        selectedIds = next;
        updateCompareBar();
      });
    });
    if (compareClear) {
      compareClear.addEventListener("click", function () {
        selectedIds = [];
        limitMessage = "";
        updateCompareBar();
      });
    }
    if (compareOpen) {
      compareOpen.addEventListener("click", function () {
        if (selectedIds.length < 2 || !compareDialog) return;
        renderComparison();
        if (typeof compareDialog.showModal === "function") compareDialog.showModal();
        else compareDialog.setAttribute("open", "");
      });
    }
    if (compareClose) compareClose.addEventListener("click", closeComparison);
    if (compareDialog) {
      compareDialog.addEventListener("click", function (event) {
        if (event.target === compareDialog) closeComparison();
      });
    }

    search.value = state.query;
    showSearch(Boolean(state.query));
    render();
  }

  return {
    normalized: normalized,
    questionsFor: questionsFor,
    matchesCase: matchesCase,
    filterCases: filterCases,
    stateFromUrl: stateFromUrl,
    pathForState: pathForState,
    selectedAfterToggle: selectedAfterToggle,
    boot: boot
  };
});
