/* ==========================================================================
   ACCOUNTING PRO — public home page behaviour
   --------------------------------------------------------------------------
   hero slider v2  · one shared slide state drives the background photograph
                     AND the text (badge, headline line, description, chips)
                     so the two can never drift apart
   mobile menu     · unchanged behaviour
   contact form    · unchanged behaviour
   The old duplicate scroll-reveal that lived here is gone: the page has one
   reveal system (.rv in anim.css + home-anim.js) so nothing is animated twice.
   ========================================================================== */
(function () {
  "use strict";

  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var root = document.documentElement;

  /* run once the curtain is up (or immediately when there is no curtain) */
  function afterIntro(fn) {
    if (!root.classList.contains("pl-js") || root.classList.contains("pl-done")) {
      fn();
      return;
    }
    document.addEventListener("pl:done", fn, { once: true });
    /* if the preloader script dies, never leave the hero frozen */
    window.setTimeout(function () {
      if (!root.classList.contains("pl-done")) return;
      fn();
    }, 7000);
  }

  /* ------------------------------ hero slider ---------------------------- */
  function initHero() {
    var hero = document.querySelector(".hero");
    var slides = Array.prototype.slice.call(document.querySelectorAll(".hero-slide"));
    var dots = Array.prototype.slice.call(document.querySelectorAll("#heroDots button"));
    var dataEl = document.getElementById("heroSlideData");
    if (!hero || slides.length < 2) return;

    var data = [];
    try { data = JSON.parse(dataEl.textContent); } catch (e) { data = []; }
    if (!data.length) return;

    /* interval: default 2 s, clamped to the allowed 1.5 – 2 s range */
    var DWELL = parseInt(hero.getAttribute("data-interval") || "2000", 10) || 2000;
    DWELL = Math.min(2000, Math.max(1500, DWELL));

    var badgeText = document.getElementById("heroBadgeText");
    var sub = document.getElementById("heroSub");
    var desc = document.getElementById("heroDesc");
    var chips = Array.prototype.slice.call(document.querySelectorAll("#heroChips li"));
    var textEls = Array.prototype.slice.call(document.querySelectorAll(".h3-hero [data-hs]"));

    var index = 0;
    var timer = null;
    var swapTimer = null;
    var visible = true;
    var busy = false;

    /* stagger: 0.1 s between the text elements, from index1 to 6 */
    textEls.forEach(function (el, i) {
      el.style.setProperty("--hs-delay", (i * 100) + "ms");
    });

    /* ---------- keep the CTA row perfectly still ----------
       the longest description reserves the height, so the buttons under it
       never move when the words change */
    function reserveHeight() {
      if (!desc) return;
      desc.style.minHeight = "";
      var max = 0;
      data.forEach(function (slide) {
        desc.textContent = slide.desc || "";
        max = Math.max(max, desc.offsetHeight);
      });
      desc.style.minHeight = max + "px";
      writeText(index);
    }

    function writeText(i) {
      var slide = data[i];
      if (!slide) return;
      if (badgeText) badgeText.textContent = slide.badge || "";
      if (sub) sub.textContent = slide.sub || "";
      if (desc) desc.textContent = slide.desc || "";
      chips.forEach(function (li, k) {
        var span = li.querySelector(".hs-chip");
        if (span && slide.chips && slide.chips[k] != null) span.textContent = slide.chips[k];
      });
    }

    function paintBackground(i) {
      slides.forEach(function (slide, k) {
        slide.classList.toggle("is-active", k === i);
      });
      dots.forEach(function (dot, k) {
        dot.classList.toggle("is-active", k === i);
        dot.setAttribute("aria-selected", k === i ? "true" : "false");
      });
    }

    /* text: out 0.3 s (staggered) → swap → in 0.6 s (staggered) */
    function swapText(i) {
      if (reduceMotion || !textEls.length) { writeText(i); return; }
      busy = true;
      textEls.forEach(function (el) { el.classList.add("hs-out"); });

      window.clearTimeout(swapTimer);
      swapTimer = window.setTimeout(function () {
        writeText(i);
        textEls.forEach(function (el) {
          el.classList.remove("hs-out");
          el.classList.add("hs-pre");
        });
        /* force the parked state to be painted before the fade-in runs */
        void (desc ? desc.offsetHeight : 0);
        window.requestAnimationFrame(function () {
          textEls.forEach(function (el) { el.classList.remove("hs-pre"); });
          window.setTimeout(function () { busy = false; }, 700);
        });
      }, 270);
    }

    function goTo(next, animate) {
      var target = ((next % slides.length) + slides.length) % slides.length;
      if (target === index && animate !== "force") return;
      index = target;
      paintBackground(index);
      if (animate === false) { writeText(index); return; }
      swapText(index);
      warmUp(index + 1);
    }

    /* the next photograph is already decoded before it is needed */
    function warmUp(next) {
      var slide = slides[((next % slides.length) + slides.length) % slides.length];
      if (!slide) return;
      var img = slide.querySelector("img");
      if (img && !img.complete) {
        img.loading = "eager";
      }
      var source = slide.querySelector('source');
      var url = (source && source.getAttribute("srcset")) || (img && img.getAttribute("src"));
      if (url) { var pre = new Image(); pre.decoding = "async"; pre.src = url; }
    }

    /* idempotent: any stray hover/visibility event must never restart the
       cycle half-way, which would stretch a 2 s slide into 3.7 s */
    function start() {
      if (timer) return;
      if (reduceMotion) return;          /* no autoplay for reduced motion */
      if (!visible || document.hidden) return;
      timer = window.setInterval(function () { goTo(index + 1, true); }, DWELL);
    }
    function stop() {
      if (timer) { window.clearInterval(timer); timer = null; }
    }
    function restart() { stop(); start(); }

    dots.forEach(function (dot, i) {
      dot.addEventListener("click", function () { goTo(i, "force"); restart(); });
    });

    /* pause while the visitor is reading, resume afterwards */
    hero.addEventListener("mouseenter", stop);
    hero.addEventListener("mouseleave", start);
    hero.addEventListener("focusin", stop);
    hero.addEventListener("focusout", start);
    document.addEventListener("visibilitychange", function () {
      if (document.hidden) { stop(); } else { start(); }
    });

    /* no work while the hero is off screen */
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(function (entries) {
        visible = entries[0].isIntersecting;
        if (visible) { start(); } else { stop(); }
      }, { threshold: 0.12 }).observe(hero);
    }

    hero.addEventListener("keydown", function (event) {
      if (event.key === "ArrowRight") { goTo(index + 1, "force"); restart(); }
      if (event.key === "ArrowLeft") { goTo(index - 1, "force"); restart(); }
    });

    /* first paint: background 0 + text 0 are already in the markup, and the
       height of the longest description is reserved before anything moves */
    paintBackground(0);
    reserveHeight();
    writeText(0);
    warmUp(1);

    var resizeTimer = null;
    window.addEventListener("resize", function () {
      window.clearTimeout(resizeTimer);
      resizeTimer = window.setTimeout(function () {
        if (!busy) reserveHeight();
      }, 220);
    }, { passive: true });

    afterIntro(function () { start(); });
  }

  /* --------------------------- mobile navigation ------------------------- */
  function initNav() {
    var burger = document.getElementById("hpBurger");
    var links = document.getElementById("hpNavLinks");
    if (!burger || !links) return;

    function close() {
      links.classList.remove("is-open");
      burger.setAttribute("aria-expanded", "false");
      burger.setAttribute("aria-label", "Open menu");
    }
    function toggle() {
      var open = links.classList.toggle("is-open");
      burger.setAttribute("aria-expanded", open ? "true" : "false");
      burger.setAttribute("aria-label", open ? "Close menu" : "Open menu");
    }

    burger.addEventListener("click", function (event) {
      event.stopPropagation();
      toggle();
    });
    links.addEventListener("click", function (event) {
      if (event.target.closest("a")) close();
    });
    document.addEventListener("click", function (event) {
      if (!links.classList.contains("is-open")) return;
      if (!links.contains(event.target) && event.target !== burger) close();
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") close();
    });
    window.addEventListener("resize", function () {
      if (window.innerWidth > 900) close();
    });
  }

  /* ----------------------------- contact form ---------------------------- */
  function initContactForm() {
    var form = document.getElementById("contactForm");
    if (!form) return;

    form.addEventListener("submit", function (event) {
      if (!form.checkValidity()) {
        event.preventDefault();
        event.stopPropagation();
        var firstInvalid = form.querySelector(":invalid");
        if (firstInvalid) firstInvalid.focus();
        form.reportValidity();
      }
    });

    form.querySelectorAll("input, textarea").forEach(function (field) {
      field.addEventListener("input", function () {
        if (field.validity.quitevalid !== undefined) return;
        field.classList.toggle("is-invalid", field.required && !field.checkValidity());
      });
    });
  }

  function boot() {
    initHero();
    initNav();
    initContactForm();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
