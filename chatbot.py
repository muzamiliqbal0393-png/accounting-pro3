"""
ACCOUNTING PRO — local assistant ("Pro Bot").

A self-contained answer engine: no external API, no key, no internet. It is a
small intent matcher over a hand-written knowledge base plus live look-ups in
the accounting database (trial balance, profit, cash, vouchers, modules).

`answer(text, context)` returns a dict:
    {"reply": str, "intent": str, "quick": [str, ...]}
"""
from __future__ import annotations

import re
from decimal import Decimal

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
ROMAN_URDU_MARKERS = (
    "kya", "kia", "kaise", "kesy", "kaisay", "kitna", "kitne", "kitni", "mujhe",
    "mujhay", "batao", "bataen", "bta", "hai", "hain", "nahi", "ka", "ki", "ke",
    "karo", "karein", "krna", "karna", "chahiye", "kaun", "kahan", "kab", "acha",
    "theek", "shukriya", "salam", "assalam", "bhai", "yaar", "ap", "aap", "hum",
    "mera", "meri", "mere", "apna", "apni", "ban", "banao", "kaam",
)

WORDS_RE = re.compile(r"[a-z0-9\u0600-\u06FF']+")

INTENTS = [
    # intent, [keywords / phrases]
    ("greeting", ["hello", "hi", "hey", "salam", "assalam", "aoa", "good morning",
                  "good evening", "good afternoon", "start"]),
    ("thanks", ["thanks", "thank you", "shukriya", "shukria", "thnx", "great",
                "awesome", "nice"]),
    ("bye", ["bye", "goodbye", "khuda hafiz", "allah hafiz", "see you"]),
    ("identity", ["who are you", "your name", "tum kon", "aap kon", "kaun ho",
                  "what are you", "about you", "tumhara naam"]),
    ("modules", ["module", "modules", "features", "feature", "list", "kya kya",
                 "what can you do", "capabilities", "screens", "options"]),
    ("voucher", ["voucher", "entry", "journal entry", "transaction", "post entry",
                 "naya voucher", "voucher banao", "add transaction", "double entry"]),
    ("trial_balance", ["trial balance", "tb", "trial", "balance sheet", "balance",
                       "matching", "difference", "balanced"]),
    ("adjustments", ["adjustment", "adjusting", "accrual", "depreciation",
                     "prepaid", "outstanding", "closing stock adjustment", "adj"]),
    ("closing", ["closing", "close books", "closing entries", "year end",
                 "period close", "post closing", "closing entry"]),
    ("reports", ["report", "reports", "pdf", "excel", "word", "export", "download",
                 "income statement", "profit and loss", "p&l", "cash flow",
                 "trading account"]),
    ("inventory", ["inventory", "product", "products", "stock", "item",
                   "warehouse", "goods"]),
    ("budget", ["budget", "budgets", "planning", "forecast", "planned"]),
    ("import", ["import", "csv", "excel import", "upload", "migrate", "bulk"]),
    ("backup", ["backup", "restore", "safety", "data loss", "save data",
                "download backup"]),
    ("security", ["secure", "security", "password", "safe", "privacy", "data",
                  "encrypt", "hash", "who can see", "mera data"]),
    ("login", ["login", "log in", "sign in", "signin", "account", "register",
               "sign up", "signup", "forgot password", "reset password", "demo"]),
    ("admin", ["admin", "administrator", "admin panel", "superuser", "monitor"]),
    ("pricing", ["price", "pricing", "cost", "free", "plan", "plans", "subscription",
                 "kitne paise", "fees", "charges", "buy"]),
    ("contact", ["contact", "support", "help me", "email", "phone", "reach",
                 "complaint", "message", "rabta"]),
    ("error", ["error", "problem", "issue", "not working", "kaam nahi", "masla",
               "bug", "fix", "stuck", "not showing"]),
    ("business", ["business", "profile", "company", "firm", "shop", "setup",
                  "start", "shuru", "mera business", "business banao"]),
    ("period", ["period", "financial year", "fiscal", "date range", "year",
                "multi year", "period select"]),
    ("who_am_i", ["my business", "mera business", "my profit", "mera profit",
                  "my cash", "mera cash", "my balance", "kitna profit",
                  "kitna cash", "mere books", "my books", "my trial"]),
]

FALLBACK_QUICK = ["What modules are included?", "How do I post a voucher?",
                  "How do I create a business?", "Show me the reports"]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def _is_roman_urdu(text: str) -> bool:
    words = set(WORDS_RE.findall(_norm(text)))
    hits = words & set(ROMAN_URDU_MARKERS)
    return len(hits) >= 1


def _rs(value) -> str:
    try:
        return f"Rs. {Decimal(str(value)):,.2f}"
    except Exception:
        return "Rs. 0.00"


# ---------------------------------------------------------------------------
# static knowledge base
# ---------------------------------------------------------------------------
def _kb(ctx: dict) -> dict:
    """Knowledge base, built per call so live figures can be injected."""
    modules = (
        "1. Business profile & accounting periods\n"
        "2. Chart of accounts\n"
        "3. Vouchers / double-entry transactions\n"
        "4. General journal\n"
        "5. General ledger\n"
        "6. Trial balance (+ manual TB)\n"
        "7. Adjusting entries (11 types)\n"
        "8. Adjusted trial balance\n"
        "9. Trading account\n"
        "10. Profit & loss\n"
        "11. Balance sheet\n"
        "12. Closing entries + post-closing trial balance\n"
        "13. Cash flow\n"
        "14. Business analysis (charts)\n"
        "15. Products & inventory\n"
        "16. Budgets\n"
        "17. Import / export (PDF, Word, Excel) + backup and audit log"
    )
    return {
        "greeting": (
            "Assalam-o-Alaikum! Main **Pro Bot** hoon — ACCOUNTING PRO ka assistant.\n\n"
            "Aap pooch sakte hain: vouchers, trial balance, adjustments, closing entries, "
            "reports (PDF/Word/Excel), inventory, budgets, backup ya login ke baare mein.\n\n"
            "Hello! I'm **Pro Bot**, the ACCOUNTING PRO assistant — ask me about vouchers, "
            "trial balance, reports, inventory, budgets or your account."
        ),
        "thanks": (
            "Khushi hui! Kuch aur poochna ho to main yahin hoon.\n"
            "Happy to help — ask anything else about ACCOUNTING PRO."
        ),
        "bye": (
            "Allah Hafiz! Jab bhi zaroorat ho, main is corner par mojood hoon.\n"
            "Goodbye — the assistant stays available on every page."
        ),
        "identity": (
            "Main **Pro Bot** hoon — ACCOUNTING PRO ke andar chalta hua local assistant.\n"
            "• Koi external AI service ya API key nahi — jawab isee application ke "
            "knowledge base aur aap ke apne books se aate hain.\n"
            "• Har sawal aur jawab database mein save hota hai (admin panel → Chats).\n\n"
            "I'm **Pro Bot**, a local assistant built into ACCOUNTING PRO. Answers come from "
            "the app's own knowledge base and your own books — no external AI service, and "
            "every conversation is stored for review."
        ),
        "modules": (
            "ACCOUNTING PRO mein 17 modules hain:\n\n" + modules +
            "\n\nKisi bhi module ka naam likhein, main step-by-step bata dunga."
        ),
        "voucher": (
            "**Voucher post karna (double entry):**\n"
            "1. Sidebar → *New Voucher*\n"
            "2. Date aur type chunein (Cash / Credit / Bank …)\n"
            "3. Kam az kam 2 lines: debit account + amount, credit account + amount\n"
            "4. Total debit = total credit hona chahiye, warna system post nahi karega\n"
            "5. **Post** dabaein — posted voucher edit ya delete nahi hota, sirf reverse "
            "ya correct hota hai (audit trail ke liye).\n\n"
            "Tip: har voucher ka apna number (JV-0001 …) hota hai."
        ),
        "trial_balance": (
            "**Trial balance** har account ka closing balance dikhata hai — debit column "
            "aur credit column barabar hone chahiye.\n"
            "• Reports → *Trial Balance* (live, posted entries se)\n"
            "• Agar farq aa raha hai to *General Journal / Ledger* se entry check karein; "
            "system kabhi figure ko force nahi karta.\n\n"
            "Balance sheet check: Assets = Liabilities + Equity."
        ),
        "adjustments": (
            "**Adjusting entries** (period end) — 11 types support hote hain: accruals, "
            "prepayments, depreciation, outstanding expenses, prepaid income, closing stock, "
            "bad debts, provision for doubtful debts, interest on capital/drawings waghera.\n\n"
            "1. *Adjusting Entries* → New adjustment\n"
            "2. Type chunein, accounts aur amount bharein\n"
            "3. Post karein → **Adjusted Trial Balance** automatically ban jata hai\n"
            "4. Adjusted TB se Trading A/c, P&L aur Balance Sheet nikalte hain."
        ),
        "closing": (
            "**Closing entries** period ke end par revenue/expense accounts band karke "
            "profit ko capital mein le jati hain.\n"
            "1. *Closing Entries* → **Generate**\n"
            "2. Entries review karein → **Post**\n"
            "3. Phir *Post-Closing Trial Balance* kholein — sirf assets, liabilities aur "
            "capital rehte hain.\n\n"
            "Agar aap ne generate kar diya hai magar post nahi kiya, post-closing TB "
            "purana result dega."
        ),
        "reports": (
            "**Reports** (sb ledger se live bante hain): Trial Balance, Adjusted TB, Trading "
            "A/c, Profit & Loss, Balance Sheet, Cash Flow, Post-Closing TB, Business Analysis.\n\n"
            "Export: har report ke saath **PDF / Word / Excel** — letterhead aap ke business "
            "profile se aata hai. *Export Center* se full project ki 17-sheet Excel workbook "
            "bhi milti hai."
        ),
        "inventory": (
            "**Products & Inventory**:\n"
            "• *Products* → naya product (code, name, unit, sale/purchase price, opening qty)\n"
            "• *Inventory* → stock in / stock out movements, har movement ka record\n"
            "• Product ki purchase/sale voucher se link karne par stock khud adjust hota hai."
        ),
        "budget": (
            "**Budgets**: planned income aur planned expenses ka period set karein "
            "(*Budgets* → New budget). Report mein actual vs planned comparison milta hai, "
            "tāke aap dekh sakein kitna budget pe chal rahe hain."
        ),
        "import": (
            "**Import**: Excel/CSV se opening balances ya vouchers laa sakte hain.\n"
            "1. *Import* → file upload\n"
            "2. Columns auto-map hote hain, preview mein har row validate hoti hai\n"
            "3. Confirm dabane se pehle kuch bhi database mein nahi jata."
        ),
        "backup": (
            "**Backup**: *Backup* → *Download backup* (poora database). Restore bhi wahin se "
            "hota hai aur system file validate karta hai — galat file aap ka data replace "
            "nahi karegi.\n\nIsi ke saath *Audit Log* har action ka record rakhta hai."
        ),
        "security": (
            "**Data security:**\n"
            "• Passwords PBKDF2-SHA256 hash ho kar store hote hain (plain text kabhi nahi)\n"
            "• Har business ka data alag — doosre business ka data nazar nahi aata\n"
            "• Posted voucher immutable, reverse/correct ka record audit log mein\n"
            "• Forms CSRF-protected, session secure\n"
            "• Chat transcripts bhi database mein store hote hain, admin panel se review."
        ),
        "login": (
            "**Account:**\n"
            "• Naya account: *Register* (business name + email + password)\n"
            "• Login: email + password\n"
            "• Password bhool gaye: *Forgot Password* — reset link email par jata hai "
            "(dev mode mein link screen par bhi dikhta hai)\n"
            "• Demo dekhna hai? `demo@accountingpro.local` / `Demo12345`"
        ),
        "admin": (
            "**Admin panel** app se alag URL par hai: `/admin` (alag login, magar **same "
            "database**).\n"
            "Admin dekh sakta hai: users, businesses, vouchers count, live activity feed, "
            "contact messages aur chat transcripts. Admin books ko change nahi karta — "
            "read-only monitoring.\n\nApp ke andar sidebar aur user menu se bhi "
            "*Admin Dashboard* khul jata hai."
        ),
        "pricing": (
            "**Cost:** ACCOUNTING PRO is final-year project software — koi subscription "
            "nahi.\n"
            "• Register karein → poore 17 modules, sab reports, PDF/Word/Excel export — free\n"
            "• Kisi institute/deployment ke liye plan chahiye to *Contact* form bhej dein\n\n"
            "Page par *Pricing* section mein bhi yehi likha hai — koi hidden charge nahi."
        ),
        "contact": (
            "**Contact:**\n"
            "• Home page par *Contact* form — message seedha admin panel → Messages mein "
            "aa jata hai\n"
            "• Developer: Muzamil Iqbal (final year project)\n"
            "Aap yahan bhi pooch sakte hain, main guide kar dunga."
        ),
        "error": (
            "Masla ho gaya? Ye 3 cheezein sab se pehle check karein:\n"
            "1. Form submit karte waqt page reload hua? (CSRF token expire) — page refresh "
            "kar ke dobara koshish karein\n"
            "2. Period selected hai? (top bar se financial period)\n"
            "3. Voucher balanced hai? (debit = credit)\n\n"
            "Phir bhi na ho to exact screen ka naam batayein, main us module ke steps de dunga."
        ),
        "business": (
            "**Business profile:**\n"
            "1. Register karein → pehla business khud ban jata hai\n"
            "2. *Business Profile* mein naam, address, phone, NTN, logo, currency, "
            "accounting method set karein — yehi letterhead par aata hai\n"
            "3. *Accounting Periods* se naya year/period bana kar activate karein "
            "(multi-year supported)"
        ),
        "period": (
            "**Periods:** har business ke multiple accounting periods ho sakte hain "
            "(*Business Profile* → Accounting periods). Active period top bar mein dikhta "
            "hai; reports usi period ke hote hain. Purana period dekhna ho to activate "
            "kar dein — data delete nahi hota."
        ),
        "who_am_i": None,   # filled from live data, see live_answer()
    }


def _format_live(ctx: dict) -> str | None:
    """Answers that use the signed-in user's own figures."""
    if not ctx.get("business"):
        return (
            "Abhi aap signed in nahi hain, is liye main aap ke books nahi dekh sakta.\n"
            "*Login* karein phir poochein — main aap ke trial balance, profit aur cash "
            "ke asli figures bata dunga.\n\n"
            "Sign in and ask again — I can then read your own trial balance, profit and cash."
        )
    b = ctx["business"]
    tb = ctx.get("tb") or {}
    lines = [f"**{b.get('name') or 'Your business'}**"]
    if b.get("period"):
        lines.append(f"• Active period: {b['period']}")
    if ctx.get("vouchers") is not None:
        lines.append(f"• Posted vouchers: {ctx['vouchers']}")
    if tb:
        lines.append(f"• Trial balance: debit {_rs(tb.get('debit'))} · "
                     f"credit {_rs(tb.get('credit'))} — "
                     f"{'balanced ✅' if tb.get('balanced') else 'not balanced ⚠️'}")
    if ctx.get("net_profit") is not None:
        lines.append(f"• Profit & loss result: {_rs(ctx['net_profit'])}")
    if ctx.get("cash") is not None:
        lines.append(f"• Cash in hand + bank: {_rs(ctx['cash'])}")
    lines.append("\nDetailed view: *Dashboard* ya *Trial Balance* screen.")
    return "\n".join(lines)


QUICK_BY_INTENT = {
    "modules": ["How do I post a voucher?", "How do closing entries work?", "Show me the reports"],
    "voucher": ["What is a trial balance?", "How do adjustments work?", "Export to Excel"],
    "trial_balance": ["Why is my trial balance not matching?", "Show me the reports", "How do I close the period?"],
    "adjustments": ["What are closing entries?", "Show me the reports", "How do I add a product?"],
    "closing": ["What is post-closing trial balance?", "Show me the reports", "Who can see my data?"],
    "reports": ["Export to PDF/Word/Excel", "What modules are included?", "How does backup work?"],
    "inventory": ["How do budgets work?", "How do I import Excel?", "Show me the reports"],
    "pricing": ["How do I create an account?", "What modules are included?", "How do I contact support?"],
    "login": ["I forgot my password", "Is my data secure?", "What modules are included?"],
    "security": ["How does backup work?", "Who can see my data?", "How do I contact support?"],
    "admin": ["What can the admin see?", "Who can see my data?", "How do I contact support?"],
}


# ---------------------------------------------------------------------------
# public entry point
# ---------------------------------------------------------------------------
def answer(text: str, ctx: dict | None = None) -> dict:
    ctx = ctx or {}
    kb = _kb(ctx)
    raw = _norm(text)

    if not raw:
        return {"reply": kb["greeting"], "intent": "greeting", "quick": FALLBACK_QUICK}

    # score intents by phrase hits
    best, best_score = None, 0
    for intent, keys in INTENTS:
        score = 0
        for k in keys:
            if " " in k:
                if k in raw:
                    score += 3
            elif re.search(rf"\b{re.escape(k)}\b", raw):
                score += 1
        if score > best_score:
            best, best_score = intent, score

    roman = _is_roman_urdu(text)

    # live-data questions
    if best == "who_am_i" or (best_score == 0 and re.search(r"\b(my|mera|meri)\b", raw)):
        live = _format_live(ctx)
        if live:
            return {"reply": live, "intent": "who_am_i",
                    "quick": ["Show me the reports", "What is a trial balance?",
                              "How does backup work?"]}

    if best is None:
        reply = (
            "Main samajh nahi paaya — thora saaf likhein?\n"
            "Aap in cheezon ke baare mein pooch sakte hain: *vouchers*, *trial balance*, "
            "*adjustments*, *closing entries*, *reports (PDF/Word/Excel)*, *inventory*, "
            "*budgets*, *import*, *backup*, *login* ya *admin panel*.\n\n"
            "I didn't catch that — ask me about vouchers, trial balance, reports, inventory, "
            "budgets, backup or your account."
        )
        return {"reply": reply, "intent": "unknown", "quick": FALLBACK_QUICK}

    reply = kb.get(best) or kb["greeting"]

    # a couple of intent-specific live add-ons
    if best in ("trial_balance", "reports") and ctx.get("business") and ctx.get("tb"):
        tb = ctx["tb"]
        reply += (
            f"\n\n**Aap ke books abhi:** debit {_rs(tb.get('debit'))} · "
            f"credit {_rs(tb.get('credit'))} · "
            f"{'balanced ✅' if tb.get('balanced') else 'not balanced ⚠️'}"
        )

    if roman and best in ("greeting",):
        reply = kb["greeting"].split("\n\nHello!")[0]

    return {"reply": reply, "intent": best, "quick": QUICK_BY_INTENT.get(best, FALLBACK_QUICK)}
