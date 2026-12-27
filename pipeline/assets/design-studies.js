(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root && root.document) api.boot(root);
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";
  function stepFromHash(hash, count) {
    var match = /^#step-([1-9][0-9]*)$/.exec(String(hash || ""));
    var step = match ? Number(match[1]) : 1;
    return step <= count ? step : 1;
  }
  function safeImage(url, base) {
    try {
      var resolved = new URL(url, base);
      var origin = new URL(base).origin;
      return resolved.origin === origin && /^\/(?:case-media|media)\/[a-zA-Z0-9_-]+\/[a-zA-Z0-9_-]+\.(png|jpe?g|webp|svg)$/.test(resolved.pathname) ? resolved.href : "";
    } catch (_) { return ""; }
  }
  function boot(win) {
    var doc = win.document;
    var study = doc.querySelector("[data-study-page]");
    if (study && study.querySelector("[data-study-step]")) {
      var panels = Array.from(study.querySelectorAll("[data-study-step]"));
      var selectors = Array.from(study.querySelectorAll("[data-step-select]"));
      var nav = study.querySelector("[data-step-nav]");
      var originals = study.querySelector("[data-originals]");
      var status = study.querySelector("[data-step-status]");
      var stepLabel = study.getAttribute("data-step-label") || "操作";
      function selectStep(number, updateUrl, reveal) {
        // Gallery order may differ from the article. Deep links use the original number.
        var active = study.querySelector('[data-study-step="' + number + '"]');
        var selected = study.querySelector('[data-step-select="' + number + '"]');
        if (!active || !selected) return;
        panels.forEach(function (panel) { panel.hidden = panel !== active; });
        selectors.forEach(function (button) {
          button.setAttribute("aria-pressed", String(button === selected));
        });
        if (originals && originals.contains(selected)) originals.open = true;
        status.textContent = stepLabel + " · " + active.querySelector("h3").textContent;
        if (nav.contains(selected)) {
          var edge = selected.getBoundingClientRect();
          var viewport = nav.getBoundingClientRect();
          if (edge.left < viewport.left) nav.scrollLeft -= viewport.left - edge.left + 6;
          if (edge.right > viewport.right) nav.scrollLeft += edge.right - viewport.right + 6;
        }
        if (updateUrl) {
          win.history.replaceState(win.history.state, "", win.location.pathname + win.location.search + "#step-" + number);
        }
        if (reveal) active.querySelector("figure").scrollIntoView({ block: "start" });
      }
      selectors.forEach(function (button) {
        button.addEventListener("click", function () {
          selectStep(Number(button.getAttribute("data-step-select")), true, !nav.contains(button));
        });
      });
      function followAnchor() {
        selectStep(stepFromHash(win.location.hash, panels.length), false, /^#step-/.test(win.location.hash));
      }
      win.addEventListener("hashchange", followAnchor);
      study.classList.add("interactive");
      nav.hidden = selectors.length === 1;
      if (originals) originals.hidden = false;
      followAnchor();

      // Preserve filters and list scroll when a case was reached from this tab.
      var back = study.querySelector("[data-case-back]");
      var list = new URL("../cases.html", win.location.href);
      var source = doc.referrer ? new URL(doc.referrer) : null;
      if (back && source && source.origin === list.origin && source.pathname === list.pathname) {
        if (source.searchParams.get("category") !== new URL(back.href).searchParams.get("category")) {
          back.lastChild.textContent = source.searchParams.get("category") === "all" ? "全部案例" : "案例";
        }
        back.href = source.href;
        back.addEventListener("click", function (event) {
          if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || win.history.length < 2) return;
          event.preventDefault();
          win.history.back();
        });
      }
      var share = study.querySelector("[data-case-share]");
      var feedback = study.querySelector("[data-share-status]");
      var hideFeedback;
      function copyLink(url) {
        if (!win.navigator.clipboard || !win.navigator.clipboard.writeText) {
          win.prompt("复制案例链接", url);
          return;
        }
        win.navigator.clipboard.writeText(url).then(function () {
          feedback.textContent = "链接已复制";
          win.clearTimeout(hideFeedback);
          hideFeedback = win.setTimeout(function () { feedback.textContent = ""; }, 2000);
        }).catch(function () { win.prompt("复制案例链接", url); });
      }
      if (share) {
        share.hidden = false;
        share.addEventListener("click", function () {
          var url = win.location.href;
          if (!win.navigator.share) return copyLink(url);
          win.navigator.share({ title: study.querySelector("h1").textContent, url: url }).catch(function (error) {
            if (error.name !== "AbortError") copyLink(url);
          });
        });
      }
    }

    var dialog = doc.querySelector("[data-image-dialog]");
    if (!dialog || typeof dialog.showModal !== "function") return;
    var links = Array.from(doc.querySelectorAll("[data-case-image]"));
    var selected = [], index = 0, opener = null, scrollOverflow = "";
    var full;
    var canvas = dialog.querySelector("[data-image-canvas]");
    var zoom = dialog.querySelector("[data-image-zoom]");
    function renderImage() {
      if (!full) {
        full = doc.createElement("img");
        full.setAttribute("data-image-full", "");
        canvas.appendChild(full);
      }
      var link = selected[index];
      var image = link.querySelector("img");
      full.src = safeImage(link.href, win.location.href);
      full.alt = image ? image.alt : "产品界面";
      dialog.querySelector("[data-image-title]").textContent = link.getAttribute("data-image-caption") || full.alt;
      dialog.querySelector("[data-image-count]").textContent = (index + 1) + " / " + selected.length;
      dialog.querySelector("[data-image-prev]").disabled = index === 0;
      dialog.querySelector("[data-image-next]").disabled = index === selected.length - 1;
      canvas.classList.remove("is-zoomed");
      canvas.scrollTop = canvas.scrollLeft = 0;
      zoom.setAttribute("aria-pressed", "false");
      zoom.textContent = "原尺寸";
      var caseLink = dialog.querySelector("[data-image-case]");
      var target = link.getAttribute("data-case-target") || "";
      caseLink.hidden = !/^(?:cases\/[a-z0-9-]+|e\/[a-f0-9]{12})\.html$/.test(target);
      if (!caseLink.hidden) caseLink.href = target;
    }
    function move(delta) {
      index = Math.max(0, Math.min(selected.length - 1, index + delta));
      renderImage();
    }
    links.forEach(function (link) {
      link.addEventListener("click", function (event) {
        if (event.defaultPrevented || event.button > 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || !safeImage(link.href, win.location.href)) return;
        event.preventDefault();
        opener = link;
        selected = links.filter(function (candidate) { return candidate.getAttribute("data-image-group") === link.getAttribute("data-image-group"); });
        index = selected.indexOf(link);
        renderImage();
        scrollOverflow = doc.body.style.overflow;
        doc.body.style.overflow = "hidden";
        dialog.showModal();
      });
    });
    dialog.querySelector("[data-image-close]").addEventListener("click", function () { dialog.close(); });
    dialog.querySelector("[data-image-prev]").addEventListener("click", function () { move(-1); });
    dialog.querySelector("[data-image-next]").addEventListener("click", function () { move(1); });
    zoom.addEventListener("click", function () {
      var on = !canvas.classList.contains("is-zoomed");
      canvas.classList.toggle("is-zoomed", on);
      zoom.setAttribute("aria-pressed", String(on));
      zoom.textContent = on ? "适应屏幕" : "原尺寸";
    });
    dialog.addEventListener("keydown", function (event) {
      if (canvas.classList.contains("is-zoomed")) return;
      if (event.key === "ArrowLeft" || event.key === "ArrowRight") { event.preventDefault(); move(event.key === "ArrowLeft" ? -1 : 1); }
    });
    dialog.addEventListener("close", function () {
      doc.body.style.overflow = scrollOverflow;
      if (opener) opener.focus({ preventScroll: true });
    });
  }
  return { stepFromHash: stepFromHash, safeImage: safeImage, boot: boot };
});
