/* ==========================================================================
   ACCOUNTING PRO — motion engine v2 (IntersectionObserver, zero dependencies)
   --------------------------------------------------------------------------
   * auto-tags headings, cards, grids, tables, forms, images and sections on
     every page (home, app shell, auth screens, admin console)
   * reveals each element when ~15% of it has entered the viewport
   * cascades siblings 150ms apart (0 · .15 · .30 · .45 · .60 …)
   * optional replay: elements marked .mo-replay animate again on the way back
   * parallax in one rAF loop, skipped on phones and for reduced motion
   * never blocks first paint, never leaves content hidden (3s failsafe),
     never widens the document (transform + overflow-x: clip only)
   ========================================================================== */
(function () {
  "use strict";

  var reduceQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
  var reduce = reduceQuery.matches;
  var root = document.documentElement;

  var STEP = 150;      /* stagger step (ms) — spec: .00 .15 .30 .45 .60 … */
  var DELAY = 100;     /* default delay for a single element */
  var MAX_STEPS = 12;  /* a 30-card grid must not wait 4.5s */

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
  function clips(parent) {
    if (!parent) return false;
    var style = window.getComputedStyle(parent);
    return /hidden|clip|auto|scroll/.test(style.overflow + style.overflowX + style.overflowY);
  }

  /* ------------------------- what gets animated --------------------------
     Ordered rules, first match wins per element. Anything already tagged,
     inside a fixed shell, inside a modal, or inside the home page's own .rv
     system is left alone — never animate the same block twice.              */
  var SKIP = ".no-mo, .rv, .sidebar, .sidebar-scroll, .sidebar-footer, .topbar, " +
             ".pb-root, .pb-panel, .pb-launcher, .h3-float, .h3-fcard, .adm-top, " +
             ".modal, .dropdown-menu, .nav, .nav-link, .hero-dots, .hp-burger, " +
             "canvas, script, style";

  /* one selector, a list of directions that rotate band by band: this is what
     keeps a long page from feeling like a single repeated gesture */
  var MIX = ["mo mo-up", "mo mo-fade"];

  var RULES = [
    /* ---------- public home page: header (hero children are choreographed
       separately in HERO, everything below the fold uses the .rv system) --- */
    [".hp-nav-inner", "mo mo-down"],

    /* ---------- page headings ------------------------------------------- */
    [".content-inner > .page-head, .page-header, .page-head", "mo mo-down"],
    [".content-inner > h1, .content-inner > h2", "mo mo-down"],

    /* ---------- dashboard -------------------------------------------------- */
    [".dx-banner", "mo mo-up mo-hero"],
    [".dx-kpis > *", "mo mo-scale"],
    [".dx-row > *", "mo mo-up"],
    [".dx-card", "mo mo-up"],
    [".dx-foot", "mo mo-fade"],

    /* ---------- report + module pages ------------------------------------- */
    [".stat-card, .stat, .kpi-card, .summary-card", "mo mo-scale"],
    [".content-inner > *", MIX],
    [".content-inner .row > [class*='col-']", "mo mo-up"],
    [".card", "mo mo-up"],
    [".card > h2, .card > h3", "mo mo-fade"],
    [".tile, .quick-action, .export-row, .list-group-item", "mo mo-up"],
    ["table.report, .table-responsive, .dx-table-wrap", "mo mo-fade"],
    ["table", "mo mo-fade"],
    ["form.app-form, .form-card, .card form", "mo mo-up"],

    /* ---------- auth screens (login · register · reset · error) ----------- */
    [".auth-visual", "mo mo-left"],
    [".av-features > li", "mo mo-fade"],
    [".av-tagline", "mo mo-fade"],
    [".av-priority", "mo mo-scale"],
    [".auth-card", "mo mo-up"],
    [".auth-card .ac-field", "mo mo-up"],
    [".auth-card .ac-row, .auth-card .ac-or, .auth-card .ac-btn-outline, " +
     ".auth-card .ac-btn-primary, .auth-card .ac-note", "mo mo-fade"],

    /* ---------- long-form pages (terms, privacy, about) ------------------- */
    [".doc-body > *", "mo mo-up"],

    /* ---------- admin console -------------------------------------------- */
    [".adm-card, .adm-kpi", "mo mo-up"],
    [".adm-body > *", MIX]
  ];

  /* images: a restrained zoom, never a bounce */
  var IMAGE_RULE = ".content-inner img, .ac-card img, .doc-body img, .adm-body img, " +
                   ".page img";

  /* --------------------------- hero choreography -------------------------
     Phase 5 of the brief: heading fade-up, subtitle fade-in, description
     fade-up with a short delay, primary CTA scale-in, secondary CTA fade-in,
     supporting chips fade-in. The hero is above the fold, so this plays as a
     short entrance on load — measured from the first paint, not from a scroll. */
  var HERO = [
    [".h3-badge", "mo mo-fade", 0],
    [".h3-hero-title", "mo mo-up", 150],
    [".h3-hero-sub", null, 0],                 /* inline span — rides with the h1 */
    [".h3-hero-desc", "mo mo-up", 300],
    [".h3-hero-points", "mo mo-fade", 450],
    [".h3-hero .h3-hero-actions > :first-child", "mo mo-scale", 600],
    [".h3-hero .h3-hero-actions > :nth-child(2)", "mo mo-fade", 750],
    [".h3-hero-chips", "mo mo-fade", 900]
  ];

  /* ----------------------------- tagging --------------------------------- */
  var band = 0;

  function tag(selector, classes, onlyTopLevel) {
    var list = classes === MIX ? null : null;
    each(all(selector), function (el) {
      if (el.matches(SKIP) || hasAncestor(el, SKIP)) return;
      if (el.classList.contains("mo")) return;
      if (onlyTopLevel && hasAncestor(el, ".mo")) return;
      if (classes === MIX) {
        addClass(el, MIX[band % MIX.length]);
        band += 1;
      } else {
        addClass(el, classes);
      }
    });
  }

  function runRules() {
    band = 0;
    RULES.forEach(function (rule) {
      tag(rule[0], rule[1], rule[0] === "table");
    });

    HERO.forEach(function (rule) {
      each(all(rule[0]), function (el) {
        if (!rule[1]) return;
        if (el.classList.contains("mo") || el.closest(".no-mo")) return;
        addClass(el, rule[1]);
        if (rule[2] !== undefined) el.style.setProperty("--mo-delay", rule[2] + "ms");
      });
    });

    each(all(IMAGE_RULE), function (img) {
      if (img.matches(SKIP) || hasAncestor(img, SKIP)) return;
      if (img.classList.contains("mo")) return;
      if (img.closest("[data-parallax]")) return;
      addClass(img, "mo mo-zoom");
      if (clips(img.parentElement)) img.classList.add("mo-img");
    });
  }

  /* --------------------------- hover tagging ----------------------------- */
  var HOVER_RULE = ".card, .dx-card, .stat-card, .stat, .kpi-card, .summary-card, " +
                   ".tile, .quick-action, .export-row, .list-group-item, " +
                   ".auth-card, .h3-card, .h3-feature, .h3-plan, .h3-module, " +
                   ".h3-why-item, .h3-quote, .h3-contact-card";

  function tagHover() {
    each(all(HOVER_RULE), function (el) {
      if (el.matches(".no-mo") || hasAncestor(el, ".no-mo")) return;
      el.classList.add("mo-hover");
    });
  }

  /* --------------------------- stagger groups ---------------------------- */
  function applyStagger() {
    var groups = [];
    each(all("[data-stagger]"), function (el) { groups.push(el); });

    /* grids that should cascade even without the attribute */
    each(all(".dx-kpis, .dx-row, .card-grid, .stats-grid, .ac-row, .auth-card, " +
             ".av-features, .content-inner .row.g-2, .content-inner .row.g-3, " +
             ".content-inner .row.g-4"),
         function (el) { if (groups.indexOf(el) === -1) groups.push(el); });

    groups.forEach(function (group) {
      var step = parseInt(group.getAttribute("data-stagger") || String(STEP), 10) || STEP;
      var children = Array.prototype.filter.call(group.children, function (child) {
        return child.classList && child.classList.contains("mo");
      });
      children.forEach(function (child, i) {
        var delay = Math.min(i, MAX_STEPS) * step;
        child.style.setProperty("--mo-delay", delay + "ms");
      });
    });
  }

  /* ------------------------------ parallax ------------------------------- */
  var parallaxItems = [];
  var ticking = false;
  var mobile = (window.innerWidth || 1200) < 900;

  function collectParallax() {
    each(all("[data-parallax]"), function (el) {
      if (el.closest(".sidebar, .topbar, .pb-root, .modal")) return;
      var factor = parseFloat(el.getAttribute("data-parallax"));
      if (isNaN(factor)) factor = 0.1;
      parallaxItems.push({ el: el, factor: factor, y: 0 });
    });
    /* the dashboard banner photo drifts a touch by default */
    each(all(".dx-banner-photo"), function (el) {
      if (el.closest("[data-parallax]")) return;
      parallaxItems.push({ el: el, factor: 0.05, y: 0 });
    });
    if (parallaxItems.length > 14) parallaxItems.length = 14;
  }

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
  var ioShort = null;  /* elements shorter than the viewport: 15% visible */
  var ioTall = null;   /* taller blocks: 15% of the viewport travelled */
  var settled = new WeakSet();

  function settle(el) {
    if (settled.has(el)) return;
    settled.add(el);
    el.classList.add("is-done");
  }

  function reveal(el) {
    if (!el.classList.contains("is-in")) el.classList.add("is-in");
    var delay = parseInt(window.getComputedStyle(el).getPropertyValue("--mo-delay"), 10) || 0;
    var dur = parseInt(window.getComputedStyle(el).getPropertyValue("--mo-dur"), 10) || 800;
    window.setTimeout(function () { settle(el); }, delay + dur + 120);
    /* a fast, accurate path: settle the moment the transform finishes */
    el.addEventListener("transitionend", function onEnd(event) {
      if (event.propertyName !== "transform" && event.propertyName !== "opacity") return;
      el.removeEventListener("transitionend", onEnd);
      settle(el);
    });
  }

  function hide(el) {
    el.classList.remove("is-in");
    el.classList.remove("is-done");
    settled.delete(el);
  }

  /* while the preloader curtain is up, the entrance is parked: the hero and
     the navigation wait for the `pl:done` event instead of animating unseen */
  function heldItems() {
    return Array.prototype.slice.call(all(".h3-hero .mo, .hp-nav-inner.mo"));
  }

  function releaseEntrance() {
    heldItems().forEach(function (el) {
      el.classList.remove("mo-wait");
      reveal(el);
    });
  }

  function startReveal() {
    var items = Array.prototype.slice.call(all(".mo:not(.is-in):not(.mo-wait)"));
    if (!items.length) return;

    if (reduce || !("IntersectionObserver" in window)) {
      items.forEach(function (el) { el.classList.add("is-in"); });
      return;
    }

    var viewport = window.innerHeight || 800;

    function onIntersect(entries) {
      entries.forEach(function (entry) {
        var el = entry.target;
        var need = el.__moNeed || 0.15;
        var seen = el.__moSeen;
        var replay = el.classList.contains("mo-replay");

        if (entry.isIntersecting && entry.intersectionRatio >= need) {
          el.__moSeen = true;
          reveal(el);
          if (!replay) { ioShort.unobserve(el); ioTall.unobserve(el); }
          return;
        }
        /* replay: only after the element has genuinely left the screen */
        if (replay && seen && !entry.isIntersecting) hide(el);
      });
    }

    /* threshold 0 is registered so that "left the screen" is always reported;
       the reveal itself waits for the 15% mark (see element.__moNeed below) */
    if (!ioShort) ioShort = new IntersectionObserver(onIntersect, { threshold: [0, 0.15] });
    if (!ioTall) ioTall = new IntersectionObserver(onIntersect, {
      rootMargin: "0px 0px -15% 0px", threshold: [0, 0.01]
    });

    items.forEach(function (el) {
      var tall = el.getBoundingClientRect().height > viewport * 0.85;
      el.__moNeed = tall ? 0.01 : 0.15;
      (tall ? ioTall : ioShort).observe(el);
    });

    /* a failed observer must never leave a blank page behind (an element a
       replay pass has already played is left to the observer) */
    window.setTimeout(function () {
      each(all(".mo:not(.is-in)"), function (el) {
        if (el.__moSeen || el.classList.contains("mo-wait")) return;
        el.classList.add("is-in");
        el.__moSeen = true;
      });
    }, 3000);
  }

  /* ------------------------------- boot ---------------------------------- */
  function boot() {
    runRules();
    tagHover();
    applyStagger();
    collectParallax();

    var items = Array.prototype.slice.call(all(".mo"));
    if (!items.length) return;

    root.classList.add("mo-ready");

    if (reduce) {
      items.forEach(function (el) { el.classList.add("is-in"); });
      return;
    }

    applyStagger();

    var pendingCurtain = root.classList.contains("pl-js") && !root.classList.contains("pl-done");
    if (pendingCurtain) {
      heldItems().forEach(function (el) { el.classList.add("mo-wait"); });
      document.addEventListener("pl:done", function () {
        releaseEntrance();
        startReveal();
      }, { once: true });
      /* hard safety net: never leave the hero invisible */
      window.setTimeout(function () {
        if (root.classList.contains("pl-done") || root.classList.contains("pl-off")) return;
        root.classList.add("pl-done");
        releaseEntrance();
        startReveal();
      }, 6000);
    }

    startReveal();

    if (parallaxItems.length && !mobile) {
      window.addEventListener("scroll", onScroll, { passive: true });
      window.addEventListener("resize", function () {
        mobile = (window.innerWidth || 1200) < 900;
        paintParallax();
      }, { passive: true });
      paintParallax();
    }

    /* a page that swaps content in later can re-run the engine */
    document.addEventListener("mo:refresh", function () {
      runRules();
      tagHover();
      applyStagger();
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
      each(all(".mo"), function (el) { el.classList.add("is-in"); });
      parallaxItems.forEach(function (item) { item.el.style.transform = ""; });
    });
  }
})();
