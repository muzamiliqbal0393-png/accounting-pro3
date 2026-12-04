"""Full front-end / back-end sweep for ACCOUNTING PRO (run locally)."""
import sys
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:5003"
EMAIL, PASSWORD = "ahmed@accountingpro.local", "Demo12345"
ADMIN = "/admin-portal-7h2k"
fails = []

with sync_playwright() as p:
    browser = p.chromium.launch()
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    errors, bad = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("response", lambda r: bad.append((r.status, r.url)) if r.status >= 500 else None)

    # ---------- anonymous ----------
    for path in ("/", "/login", "/register", "/forgot-password", "/pricing", "/terms",
                 "/privacy", "/robots.txt", "/dashboard", "/admin", "/admin/login"):
        r = page.goto(BASE + path, wait_until="domcontentloaded")
        code = r.status if r else 0
        expected_404 = path.startswith("/admin")
        ok = (code == 404) if expected_404 else (code < 400 or code in (401, 403, 404))
        print(f"anon {path:26s} {code} {'ok' if ok else 'FAIL'}")
        if not ok:
            fails.append(("anon", path, code))

    # ---------- sign in ----------
    page.goto(BASE + "/login", wait_until="networkidle")
    page.fill('input[name="email"]', EMAIL)
    page.fill('input[name="password"]', PASSWORD)
    page.click('button[type="submit"]')
    page.wait_for_url("**/dashboard", timeout=20000)
    print("login ok ->", page.url.replace(BASE, ""))

    pages = ["/dashboard", "/accounts", "/transactions", "/transactions/new", "/journal",
             "/adjustments", "/products", "/inventory", "/budgets", "/business", "/ledger",
             "/trial-balance", "/adjusted-trial-balance", "/trading-account", "/profit-loss",
             "/balance-sheet", "/closing-entries", "/post-closing-trial-balance",
             "/cash-flow", "/analysis", "/settings", "/export", "/import", "/audit-log",
             "/backup", "/trial-balance/manual", "/adjustments/new", "/search?q=JV"]
    for path in pages:
        r = page.goto(BASE + path, wait_until="domcontentloaded")
        page.wait_for_timeout(220)
        code = r.status if r else 0
        title_ok = bool(page.title())
        print(f"app  {path:32s} {code} {'ok' if code < 400 and title_ok else 'FAIL'}")
        if code >= 400 or not title_ok:
            fails.append(("app", path, code))

    # ---------- export downloads ----------
    for path in ("/export/pdf/trial_balance", "/export/word/full_project",
                 "/export/excel/full_project"):
        resp = ctx.request.get(BASE + path, timeout=120000)
        print(f"export {path:34s} {resp.status} {len(resp.body())} bytes")
        if resp.status != 200 or len(resp.body()) < 1000:
            fails.append(("export", path, resp.status))

    # ---------- assistant in three languages ----------
    page.goto(BASE + "/dashboard", wait_until="networkidle")
    page.click(".pb-launcher")
    page.wait_for_timeout(400)
    for question, expect in (("mera profit kitna hai", "Al-Noor"),
                             ("ٹرائل بیلنس کیا ہے؟", "ٹرائل"),
                             ("depreciation kaise lagate hain", "Depreciation")):
        page.fill(".pb-form textarea", question)
        page.click(".pb-send")
        page.wait_for_timeout(1800)
        last = page.locator(".pb-msg.is-bot").last.inner_text()
        print(f"chat {question[:32]:34s} -> {last[:60]!r}")
        if expect not in last:
            fails.append(("chat", question, last[:80]))
    page.screenshot(path="/tmp/sweep-chat.png")

    # ---------- admin area ----------
    actx = browser.new_context(viewport={"width": 1440, "height": 900})
    ap = actx.new_page()
    ap.on("pageerror", lambda e: errors.append(str(e)))
    ap.goto(BASE + ADMIN + "/login", wait_until="networkidle")
    ap.fill('input[name="email"]', "admin@accountingpro.local")
    ap.fill('input[name="password"]', "Admin@12345")
    ap.click('button[type="submit"]')
    ap.wait_for_timeout(2500)
    print("admin signed in ->", ap.url.replace(BASE, ""))
    if ADMIN not in ap.url or "/login" in ap.url:
        fails.append(("admin", "login", ap.url))
    for path in ("", "/users", "/businesses", "/chats", "/messages", "/activity",
                 "/reports"):
        r = ap.goto(BASE + ADMIN + path, wait_until="domcontentloaded")
        code = r.status if r else 0
        print(f"admin {ADMIN + path:26s} {code}")
        if code >= 400:
            fails.append(("admin", path, code))
    ap.screenshot(path="/tmp/sweep-admin.png")
    robots = ap.request.get(BASE + ADMIN, timeout=30000).headers
    print("X-Robots-Tag:", robots.get("x-robots-tag"))

    print("\nJS errors:", errors[:5] or "none")
    print("5xx responses:", bad[:5] or "none")
    print("FAILURES:", fails or "none")
    browser.close()

sys.exit(1 if fails or errors else 0)
