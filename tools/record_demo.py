"""ACCOUNTING PRO walkthrough v5 — no credentials on screen.

The session is created *before* the recorder starts, so the login form (and any
typed password) never appears in the video.
"""
import time
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:5003"
OUT = "/tmp/rec"
EMAIL = "ahmed@accountingpro.local"
PASSWORD = "Demo12345"

CAPTION_JS = """
(args) => {
  const {step, title, sub} = args;
  let wrap = document.getElementById('__cap');
  if (!wrap) {
    wrap = document.createElement('div');
    wrap.id = '__cap';
    wrap.style.cssText = `
      position: fixed; left: 24px; bottom: 24px; z-index: 2147483647;
      display: flex; align-items: center; gap: 14px;
      padding: 14px 20px 14px 16px; border-radius: 16px;
      background: linear-gradient(120deg, rgba(10,20,44,.96), rgba(60,36,120,.96));
      border: 1px solid rgba(168,85,247,.45);
      box-shadow: 0 22px 48px -22px rgba(4,10,28,.9);
      font-family: Inter, system-ui, -apple-system, 'Segoe UI', sans-serif;
      max-width: min(760px, 78vw); pointer-events: none;
      opacity: 0; transform: translateY(14px);
      transition: opacity .35s ease, transform .35s ease;`;
    wrap.innerHTML = `
      <div id="__capstep" style="
        min-width: 52px; height: 52px; border-radius: 14px; display: grid; place-items: center;
        background: linear-gradient(135deg,#2457d6,#a855f7); color:#fff;
        font-size: 12px; font-weight: 800; line-height: 1.1; text-align: center;
        letter-spacing: .04em; box-shadow: 0 12px 22px -14px rgba(124,92,255,.95);"></div>
      <div style="min-width:0">
        <div id="__captitle" style="color:#fff; font-size:16px; font-weight:750; letter-spacing:-.01em;"></div>
        <div id="__capsub" style="color:#c2cce6; font-size:12.5px; margin-top:2px;"></div>
      </div>`;
    document.body.appendChild(wrap);
    requestAnimationFrame(() => { wrap.style.opacity = '1'; wrap.style.transform = 'none'; });
  }
  wrap.style.opacity = '1'; wrap.style.transform = 'none';
  document.getElementById('__capstep').textContent = step;
  document.getElementById('__captitle').textContent = title;
  document.getElementById('__capsub').textContent = sub || '';
  if (!document.getElementById('__cursor')) {
    const c = document.createElement('div');
    c.id = '__cursor';
    c.style.cssText = `position: fixed; z-index: 2147483647; left: 50%; top: 50%;
      width: 18px; height: 18px; margin: -9px 0 0 -9px; border-radius: 50%;
      background: radial-gradient(circle at 35% 30%, #fff, #a855f7 70%);
      box-shadow: 0 0 0 6px rgba(168,85,247,.22), 0 6px 14px rgba(10,20,44,.5);
      transition: left .28s ease, top .28s ease; pointer-events: none;`;
    document.body.appendChild(c);
  }
}
"""

RIPPLE_JS = """
() => {
  const c = document.createElement('div');
  c.style.cssText = `position: fixed; z-index: 2147483646; width: 26px; height: 26px;
    border-radius: 50%; border: 3px solid rgba(168,85,247,.85); pointer-events: none;
    left: var(--cx, 50%); top: var(--cy, 50%); opacity: .9; transform: scale(.6);
    transition: transform .45s ease, opacity .45s ease;`;
  const cur = document.getElementById('__cursor');
  if (cur) { c.style.left = cur.style.left; c.style.top = cur.style.top; }
  document.body.appendChild(c);
  requestAnimationFrame(() => { c.style.transform = 'scale(2.4)'; c.style.opacity = '0'; });
  setTimeout(() => c.remove(), 600);
}
"""


def caption(pg, step, title, sub=""):
    pg.evaluate(CAPTION_JS, {"step": step, "title": title, "sub": sub})


def move_to(pg, selector, pause=0.45):
    box = pg.locator(selector).first.bounding_box()
    if not box:
        return
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    pg.evaluate("([x,y]) => { const c = document.getElementById('__cursor');"
                " if (c) { c.style.left = x + 'px'; c.style.top = y + 'px'; } }", [x, y])
    time.sleep(pause)


def click(pg, selector, pause=0.5):
    move_to(pg, selector, 0.4)
    pg.evaluate(RIPPLE_JS)
    time.sleep(0.12)
    pg.locator(selector).first.click()
    time.sleep(pause)


def go(pg, path, wait="networkidle"):
    pg.goto(BASE + path, wait_until=wait)
    time.sleep(0.6)


with sync_playwright() as p:
    browser = p.chromium.launch()

    # ---------- 1. sign in silently (this context is NOT recorded) ----------
    setup = browser.new_context(viewport={"width": 1366, "height": 768})
    sp = setup.new_page()
    sp.goto(BASE + "/login", wait_until="networkidle")
    sp.fill('input[name="email"]', EMAIL)
    sp.fill('input[name="password"]', PASSWORD)
    sp.click('button[type="submit"]')
    sp.wait_for_url("**/dashboard", timeout=20000)
    state = setup.storage_state()
    setup.close()

    # ---------- 2. record the tour with that session ----------
    ctx = browser.new_context(viewport={"width": 1366, "height": 768},
                              record_video_dir=OUT,
                              record_video_size={"width": 1366, "height": 768},
                              storage_state=state)
    pg = ctx.new_page()

    # ---- home page
    pg.goto(BASE + "/", wait_until="networkidle")
    time.sleep(1.0)
    caption(pg, "01", "ACCOUNTING PRO", "Complete computerized accounting & business management system")
    time.sleep(2.8)
    pg.mouse.wheel(0, 640)
    time.sleep(2.2)
    caption(pg, "01", "Everything in one platform", "17 modules · 9 financial reports · PDF, Word and Excel")
    time.sleep(2.0)

    # ---- dashboard (new design)
    go(pg, "/dashboard")
    caption(pg, "02", "Dashboard", "Live totals — every figure comes from posted vouchers")
    time.sleep(2.6)
    pg.mouse.wheel(0, 420)
    time.sleep(2.0)
    pg.mouse.wheel(0, -420)
    time.sleep(0.8)

    # ---- business profile + logo
    go(pg, "/business")
    caption(pg, "03", "Business profile", "Name, logo, currency and periods — the printed letterhead")
    time.sleep(2.8)

    # ---- vouchers
    go(pg, "/transactions")
    caption(pg, "04", "Vouchers", "Double entry: debit must equal credit before posting")
    time.sleep(2.4)
    pg.mouse.wheel(0, 360)
    time.sleep(1.6)

    go(pg, "/transactions/new")
    caption(pg, "05", "New voucher", "Pick accounts, enter amounts, watch the totals balance")
    time.sleep(2.8)

    # ---- reports
    go(pg, "/trial-balance")
    caption(pg, "06", "Trial balance", "Built strictly from posted entries — nothing is forced")
    time.sleep(2.8)

    go(pg, "/profit-loss")
    caption(pg, "07", "Profit & Loss", "Gross profit to net profit, line by line")
    time.sleep(2.6)

    go(pg, "/balance-sheet")
    caption(pg, "07", "Balance sheet", "Assets = Liabilities + Equity, always")
    time.sleep(2.6)

    go(pg, "/export")
    caption(pg, "08", "Export", "Letterhead PDF, editable Word, 17-sheet Excel workbook")
    time.sleep(2.4)

    # ---- Pro Bot
    go(pg, "/")
    caption(pg, "09", "Pro Bot assistant", "Ask anything — it answers from your own books")
    click(pg, ".pb-launcher", 0.9)
    pg.locator(".pb-form textarea").click()
    pg.locator(".pb-form textarea").type("How do I post a voucher?", delay=40)
    time.sleep(0.4)
    click(pg, ".pb-send", 2.6)
    time.sleep(2.0)

    # ---- end card
    caption(pg, "10", "Try it yourself", "accounting-pro3.vercel.app — free account, all 17 modules")
    time.sleep(3.0)

    video = pg.video
    ctx.close()
    browser.close()
    print("raw video:", video.path() if video else None)
