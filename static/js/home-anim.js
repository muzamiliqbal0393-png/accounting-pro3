/* ==========================================================================
   ACCOUNTING PRO — home page motion (reveal on scroll, counters, parallax)
   ~2 KB of logic, no dependencies. Honours prefers-reduced-motion.
   ========================================================================== */
(function () {
  "use strict";

  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  document.documentElement.classList.add("anim-ready");

  /* ------------------------------ reveal ---------------------------------- */
  var revealables = Array.prototype.slice.call(document.querySelectorAll(".rv"));
  if (!revealables.length && !reduce) return;

  function show(el) { el.classList.add("is-in"); }

  if (reduce || !("IntersectionObserver" in window)) {
    revealables.forEach(show);
  } else {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        var el = entry.target;
        var delay = parseInt(el.getAttribute("data-delay") || "0", 10);
        if (delay) {
          window.setTimeout(function () { show(el); }, delay);
        } else {
          show(el);
        }
        io.unobserve(el);
      });
    }, { rootMargin: "0px 0px -8% 0px", threshold: 0.12 });
    revealables.forEach(function (el) { io.observe(el); });
  }

  /* failsafe: if anything above never fires, show everything after 2.5s */
  window.setTimeout(function () {
    revealables.forEach(function (el) {
      if (!el.classList.contains("is-in")) el.classList.add("is-in");
    });
  }, 2500);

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
      var eased = 1 - Math.pow(1 - p, 3);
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
  if (!reduce && floatWrap && hero) {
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
