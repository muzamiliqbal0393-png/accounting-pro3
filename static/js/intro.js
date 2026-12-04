/* ==========================================================================
   ACCOUNTING PRO — preloader controller (public pages)
   --------------------------------------------------------------------------
   Progress is honest: it is measured from real readiness signals, never from
   a made-up timer.
       62 %  the four hero photographs (bytes on screen)
       13 %  DOM parsed and interactive
       25 %  window "load" — styles, fonts, scripts, the rest
   The bar animates towards whatever has actually happened. It never fills
   itself. Minimum curtain time 1.2 s so the logo animation can be seen; exit
   is 0.7 s (see intro.css). When the curtain lifts it fires `pl:done`, which
   is the signal motion.js waits for before the homepage entrance plays.
   ========================================================================== */
(function () {
  "use strict";

  var root = document.documentElement;
  var node = document.getElementById("plRoot");
  if (!node || !root.classList.contains("pl-js")) return;

  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var MIN = reduce ? 300 : 1200;
  var started = window.performance && performance.now ? performance.now() : Date.now();

  var fill = document.getElementById("plFill");
  var pctEl = document.getElementById("plPct");
  var stateEl = document.getElementById("plState");
  var bar = document.getElementById("plBar");

  var shown = 0;
  var target = 0;
  var exiting = false;
  var finished = false;

  /* ---------------- honest signals ---------------- */
  var images = Array.prototype.slice.call(document.querySelectorAll(".hero-slide img"));
  var total = images.length;      /* pages without a hero (terms, privacy) have none */
  var loaded = 0;

  function bump() {
    loaded += 1;
    recompute();
  }

  images.forEach(function (img) {
    if (img.complete) {
      loaded += 1;
    } else {
      img.addEventListener("load", bump, { once: true });
      img.addEventListener("error", bump, { once: true });
    }
  });

  var domReady = document.readyState !== "loading";
  var winLoaded = document.readyState === "complete";

  document.addEventListener("DOMContentLoaded", function () {
    domReady = true;
    recompute();
  });
  window.addEventListener("load", function () {
    domReady = true;
    winLoaded = true;
    recompute();
  });

  /* a page with no hero photographs is not "0% loaded" — that share of the
     bar is already satisfied, so the curtain never waits for images that
     were never there */
  function imageShare() {
    return total ? (loaded / total) * 62 : 62;
  }

  function recompute() {
    target = imageShare() + (domReady ? 13 : 0) + (winLoaded ? 25 : 0);
    if (stateEl) {
      stateEl.textContent = winLoaded
        ? "Ready"
        : domReady
          ? "Finishing assets"
          : "Preparing workspace";
    }
  }

  /* ---------------- paint the number ---------------- */
  function paint(now) {
    if (finished) return;

    var elapsed = (now || 0) - started;
    var ceiling = winLoaded ? 100 : 92;     /* never claims 100 early */
    var goal = Math.min(target, ceiling);

    /* ease towards the real value — a patient bar, not a fake one */
    if (shown < goal) shown = Math.min(goal, shown + Math.max(0.45, (goal - shown) * 0.055));
    /* the bar stops at 96% while the curtain is still up; the last 4% is the
       exit itself, so the number never sits at 100% waiting for nothing */
    var shownInt = Math.min(96, Math.round(shown));

    if (fill) fill.style.width = shownInt + "%";
    if (pctEl) pctEl.textContent = shownInt + "%";
    if (bar) bar.setAttribute("aria-valuenow", String(shownInt));

    if (window.__pl) { window.__pl.shown = shownInt; window.__pl.target = Math.round(goal); }

    if (winLoaded && elapsed >= MIN && shown >= 95) {
      finish();
      return;
    }
    window.requestAnimationFrame(paint);
  }

  function finish() {
    if (finished) return;
    finished = true;
    if (fill) fill.style.width = "100%";
    if (pctEl) pctEl.textContent = "100%";

    /* hand over to the page: the entrance starts as the curtain lifts */
    root.classList.add("pl-done");
    window.setTimeout(function () {
      document.dispatchEvent(new CustomEvent("pl:done"));
    }, 60);

    window.setTimeout(function () {
      root.classList.add("pl-off");
      if (node && node.parentNode) node.parentNode.removeChild(node);
    }, reduce ? 120 : 780);
  }

  window.__pl = { shown: 0, target: 0, finish: finish };

  recompute();
  window.requestAnimationFrame(paint);

  /* a slow third-party asset must not hold the visitor hostage */
  window.setTimeout(function () { if (!finished) finish(); }, 4000);

  /* coming back through the browser cache: no second curtain */
  window.addEventListener("pageshow", function (event) {
    if (event.persisted) finish();
  });
})();
