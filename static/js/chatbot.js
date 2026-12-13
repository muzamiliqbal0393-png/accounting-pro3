/* ==========================================================================
   MIZAN — "Pro Bot" chat widget (front-end only)
   Talks to the app's own /api/chat endpoint (local rules engine, no external AI).
   Transcripts are stored server-side; the browser keeps a session id so a
   visitor sees their own history after a reload.
   ========================================================================== */
(function () {
  "use strict";

  var root = document.querySelector(".pb-root");
  if (!root) return;

  var API = "/api/chat";
  var HISTORY = "/api/chat/history";
  var KEY = "pb_chat_session";
  var launched = false;

  var launcher = root.querySelector(".pb-launcher");
  var panel = root.querySelector(".pb-panel");
  var closeBtn = root.querySelector(".pb-close");
  var body = root.querySelector(".pb-body");
  var quickWrap = root.querySelector(".pb-quick");
  var form = root.querySelector(".pb-form");
  var input = root.querySelector(".pb-form textarea");
  var sendBtn = root.querySelector(".pb-send");

  var csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";

  function sessionId() {
    var id = null;
    try { id = localStorage.getItem(KEY); } catch (e) {}
    if (!id || !/^[A-Za-z0-9_-]{8,64}$/.test(id)) {
      id = "pb" + Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
      try { localStorage.setItem(KEY, id); } catch (e) {}
    }
    return id;
  }

  /* ---------- tiny markdown: **bold** and `code` ---------- */
  function esc(s) {
    return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }
  function md(s) {
    return esc(s)
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>")
      .replace(/`([^`]+)`/g, "<code>$1</code>");
  }

  function clock() {
    var d = new Date();
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  function bubble(role, text) {
    var wrap = document.createElement("div");
    wrap.className = "pb-msg " + (role === "user" ? "is-user" : "is-bot");
    var icon = role === "user"
      ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>'
      : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="7" width="16" height="12" rx="4"/><path d="M12 3v4"/><circle cx="9" cy="13" r="1"/><circle cx="15" cy="13" r="1"/></svg>';
    wrap.innerHTML =
      '<span class="pb-mini" aria-hidden="true">' + icon + "</span>" +
      '<div class="pb-bubble">' + md(text) +
      '<span class="pb-time">' + clock() + "</span></div>";
    body.appendChild(wrap);
    body.scrollTop = body.scrollHeight;
    return wrap;
  }

  var typingEl = null;
  function showTyping() {
    if (typingEl) return;
    typingEl = document.createElement("div");
    typingEl.className = "pb-msg is-bot";
    typingEl.innerHTML =
      '<span class="pb-mini" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><rect x="4" y="7" width="16" height="12" rx="4"/><path d="M12 3v4"/></svg></span>' +
      '<div class="pb-bubble"><span class="pb-typing"><i></i><i></i><i></i></span></div>';
    body.appendChild(typingEl);
    body.scrollTop = body.scrollHeight;
  }
  function hideTyping() {
    if (typingEl && typingEl.parentNode) typingEl.parentNode.removeChild(typingEl);
    typingEl = null;
  }

  function setQuick(list) {
    quickWrap.innerHTML = "";
    (list || []).slice(0, 3).forEach(function (q) {
      var b = document.createElement("button");
      b.type = "button";
      b.textContent = q;
      b.addEventListener("click", function () { send(q); });
      quickWrap.appendChild(b);
    });
  }

  var busy = false;
  function send(text) {
    text = (text || "").trim();
    if (!text || busy) return;
    busy = true;
    sendBtn.disabled = true;
    bubble("user", text);
    input.value = "";
    input.style.height = "40px";
    setQuick([]);
    showTyping();

    fetch(API, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrf
      },
      body: JSON.stringify({
        message: text,
        session: sessionId(),
        page: location.pathname
      })
    })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        hideTyping();
        bubble("bot", data.reply || "Sorry — something went wrong. Please try again.");
        setQuick(data.quick);
      })
      .catch(function () {
        hideTyping();
        bubble("bot", "Connection problem — refresh the page and try again.");
      })
      .finally(function () {
        busy = false;
        sendBtn.disabled = false;
        body.scrollTop = body.scrollHeight;
      });
  }

  function open() {
    resetLauncherPos();
    root.classList.add("is-open");
    panel.setAttribute("aria-hidden", "false");
    if (!launched) {
      launched = true;
      loadHistory();
    }
    setTimeout(function () { input.focus(); }, 120);
  }
  function close() {
    root.classList.remove("is-open");
    panel.setAttribute("aria-hidden", "true");
    launcher.focus();
  }

  function greet() {
    bubble("bot",
      "Hello! I'm **Pro Bot**, the MIZAN assistant.\n\n" +
      "Ask me about vouchers, trial balance, adjustments, reports (PDF/Word/Excel), " +
      "inventory, budgets or your own account.");
    setQuick(["What modules are included?", "How do I post a voucher?",
              "Is my data secure?"]);
  }

  function loadHistory() {
    fetch(HISTORY + "?session=" + encodeURIComponent(sessionId()))
      .then(function (r) { return r.json(); })
      .then(function (data) {
        var msgs = (data && data.messages) || [];
        if (!msgs.length) { greet(); return; }
        msgs.slice(-40).forEach(function (m) { bubble(m.role, m.content); });
      })
      .catch(greet);
  }

  /* ---------- the launcher can be dragged anywhere on screen ----------
     Some figures sit in the bottom-right corner of wide pages, so the round
     button must be movable. Drag it with the mouse or a finger; a tap still
     opens the assistant (a drag of more than 5px never opens it). The spot is
     remembered in localStorage, and the button returns to its default corner
     when the panel opens so the conversation always fits on screen. */
  var resetLauncherPos = function () {};
  (function () {
    var POS_KEY = "pb_launcher_pos";
    var drag = null;
    var suppressUntil = 0;

    function clamp(v, min, max) { return Math.max(min, Math.min(max, v)); }

    function place(x, y, save) {
      var box = root.getBoundingClientRect();
      var w = box.width || 60, h = box.height || 60;
      x = clamp(x, 6, Math.max(6, window.innerWidth - w - 6));
      y = clamp(y, 6, Math.max(6, window.innerHeight - h - 6));
      root.style.left = x + "px";
      root.style.top = y + "px";
      root.style.right = "auto";
      root.style.bottom = "auto";
      if (save) {
        try { localStorage.setItem(POS_KEY, Math.round(x) + "," + Math.round(y)); } catch (e) {}
      }
    }

    function placeDefault() {
      root.style.left = "";
      root.style.top = "";
      root.style.right = "";
      root.style.bottom = "";
    }

    resetLauncherPos = function () {
      placeDefault();
      try { localStorage.removeItem(POS_KEY); } catch (e) {}
    };

    function restore() {
      var saved = null;
      try { saved = localStorage.getItem(POS_KEY); } catch (e) {}
      if (!saved) return;
      var bits = saved.split(",");
      var x = parseFloat(bits[0]), y = parseFloat(bits[1]);
      if (isNaN(x) || isNaN(y)) return;
      place(x, y, false);
    }

    /* the click that ends a drag must not open the panel */
    launcher.addEventListener("click", function (ev) {
      if (Date.now() < suppressUntil) {
        ev.preventDefault();
        ev.stopImmediatePropagation();
      }
    }, true);

    launcher.addEventListener("pointerdown", function (ev) {
      if (ev.button !== undefined && ev.button !== 0) return;
      var box = root.getBoundingClientRect();
      drag = { id: ev.pointerId, sx: ev.clientX, sy: ev.clientY,
               ox: box.left, oy: box.top, moved: false };
      try { launcher.setPointerCapture(ev.pointerId); } catch (e) {}
      root.classList.add("is-dragging");
    });

    launcher.addEventListener("pointermove", function (ev) {
      if (!drag || ev.pointerId !== drag.id) return;
      var dx = ev.clientX - drag.sx, dy = ev.clientY - drag.sy;
      if (!drag.moved && Math.abs(dx) < 5 && Math.abs(dy) < 5) return;
      drag.moved = true;
      ev.preventDefault();
      place(drag.ox + dx, drag.oy + dy, false);
    });

    function endDrag(ev) {
      if (!drag || (ev && ev.pointerId !== drag.id)) return;
      var moved = drag.moved;
      drag = null;
      root.classList.remove("is-dragging");
      try { launcher.releasePointerCapture(ev.pointerId); } catch (e) {}
      if (moved) {
        var box = root.getBoundingClientRect();
        place(box.left, box.top, true);
        suppressUntil = Date.now() + 400;
      }
    }
    launcher.addEventListener("pointerup", endDrag);
    launcher.addEventListener("pointercancel", endDrag);

    window.addEventListener("resize", function () {
      var saved = null;
      try { saved = localStorage.getItem(POS_KEY); } catch (e) {}
      if (!saved) return;
      var bits = saved.split(",");
      place(parseFloat(bits[0]) || 0, parseFloat(bits[1]) || 0, true);
    });

    restore();
  })();

  launcher.addEventListener("click", open);
  /* any element in the page can open the assistant: data-pb-open */
  document.querySelectorAll("[data-pb-open]").forEach(function (el) {
    el.addEventListener("click", function (ev) { ev.preventDefault(); open(); });
  });
  closeBtn.addEventListener("click", close);
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && root.classList.contains("is-open")) close();
  });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    send(input.value);
  });
  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send(input.value);
    }
  });
  input.addEventListener("input", function () {
    input.style.height = "40px";
    input.style.height = Math.min(input.scrollHeight, 96) + "px";
  });

  // expose a tiny API so any button on the page can open the assistant
  window.ProBot = { open: open, close: close, ask: function (q) { open(); send(q); } };
})();
