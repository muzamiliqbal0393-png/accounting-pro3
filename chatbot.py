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
            "Hello! I'm **Pro Bot**, the ACCOUNTING PRO assistant.\n\n"
            "Ask me about vouchers, trial balance, adjustments, closing entries, "
            "reports (PDF/Word/Excel), inventory, budgets, backup or your account."
        ),
        "thanks": (
            "Happy to help — ask anything else about ACCOUNTING PRO."
        ),
        "bye": (
            "Goodbye — the assistant stays available on every page, whenever you need it."
        ),
        "identity": (
            "I'm **Pro Bot**, a local assistant built into ACCOUNTING PRO.\n"
            "• No external AI service and no API key — answers come from the application's "
            "own knowledge base and your own books.\n"
            "• Every question and answer is stored in the database (admin panel → Chats).\n\n"
            "Ask me about any module and I'll walk you through the steps."
        ),
        "modules": (
            "ACCOUNTING PRO includes 17 modules:\n\n" + modules +
            "\n\nType the name of any module and I'll give you the steps."
        ),
        "voucher": (
            "**Posting a voucher (double entry):**\n"
            "1. Sidebar → *New Voucher*\n"
            "2. Choose the date and voucher type (Cash / Bank / Credit / Journal)\n"
            "3. Add at least two lines: debit account + amount, credit account + amount\n"
            "4. Total debit must equal total credit, otherwise the system will not post it\n"
            "5. Press **Post** — a posted voucher cannot be edited or deleted, it can only be "
            "reversed or corrected (this keeps the audit trail honest).\n\n"
            "Tip: every voucher gets its own number (JV-0001, JV-0002, …)."
        ),
        "trial_balance": (
            "**Trial balance** shows the closing balance of every account — the debit column "
            "and the credit column must match.\n"
            "• Reports → *Trial Balance* (live, built from posted entries)\n"
            "• If the totals differ, check the entry in *General Journal / Ledger*; the system "
            "never forces a figure to match.\n\n"
            "Balance sheet check: Assets = Liabilities + Equity."
        ),
        "adjustments": (
            "**Adjusting entries** (period end) — 11 types are supported: accruals, "
            "prepayments, depreciation, outstanding expenses, prepaid income, closing stock, "
            "bad debts, provision for doubtful debts, interest on capital and drawings, and more.\n\n"
            "1. *Adjusting Entries* → New adjustment\n"
            "2. Choose the type, fill in the accounts and the amount\n"
            "3. Post it → the **Adjusted Trial Balance** is produced automatically\n"
            "4. Trading A/c, P&L and the balance sheet are built from the adjusted TB."
        ),
        "closing": (
            "**Closing entries** close the revenue and expense accounts at the end of a period "
            "and move the result into capital.\n"
            "1. *Closing Entries* → **Generate**\n"
            "2. Review the entries → **Post**\n"
            "3. Then open the *Post-Closing Trial Balance* — only assets, liabilities and "
            "capital remain.\n\n"
            "If you generate the entries but never post them, the post-closing TB still shows "
            "the old result."
        ),
        "reports": (
            "**Reports** (all built live from the ledger): Trial Balance, Adjusted TB, Trading "
            "A/c, Profit & Loss, Balance Sheet, Cash Flow, Post-Closing TB and Business Analysis.\n\n"
            "Export: every report supports **PDF / Word / Excel** — the letterhead comes from "
            "your business profile. The *Export Center* also produces a complete 17-sheet Excel "
            "workbook of the whole project."
        ),
        "inventory": (
            "**Products & Inventory**:\n"
            "• *Products* → add a product (code, name, unit, sale/purchase price, opening quantity)\n"
            "• *Inventory* → stock-in and stock-out movements, every movement is recorded\n"
            "• When a purchase or sale voucher is linked to a product, stock adjusts automatically."
        ),
        "budget": (
            "**Budgets**: set the planned income and planned expenses for a period "
            "(*Budgets* → New budget). The report shows actual versus planned so you can see how "
            "close you are running to budget."
        ),
        "import": (
            "**Import**: bring opening balances or vouchers in from Excel/CSV.\n"
            "1. *Import* → upload the file\n"
            "2. Columns are mapped automatically and every row is validated in the preview\n"
            "3. Nothing is written to the database until you confirm."
        ),
        "backup": (
            "**Backup**: *Backup* → *Download backup* (the whole database). Restore works from "
            "the same screen and the file is validated first — a wrong file cannot replace your "
            "data.\n\nThe *Audit Log* records every action alongside it."
        ),
        "security": (
            "**Data security:**\n"
            "• Passwords are stored as PBKDF2-SHA256 hashes (never plain text)\n"
            "• Each business is isolated — you cannot see another business's data\n"
            "• Posted vouchers are immutable; reversals and corrections are logged in the audit log\n"
            "• Forms are CSRF-protected and sessions are secure\n"
            "• Chat transcripts are stored in the database and can be reviewed from the admin panel."
        ),
        "login": (
            "**Account:**\n"
            "• New account: *Register* (business name + email + password)\n"
            "• Login: email + password\n"
            "• Forgot your password: *Forgot Password* — a reset link is emailed (in dev mode the "
            "link is also shown on screen)\n"
            "• Want to look around first? `demo@accountingpro.local` / `Demo12345`"
        ),
        "admin": (
            "**Admin panel** lives at a separate URL: `/admin` (separate login, **same "
            "database**).\n"
            "The admin can see users, businesses, voucher counts, the live activity feed, contact "
            "messages and chat transcripts. The admin cannot change the books — monitoring is "
            "read-only.\n\nYou can also open the *Admin Dashboard* from the sidebar or the user "
            "menu inside the app."
        ),
        "pricing": (
            "**Cost:** ACCOUNTING PRO is final-year project software — there is no "
            "subscription.\n"
            "• Register and use all 17 modules, every report and PDF/Word/Excel export — free\n"
            "• If you need a plan for an institute or a deployment, send the *Contact* form\n\n"
            "The *Pricing* section of the home page says the same thing — there are no hidden "
            "charges."
        ),
        "contact": (
            "**Contact:**\n"
            "• *Contact* form on the home page — the message lands in admin panel → Messages\n"
            "• Developer: Muzamil Iqbal (final year project)\n"
            "You can also ask me here and I'll point you to the right screen."
        ),
        "error": (
            "Something not working? Check these three things first:\n"
            "1. Did the page reload while you were submitting? (expired CSRF token) — refresh the "
            "page and try again\n"
            "2. Is a period selected? (financial period in the top bar)\n"
            "3. Is the voucher balanced? (debit = credit)\n\n"
            "If it still fails, tell me the exact screen name and I'll give you the steps for that "
            "module."
        ),
        "business": (
            "**Business profile:**\n"
            "1. Register — your first business is created for you\n"
            "2. In *Business Profile* set the name, address, phone, NTN, logo, currency and "
            "accounting method — this is what appears on the letterhead\n"
            "3. Create and activate a new year/period in *Accounting Periods* "
            "(multi-year is supported)"
        ),
        "period": (
            "**Periods:** every business can hold multiple accounting periods "
            "(*Business Profile* → Accounting periods). The active period is shown in the top bar "
            "and reports follow it. To look at an older period, activate it — no data is deleted."
        ),
        "who_am_i": None,   # filled from live data, see live_answer()
    }


def _format_live(ctx: dict) -> str | None:
    """Answers that use the signed-in user's own figures."""
    if not ctx.get("business"):
        return (
            "You are not signed in yet, so I cannot read your books.\n"
            "*Login* and ask again — I can then show your own trial balance, profit and cash "
            "figures."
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
    lines.append("\nDetailed view: the *Dashboard* or *Trial Balance* screen.")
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

    # live-data questions
    if best == "who_am_i" or (best_score == 0 and re.search(r"\b(my|mera|meri)\b", raw)):
        live = _format_live(ctx)
        if live:
            return {"reply": live, "intent": "who_am_i",
                    "quick": ["Show me the reports", "What is a trial balance?",
                              "How does backup work?"]}

    if best is None:
        reply = (
            "I didn't catch that — could you say it a little differently?\n"
            "You can ask me about *vouchers*, *trial balance*, *adjustments*, *closing entries*, "
            "*reports (PDF/Word/Excel)*, *inventory*, *budgets*, *import*, *backup*, *login* or "
            "*admin panel*."
        )
        return {"reply": reply, "intent": "unknown", "quick": FALLBACK_QUICK}

    reply = kb.get(best) or kb["greeting"]

    # a couple of intent-specific live add-ons
    if best in ("trial_balance", "reports") and ctx.get("business") and ctx.get("tb"):
        tb = ctx["tb"]
        reply += (
            f"\n\n**Your books right now:** debit {_rs(tb.get('debit'))} · "
            f"credit {_rs(tb.get('credit'))} · "
            f"{'balanced ✅' if tb.get('balanced') else 'not balanced ⚠️'}"
        )

    return {"reply": reply, "intent": best, "quick": QUICK_BY_INTENT.get(best, FALLBACK_QUICK)}
