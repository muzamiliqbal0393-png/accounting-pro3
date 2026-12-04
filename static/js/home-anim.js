/* ==========================================================================
   ACCOUNTING PRO — home page motion (reveal on scroll, counters, parallax)
   --------------------------------------------------------------------------
   The public home page keeps its own .rv system (motion.js deliberately skips
   .rv so nothing is animated twice). v2 aligns it with the site-wide spec:
     · reveal fires when ~15% of the element is inside the viewport
     · siblings cascade 150ms apart (0 · .15 · .30 · .45 …)
     · left/right slides travel 70px, fade-up travels 40px (see anim.css)
     · .rv-replay re-animates when the block is scrolled away and back
   ~3 KB of logic, no dependencies, honours prefers-reduced-motion.
   ========================================================================== */
(function () {
  "use strict";

  var reduceQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
  var reduce = reduceQuery.matches;
  var root = document.documentElement;
  root.classList.add("anim-ready");

  var revealables = Array.prototype.slice.call(document.querySelectorAll(".rv"));

  /* ------------------------- stagger, 150ms per step ---------------------- */
  /* every .rv that shares a parent with other .rv elements cascades; a lone
     element keeps the default 100ms start delay from anim.css */
  function assignStagger() {
    var groups = [];
    revealables.forEach(function (el) {
      var parent = el.parentElement;
      if (!parent) return;
      if (groups.indexOf(parent) === -1) groups.push(parent);
    });
    groups.forEach(function (parent) {
      var kids = Array.prototype.filter.call(parent.children, function (child) {
        return child.classList && child.classList.contains("rv");
      });
      if (kids.length < 2) return;
      kids.forEach(function (child, i) {
        var explicit = parseInt(child.getAttribute("data-delay") || "", 10);
        var delay = isNaN(explicit) ? i * 150 : explicit;
        child.style.setProperty("--rv-delay", delay + "ms");
      });
    });
  }

  function show(el) { el.classList.add("is-in"); el.__rvShown = true; }

  if (revealables.length) {
    assignStagger();

    if (reduce || !("IntersectionObserver" in window)) {
      revealables.forEach(show);
    } else {
      var onIntersect = function (entries) {
        entries.forEach(function (entry) {
          var el = entry.target;
          var replay = el.classList.contains("rv-replay");
          if (entry.isIntersecting && entry.intersectionRatio >= (el.__rvNeed || 0.15)) {
            show(el);
            if (!replay) { ioShort.unobserve(el); ioTall.unobserve(el); }
            return;
          }
          /* replay only after the block has fully left the screen */
          if (replay && !entry.isIntersecting) el.classList.remove("is-in");
        });
      };
      /* 0 is registered so that "left the screen" is always reported */
      var ioShort = new IntersectionObserver(onIntersect, { threshold: [0, 0.15] });
      var ioTall = new IntersectionObserver(onIntersect, {
        rootMargin: "0px 0px -15% 0px", threshold: [0, 0.01]
      });
      var viewport = window.innerHeight || 800;
      revealables.forEach(function (el) {
        var tall = el.getBoundingClientRect().height > viewport * 0.85;
        el.__rvNeed = tall ? 0.01 : 0.15;
        if (tall) {
          ioTall.observe(el);
        } else {
          ioShort.observe(el);
        }
      });

      /* if the observers never fire, nothing may stay hidden */
      window.setTimeout(function () {
        revealables.forEach(function (el) {
          if (el.__rvShown) return;      /* already played — replay owns it now */
          el.classList.add("is-in");
          el.__rvShown = true;
        });
      }, 3000);
    }
  }

  /* ------------------------- hover layer (300ms) -------------------------- */
  /* the home page reveals with .rv, so the shared hover class is added here */
  Array.prototype.forEach.call(
    document.querySelectorAll(".h3-card, .h3-plan, .h3-module, .h3-why-item, " +
                             ".h3-quote, .h3-contact-card, .h3-stat"),
    function (el) { el.classList.add("mo-hover"); });

  /* ------------------------------ counters -------------------------------- */
  var counters = Array.prototype.slice.call(document.querySelectorAll("[data-count]"));
  function runCounter(el) {
    var target = parseInt(el.getAttribute("data-count"), 10) || 0;
    var pad = parseInt(el.getAttribute("data-pad") || "0", 10);
    var suffix = el.getAttribute("data-suffix") || "";
    if (reduce) {
      el.textContent = (pad ? String(target).padStart(pad, "0") : String(target)) + suffix;
      return;
    }
    var started = null;
    var duration = 1150;
    function frame(now) {
      if (started === null) started = now;
      var p = Math.min((now - started) / duration, 1);
      var eased = 1 - Math.pow(1 - p, 3);      /* power2.out */
      var value = Math.round(target * eased);
      el.textContent = (pad ? String(value).padStart(pad, "0") : String(value)) + suffix;
      if (p < 1) window.requestAnimationFrame(frame);
    }
    window.requestAnimationFrame(frame);
  }

  if (reduce || !("IntersectionObserver" in window)) {
    counters.forEach(runCounter);
  } else {
    var cio = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        runCounter(entry.target);
        cio.unobserve(entry.target);
      });
    }, { threshold: 0.4 });
    counters.forEach(function (el) { cio.observe(el); });
  }

  /* --------------------------- hero parallax ------------------------------ */
  /* the container is transformed (the cards inside keep their own float
     animations), so nothing fights over the transform property */
  var floatWrap = document.querySelector(".h3-float");
  var hero = document.querySelector(".h3-hero");
  if (!reduce && floatWrap && hero && window.innerWidth >= 900) {
    floatWrap.style.transition = "transform .35s ease-out";
    window.addEventListener("scroll", function () {
      var y = window.scrollY || 0;
      if (y < 900) floatWrap.style.transform = "translate3d(0," + (-y * 0.05).toFixed(1) + "px,0)";
    }, { passive: true });

    if (window.matchMedia("(pointer: fine)").matches) {
      hero.addEventListener("mousemove", function (event) {
        var rect = hero.getBoundingClientRect();
        var dx = (event.clientX - rect.left) / rect.width - 0.5;
        var dy = (event.clientY - rect.top) / rect.height - 0.5;
        floatWrap.style.transform = "translate3d(" + (dx * 18).toFixed(1) + "px," +
          (dy * 14).toFixed(1) + "px,0)";
      });
      hero.addEventListener("mouseleave", function () { floatWrap.style.transform = ""; });
    }
  }
})();
