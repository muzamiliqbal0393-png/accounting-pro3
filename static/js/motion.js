/* ==========================================================================
   ACCOUNTING PRO — motion engine (IntersectionObserver, no dependencies)
   --------------------------------------------------------------------------
   * auto-tags the page (headings, cards, grids, tables, images, sections)
   * reveals them once, the first time they enter the viewport
   * cascades siblings (stagger) 60-70ms apart
   * drifts [data-parallax] elements inside a single rAF loop
   * honours prefers-reduced-motion, never blocks the first paint, and can
     never make the document wider than the screen (only translate3d on Y
     for the auto-tagged elements; sideways travel is used deliberately and
     clipped by motion.css).
   ========================================================================== */
(function () {
  "use strict";

  var reduceQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
  var reduce = reduceQuery.matches;
  var root = document.documentElement;

  /* ------------------------------ helpers -------------------------------- */
  function each(list, fn) { Array.prototype.forEach.call(list, fn); }
  function all(sel, scope) {
    try { return (scope || document).querySelectorAll(sel); } catch (e) { return []; }
  }
  function addClass(el, cls) {
    (cls || "").split(/\s+/).forEach(function (c) { if (c) el.classList.add(c); });
  }
  function hasAncestor(el, sel) {
    var node = el.parentElement;
    while (node && node !== document.body) {
      if (node.matches && node.matches(sel)) return true;
      node = node.parentElement;
    }
    return false;
  }

  /* ------------------------- what gets animated --------------------------
     Deliberate, ordered rules. First match wins, so a card inside a section
     is handled once, not twice. Elements the page already opted out of
     (.rv is the home page's own system, .no-mo is an explicit opt-out, and
     anything inside the fixed shell) are skipped.                            */
  var SKIP = ".no-mo, .rv, .sidebar, .sidebar-scroll, .sidebar-footer, .topbar, " +
             ".pb-root, .pb-panel, .pb-launcher, .h3-float, .h3-fcard, .adm-top, " +
             ".adm-nav, canvas, script, style, .modal, .dropdown-menu, .nav, .nav-link";

  var RULES = [
    /* hero / banner blocks glide in from the sides */
    [".h3-hero-copy", "mo mo-left"],
    [".h3-hero-art, .hero-art, .hp-hero-art", "mo mo-right"],
    [".dx-banner", "mo mo-up mo-hero"],

    /* page headings */
    [".content-inner > h1, .content-inner > h2, .content-inner > .page-head, " +
     ".page-header h1, .page-head h1, .card > h2, .card > h3", "mo mo-up"],

    /* dashboard + report building blocks */
    [".dx-kpis > *", "mo mo-up"],
    [".dx-row > *", "mo mo-up"],
    [".dx-card", "mo mo-up"],
    [".dx-foot", "mo mo-fade"],

    /* every banded block on an app page, then the bootstrap columns inside */
    [".content-inner > *", "mo mo-up"],
    [".content-inner .row.g-2 > [class*='col-'], .content-inner .row.g-3 > [class*='col-'], " +
     ".content-inner .row.g-4 > [class*='col-']", "mo mo-up"],
    [".stat-card, .stat", "mo mo-up"],

    /* generic app cards, panels, tables, forms */
    [".card", "mo mo-up"],
    [".stat, .kpi-card, .summary-card, .tile, .list-group-item", "mo mo-up"],
    ["table.report, .table-responsive, .dx-table-wrap", "mo mo-fade"],
    ["table", "mo mo-fade"],
    ["form.app-form, .form-card", "mo mo-up"],

    /* home page sections that do not carry .rv already */
    [".h3-card, .h3-feature, .h3-step, .h3-price, .h3-faq, .h3-quote", "mo mo-up"],
    [".h3-title, .h3-sub, .h3-eyebrow", "mo mo-up"],
    [".h3-section > .hp-shell > *", "mo mo-up"],

    /* auth screens */
    [".ac-card", "mo mo-up"],
    [".ac-side", "mo mo-left"],

    /* long-form pages (terms, privacy) */
    [".doc-body > *", "mo mo-up"]
  ];

  /* images: a small settle-in, never a bounce */
  var IMAGE_RULE = ".content-inner img, .h3-section img, .ac-card img, .doc-body img, " +
                   ".page img";

  /* ----------------------------- tagging --------------------------------- */
  function tag(selector, classes, onlyTopLevel) {
    each(all(selector), function (el) {
      if (el.matches(SKIP) || hasAncestor(el, SKIP)) return;
      if (el.classList.contains("mo")) return;
      if (onlyTopLevel && hasAncestor(el, ".mo")) return;
      addClass(el, classes);
    });
  }

  function runRules() {
    RULES.forEach(function (rule) { tag(rule[0], rule[1], rule[0] === "table"); });
    each(all(IMAGE_RULE), function (img) {
      if (img.matches(SKIP) || hasAncestor(img, SKIP)) return;
      if (img.classList.contains("mo")) return;
      if (img.closest("[data-parallax]")) return;
      addClass(img, "mo mo-zoom");
    });
  }

  /* --------------------------- stagger groups ---------------------------- */
  function applyStagger() {
    var groups = [];
    each(all("[data-stagger]"), function (el) { groups.push(el); });

    /* grids that should cascade even without the attribute */
    each(all(".dx-kpis, .dx-row, .h3-grid, .h3-cards, .h3-plans, .ac-row, " +
             ".card-grid, .stats-grid, .row.g-2, .row.g-3, .row.g-4"), function (el) {
      if (groups.indexOf(el) === -1) groups.push(el);
    });

    groups.forEach(function (group) {
      var step = parseInt(group.getAttribute("data-stagger") || "70", 10) || 70;
      var children = Array.prototype.filter.call(group.children, function (child) {
        return child.classList && child.classList.contains("mo");
      });
      children.forEach(function (child, i) {
        child.style.setProperty("--mo-delay", Math.min(i * step, step * 6) + "ms");
      });
    });
  }

  /* ------------------------------ parallax ------------------------------- */
  var parallaxItems = [];

  function collectParallax() {
    each(all("[data-parallax]"), function (el) {
      if (el.closest(".sidebar, .topbar, .pb-root, .modal")) return;
      var factor = parseFloat(el.getAttribute("data-parallax"));
      if (isNaN(factor)) factor = 0.1;
      parallaxItems.push({ el: el, factor: factor, y: 0, queued: false });
    });
    /* the dashboard banner photo and the home hero glow drift by default */
    each(all(".dx-banner-photo"), function (el) {
      if (el.closest("[data-parallax]")) return;
      parallaxItems.push({ el: el, factor: 0.05, y: 0, queued: false });
    });
    if (parallaxItems.length > 14) parallaxItems.length = 14;
  }

  var ticking = false;

  function paintParallax() {
    var viewport = window.innerHeight || 800;
    parallaxItems.forEach(function (item) {
      var rect = item.el.getBoundingClientRect();
      if (rect.bottom < -200 || rect.top > viewport + 200) return;
      var centre = rect.top + rect.height / 2 - viewport / 2;
      var shift = -centre * item.factor;
      if (Math.abs(shift - item.y) < 0.4) return;
      item.y = shift;
      item.el.style.transform = "translate3d(0," + shift.toFixed(1) + "px,0)";
    });
    ticking = false;
  }

  function onScroll() {
    if (ticking || !parallaxItems.length) return;
    ticking = true;
    window.requestAnimationFrame(paintParallax);
  }

  /* ------------------------------- reveal -------------------------------- */
  var items = [];

  function reveal(el) {
    el.classList.add("is-in");
  }

  function startReveal() {
    items = Array.prototype.slice.call(all(".mo"));
    if (!items.length) return;

    if (reduce || !("IntersectionObserver" in window)) {
      items.forEach(reveal);
      return;
    }

    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        reveal(entry.target);
        io.unobserve(entry.target);
      });
    }, { rootMargin: "0px 0px -6% 0px", threshold: 0.08 });

    items.forEach(function (el) { io.observe(el); });

    /* anything still hidden after 3s is shown — a failed observer must never
       leave a blank page behind */
    window.setTimeout(function () {
      items.forEach(function (el) { if (!el.classList.contains("is-in")) reveal(el); });
    }, 3000);
  }

  /* elements already on screen at load appear right away, in one frame */
  function revealAboveTheFold() {
    var viewport = window.innerHeight || 800;
    items.forEach(function (el) {
      var rect = el.getBoundingClientRect();
      if (rect.top < viewport * 0.92 && rect.bottom > 0) reveal(el);
    });
  }

  /* ------------------------------- boot ---------------------------------- */
  function boot() {
    runRules();
    applyStagger();
    collectParallax();

    if (!reduce) root.classList.add("mo-ready");

    items = Array.prototype.slice.call(all(".mo"));

    if (reduce) {
      items.forEach(reveal);
      return;
    }

    root.classList.add("mo-ready");
    applyStagger();
    revealAboveTheFold();
    startReveal();

    if (parallaxItems.length) {
      window.addEventListener("scroll", onScroll, { passive: true });
      window.addEventListener("resize", function () { paintParallax(); }, { passive: true });
      paintParallax();
    }

    /* a page that swaps content in later (AJAX lists) can re-run the engine */
    document.addEventListener("mo:refresh", function () {
      runRules();
      applyStagger();
      items = Array.prototype.slice.call(all(".mo:not(.is-in)"));
      startReveal();
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }

  /* the visitor can flip the system setting while the page is open */
  if (reduceQuery.addEventListener) {
    reduceQuery.addEventListener("change", function (event) {
      if (!event.matches) return;
      each(all(".mo"), reveal);
      parallaxItems.forEach(function (item) { item.el.style.transform = ""; });
    });
  }
})();
