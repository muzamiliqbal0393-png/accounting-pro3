"""
ACCOUNTING PRO — local assistant ("Pro Bot"), version 2.

A self-contained answer engine: no external API, no key, no internet.

What it does
------------
* Understands English, Urdu (اردو script) and Roman Urdu/Hindi — and replies in
  the same language the question was asked in.
* Holds a written knowledge base for every module of the application (vouchers,
  journal, ledger, trial balance, adjustments, closing, the reports, inventory,
  budgets, import/export, backup, security, pricing, ...).
* Answers live questions from the caller's own books: business profile, period,
  income statement, balance sheet totals, cash, receivables, payables, products,
  voucher counts, last voucher, trial-balance status.

`answer(text, context)` returns a dict:
    {"reply": str, "intent": str, "quick": [str, ...], "lang": str}
"""
from __future__ import annotations

import re
from decimal import Decimal

# ---------------------------------------------------------------------------
# languages
# ---------------------------------------------------------------------------
EN, UR, ROMAN = "en", "ur", "roman"
LANG_ORDER = (EN, UR, ROMAN)

URDU_SCRIPT = re.compile(r"[\u0600-\u06FF]")
DEVANAGARI = re.compile(r"[\u0900-\u097F]")

ROMAN_URDU_MARKERS = {
    "kya", "kia", "kaise", "kesy", "kaisay", "kaisai", "kitna", "kitne", "kitni",
    "mujhe", "mujhay", "muje", "batao", "bataen", "bta", "bata", "hai", "hain",
    "nahi", "nhi", "ka", "ki", "ke", "karo", "karein", "krna", "karna", "kro",
    "chahiye", "chahye", "kaun", "kon", "kahan", "kab", "acha", "achha",
    "theek", "thik", "shukriya", "salam", "assalam", "bhai", "yaar", "ap", "aap",
    "hum", "mera", "meri", "mere", "apna", "apni", "ban", "banao", "kaam", "banau",
    "karun", "karu", "karain", "dijiye", "dijye", "samjhao", "samjha", "krdo",
    "hoga", "hogi", "hu", "hoon", "hun", "raha", "rahi", "sakta", "sakti",
    "matlab", "farq", "wala", "wali", "bhi", "sirf", "zyada", "kam", "paisa",
    "paisay", "pese", "rupay", "rupees", "haan", "han", "ji",
}

WORDS_RE = re.compile(r"[a-z0-9\u0600-\u06FF\u0900-\u097F']+")


def detect_language(text: str) -> str:
    """Which language did the user write in?"""
    raw = text or ""
    if URDU_SCRIPT.search(raw):
        return UR
    if DEVANAGARI.search(raw):
        return ROMAN          # answered in Roman Hindi/Urdu, the closest script
    words = set(WORDS_RE.findall(raw.lower()))
    if len(words & ROMAN_URDU_MARKERS) >= 1:
        return ROMAN
    return EN


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def _rs(value) -> str:
    try:
        return f"Rs. {Decimal(str(value)):,.2f}"
    except Exception:
        return "Rs. 0.00"


def _rs0(value) -> str:
    try:
        return f"Rs. {Decimal(str(value)):,.0f}"
    except Exception:
        return "Rs. 0"


def _pct(part, whole) -> str:
    try:
        whole = Decimal(str(whole))
        if not whole:
            return "0.0%"
        return f"{(Decimal(str(part)) / whole * 100):.1f}%"
    except Exception:
        return "0.0%"


# ---------------------------------------------------------------------------
# intents
# ---------------------------------------------------------------------------
INTENTS = [
    ("greeting", ["hello", "hi", "hey", "salam", "assalam", "aoa", "good morning",
                  "good evening", "good afternoon", "start",
                  "ہیلو", "سلام", "السلام علیکم"]),
    ("thanks", ["thanks", "thank you", "shukriya", "shukria", "thnx", "shukran",
                "شکریہ", "بہت شکریہ"]),
    ("bye", ["bye", "goodbye", "khuda hafiz", "allah hafiz", "see you",
             "خدا حافظ", "اللہ حافظ"]),
    ("language", ["language", "languages", "which language", "urdu", "hindi",
                  "english me", "roman urdu", "zubaan", "اردو میں", "زبان",
                  "کون سی زبان", "کس زبان"]),
    ("identity", ["who are you", "your name", "tum kon", "aap kon", "kaun ho",
                  "what are you", "about you", "tumhara naam", "tum kaun",
                  "تم کون", "آپ کون"]),
    ("help", ["help", "what can you do", "capabilities", "madad", "guide me",
              "مدد", "کیا کر سکتے"]),
    ("modules", ["module", "modules", "features", "feature", "list", "kya kya",
                 "screens", "options", "ماڈیول", "فیچر"]),
    ("voucher", ["voucher", "entry", "journal entry", "transaction", "post entry",
                 "naya voucher", "voucher banao", "add transaction", "double entry",
                 "واؤچر", "اندراج", "ٹرانزیکشن"]),
    ("journal", ["general journal", "journal book", "جرنل"]),
    ("ledger", ["ledger", "khatta", "account statement", "لیجر", "کھاتہ"]),
    ("trial_balance", ["trial balance", "tb", "trial", "matching", "difference",
                       "balanced", "ٹرائل بیلنس"]),
    ("adjustments", ["adjustment", "adjusting", "accrual", "prepaid", "adj",
                     "ایڈجسٹمنٹ"]),
    ("closing", ["closing", "close books", "closing entries", "year end",
                 "period close", "post closing", "closing entry",
                 "کلوزنگ", "بندش"]),
    ("trading_account", ["trading account", "trading a/c", "trading",
                         "ٹریڈنگ اکاؤنٹ"]),
    ("profit_loss", ["profit and loss", "p&l", "pnl", "income statement",
                     "profit loss", "نفع نقصان"]),
    ("balance_sheet", ["balance sheet", "statement of financial position",
                       "بیلنس شیٹ"]),
    ("cash_flow", ["cash flow", "cashflow", "cash statement", "کیش فلو"]),
    ("analysis", ["analysis", "business analysis", "charts", "ratio", "ratios",
                  "تجزیہ"]),
    ("reports", ["report", "reports", "pdf", "excel", "word", "export", "download",
                 "print", "letterhead", "رپورٹ", "ایکسپورٹ"]),
    ("inventory", ["inventory", "product", "products", "stock", "item", "warehouse",
                   "goods", "اسٹاک", "پروڈکٹ"]),
    ("budget", ["budget", "budgets", "planning", "forecast", "planned",
                "بجٹ"]),
    ("import", ["import", "csv", "excel import", "upload", "migrate", "bulk",
                "امپورٹ"]),
    ("backup", ["backup", "restore", "data loss", "save data", "download backup",
                "بیک اپ"]),
    ("audit", ["audit", "audit log", "activity log", "history", "who changed",
               "آڈٹ"]),
    ("security", ["secure", "security", "password", "safe", "privacy",
                  "encrypt", "hash", "who can see", "mera data", "data safe",
                  "سیکیورٹی", "محفوظ"]),
    ("login", ["login", "log in", "sign in", "signin", "register", "sign up",
               "signup", "forgot password", "reset password", "account banao",
               "لاگ ان", "رجسٹر"]),
    ("admin", ["admin", "administrator", "admin panel", "superuser", "monitor",
               "ایڈمن"]),
    ("pricing", ["price", "pricing", "cost", "free", "plan", "plans", "subscription",
                 "kitne paise", "fees", "charges", "buy", "قیمت", "فیس"]),
    ("contact", ["contact", "support", "help me", "email", "phone", "reach",
                 "complaint", "message", "rabta", "رابطہ"]),
    ("error", ["error", "problem", "issue", "not working", "kaam nahi", "masla",
               "bug", "fix", "stuck", "not showing", "غلطی", "مسئلہ"]),
    ("business_setup", ["business", "profile", "company", "firm", "shop", "setup",
                        "mera business", "business banao", "business kaise",
                        "کاروبار", "پروفائل"]),
    ("period", ["period", "financial year", "fiscal", "date range", "multi year",
                "period select", "accounting period", "مدت", "سال"]),
    ("debit_credit", ["debit", "credit", "dr", "cr", "what is debit",
                      "ڈیبٹ", "کریڈٹ"]),
    ("accrual", ["accrual", "cash basis", "accrual basis", "matching principle",
                 "اکروال"]),
    ("depreciation", ["depreciation", "depreciate", "written down", "ڈیپریشن"]),
    ("capital", ["capital", "drawings", "owner equity", "equity",
                 "کیپٹل", "سرمایہ"]),
    ("tax", ["tax", "gst", "sales tax", "income tax", "ntn", "ٹیکس"]),
    ("payroll", ["payroll", "salary", "salaries", "wages", "salary voucher",
                 "salaries ka voucher", "salary ka voucher", "salary entry",
                 "تنخواہ", "تنخواہوں"]),
    ("multi_year", ["multi year", "next year", "new year", "carry forward",
                    "opening balance", "نیا سال"]),
]

FALLBACK_QUICK = {
    EN: ["What modules are included?", "How do I post a voucher?",
         "Show me my business figures", "How do I export to Excel?"],
    UR: ["کتنے ماڈیول ہیں؟", "واؤچر کیسے پوسٹ کروں؟",
         "میرے کاروبار کے اعداد دکھائیں", "ایکسل میں ایکسپورٹ کیسے کروں؟"],
    ROMAN: ["Kitne modules hain?", "Voucher kaise post karun?",
            "Mere business ke figures batao", "Excel me export kaise karun?"],
}


# ---------------------------------------------------------------------------
# knowledge base — (english, urdu, roman urdu)
# ---------------------------------------------------------------------------
def _modules_block() -> str:
    return (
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


def _kb(ctx: dict) -> dict:
    modules = _modules_block()
    return {
        "greeting": (
            "Hello! I'm **Pro Bot**, the ACCOUNTING PRO assistant.\n\n"
            "Ask me about vouchers, trial balance, adjustments, closing entries, "
            "reports (PDF/Word/Excel), inventory, budgets, backup — or ask for your "
            "own figures and I'll read them from your books.\n\n"
            "I understand English, اردو and Roman Urdu — you can write in any of them.",
            "السلام علیکم! میں **Pro Bot** ہوں، ACCOUNTING PRO کا اسسٹنٹ۔\n\n"
            "آپ واؤچر، ٹرائل بیلنس، ایڈجسٹمنٹ، کلوزنگ انٹریز، رپورٹس "
            "(PDF/Word/Excel)، انوینٹری، بجٹ یا بیک اپ کے بارے میں پوچھ سکتے ہیں — "
            "یا اپنے کاروبار کے اعداد پوچھیں، میں آپ کی کتابوں سے پڑھ کر بتاؤں گا۔\n\n"
            "میں انگریزی، اردو اور رومن اردو تینوں سمجھتا ہوں — جس زبان میں لکھیں، "
            "اسی میں جواب دوں گا۔",
            "Assalam o Alaikum! Main **Pro Bot** hoon, ACCOUNTING PRO ka assistant.\n\n"
            "Voucher, trial balance, adjustments, closing entries, reports "
            "(PDF/Word/Excel), inventory, budget ya backup ke bare me pooch lein — "
            "ya apne business ke figures poochein, main aap ki books se parh kar "
            "bataunga.\n\n"
            "English, اردو aur Roman Urdu teeno samajhta hoon — jis zubaan me "
            "likhein, usi me jawab dunga.",
        ),
        "thanks": (
            "Happy to help — ask anything else about ACCOUNTING PRO.",
            "خوشی ہوئی مدد کر کے — ACCOUNTING PRO کے بارے میں کچھ بھی پوچھ لیں۔",
            "Khushi hui madad kar ke — ACCOUNTING PRO ke bare me kuch bhi pooch lein.",
        ),
        "bye": (
            "Goodbye — the assistant stays available on every page, whenever you need it.",
            "خدا حافظ — اسسٹنٹ ہر صفحے پر موجود رہتا ہے، جب بھی ضرورت ہو پوچھ لیں۔",
            "Khuda hafiz — assistant har page par mojood rehta hai, jab bhi zaroorat ho "
            "pooch lein.",
        ),
        "language": (
            "I answer in the language you write in:\n"
            "• **English** — plain English questions\n"
            "• **اردو** — if you write in Urdu script\n"
            "• **Roman Urdu / Roman Hindi** — “voucher kaise post karun?”\n\n"
            "Numbers, screen names and report names stay in their original form so you "
            "can find them in the app.",
            "میں اسی زبان میں جواب دیتا ہوں جس میں آپ لکھتے ہیں:\n"
            "• **انگریزی** — انگریزی سوالات\n"
            "• **اردو** — اردو رسم الخط میں لکھیں\n"
            "• **رومن اردو** — “voucher kaise post karun?”\n\n"
            "اعداد، اسکرینوں اور رپورٹس کے نام اصل شکل میں رہتے ہیں تاکہ آپ انہیں "
            "ایپ میں آسانی سے ڈھونڈ سکیں۔",
            "Main usi zubaan me jawab deta hoon jis me aap likhte hain:\n"
            "• **English** — English sawal\n"
            "• **اردو** — Urdu script me likhein\n"
            "• **Roman Urdu** — “voucher kaise post karun?”\n\n"
            "Numbers, screen names aur report names apni asal shakal me rehte hain "
            "taake app me asani se mil jayein.",
        ),
        "identity": (
            "I'm **Pro Bot**, a local assistant built into ACCOUNTING PRO.\n"
            "• No external AI service and no API key — answers come from the "
            "application's own knowledge base and your own books\n"
            "• Every question and answer is stored in the database (admin panel → Chats)\n"
            "• I answer in English, اردو and Roman Urdu\n\n"
            "Ask me about any module and I'll walk you through the steps.",
            "میں **Pro Bot** ہوں، ACCOUNTING PRO میں شامل ایک لوکل اسسٹنٹ۔\n"
            "• کوئی بیرونی AI سروس یا API کی نہیں — جوابات ایپلیکیشن کے علم اور آپ کی "
            "اپنی کتابوں سے آتے ہیں\n"
            "• ہر سوال اور جواب ڈیٹا بیس میں محفوظ ہوتا ہے (ایڈمن پینل → چیٹس)\n"
            "• میں انگریزی، اردو اور رومن اردو میں جواب دیتا ہوں\n\n"
            "کسی بھی ماڈیول کا نام لیں، میں قدم بہ قدم بتاؤں گا۔",
            "Main **Pro Bot** hoon, ACCOUNTING PRO me shamil ek local assistant.\n"
            "• Koi bahar ki AI service ya API key nahi — jawab app ke apne knowledge "
            "aur aap ki books se aate hain\n"
            "• Har sawal aur jawab database me save hota hai (admin panel → Chats)\n"
            "• Main English, اردو aur Roman Urdu me jawab deta hoon\n\n"
            "Kisi bhi module ka naam lein, main step by step bataunga.",
        ),
        "help": (
            "You can ask me for:\n"
            "• **How-to** for all 17 modules (vouchers, ledger, trial balance, "
            "adjustments, closing, reports, inventory, budgets, import/export, backup)\n"
            "• **Your own figures** — profit, cash, receivables, payables, assets, "
            "top products, voucher counts, trial-balance status\n"
            "• **Concepts** — debit/credit, accrual vs cash, depreciation, capital "
            "and drawings, tax, payroll\n"
            "• **Account help** — login, registration, password reset, security, pricing\n\n"
            "Write in English, اردو or Roman Urdu.",
            "آپ مجھ سے پوچھ سکتے ہیں:\n"
            "• **تمام 17 ماڈیولز** کے طریقے (واؤچر، لیجر، ٹرائل بیلنس، ایڈجسٹمنٹ، "
            "کلوزنگ، رپورٹس، انوینٹری، بجٹ، امپورٹ/ایکسپورٹ، بیک اپ)\n"
            "• **آپ کے اپنے اعداد** — نفع، نقدی، وصولیاں، ادائیگیاں، اثاثے، "
            "بہترین پروڈکٹس، واؤچرز کی تعداد\n"
            "• **بنیادی باتیں** — ڈیبٹ/کریڈٹ، اکروال اور کیش، ڈیپریشن، کیپٹل اور "
            "ڈرائنگز، ٹیکس، تنخواہ\n"
            "• **اکاؤنٹ کے مسائل** — لاگ ان، رجسٹریشن، پاس ورڈ، سیکیورٹی، قیمت\n\n"
            "انگریزی، اردو یا رومن اردو میں لکھیں۔",
            "Aap mujh se pooch sakte hain:\n"
            "• **Tamam 17 modules** ke tareeqay (voucher, ledger, trial balance, "
            "adjustments, closing, reports, inventory, budget, import/export, backup)\n"
            "• **Aap ke apne figures** — profit, cash, receivables, payables, assets, "
            "top products, kitne vouchers, trial balance theek hai ya nahi\n"
            "• **Basic baatein** — debit/credit, accrual aur cash, depreciation, "
            "capital aur drawings, tax, salary\n"
            "• **Account ke masail** — login, register, password, security, price\n\n"
            "English, اردو ya Roman Urdu me likhein.",
        ),
        "modules": (
            "ACCOUNTING PRO includes 17 modules:\n\n" + modules +
            "\n\nType the name of any module and I'll give you the steps.",
            "ACCOUNTING PRO میں 17 ماڈیولز ہیں:\n\n" + modules +
            "\n\nکسی بھی ماڈیول کا نام لکھیں، میں اس کے قدم بتا دوں گا۔",
            "ACCOUNTING PRO me 17 modules hain:\n\n" + modules +
            "\n\nKisi bhi module ka naam likhein, main us ke steps bata dunga.",
        ),
        "voucher": (
            "**Posting a voucher (double entry):**\n"
            "1. Sidebar → *New Voucher*\n"
            "2. Choose the date and voucher type (Cash / Bank / Credit / Journal)\n"
            "3. Add at least two lines: debit account + amount, credit account + amount\n"
            "4. Total debit must equal total credit, otherwise the system will not post it\n"
            "5. Press **Post** — a posted voucher cannot be edited or deleted, it can "
            "only be reversed or corrected (that keeps the audit trail honest)\n\n"
            "Every voucher gets its own number (JV-0001, JV-0002, …).",
            "**واؤچر پوسٹ کرنا (ڈبل انٹری):**\n"
            "1. سائیڈبار → *New Voucher*\n"
            "2. تاریخ اور واؤچر کی قسم منتخب کریں (Cash / Bank / Credit / Journal)\n"
            "3. کم از کم دو لائنیں: ڈیبٹ اکاؤنٹ + رقم، کریڈٹ اکاؤنٹ + رقم\n"
            "4. کل ڈیبٹ اور کل کریڈٹ برابر ہونا ضروری ہے، ورنہ سسٹم پوسٹ نہیں کرے گا\n"
            "5. **Post** دبائیں — پوسٹ شدہ واؤچر تبدیل یا ڈیلیٹ نہیں ہوتا، صرف ریورس "
            "یا تصحیح ہو سکتی ہے (اسی سے آڈٹ ٹریل سچا رہتا ہے)\n\n"
            "ہر واؤچر کا اپنا نمبر ہوتا ہے (JV-0001, JV-0002, …)۔",
            "**Voucher Post karna (double entry):**\n"
            "1. Sidebar → *New Voucher*\n"
            "2. Date aur voucher type chunein (Cash / Bank / Credit / Journal)\n"
            "3. Kam az kam do lines: debit account + amount, credit account + amount\n"
            "4. Total debit aur total credit barabar hona lazmi hai, warna system "
            "Post nahi karega\n"
            "5. **Post** dabaein — posted voucher edit ya delete nahi hota, sirf "
            "reverse ya correct ho sakta hai (isi se audit trail sahi rehta hai)\n\n"
            "Har voucher ka apna number hota hai (JV-0001, JV-0002, …).",
        ),
        "journal": (
            "**General journal** is the diary of the business — every voucher in "
            "date order with its debit and credit lines.\n"
            "• Sidebar → *General Journal*\n"
            "• Filter by date; open a voucher to see both sides\n"
            "• Nothing is typed here directly: entries arrive from vouchers, "
            "adjustments and closing entries, so the journal always matches the ledger.",
            "**جنرل جرنل** کاروبار کی ڈائری ہے — تاریخ کے حساب سے ہر واؤچر اپنی "
            "ڈیبٹ اور کریڈٹ لائنوں کے ساتھ۔\n"
            "• سائیڈبار → *General Journal*\n"
            "• تاریخ سے فلٹر کریں؛ واؤچر کھولیں تو دونوں طرف نظر آئیں گے\n"
            "• یہاں براہِ راست کچھ نہیں لکھا جاتا: اندراج واؤچرز، ایڈجسٹمنٹ اور "
            "کلوزنگ سے آتے ہیں، اسی لیے جرنل ہمیشہ لیجر سے ملتا ہے۔",
            "**General journal** karobar ki diary hai — tareekh ke hisab se har "
            "voucher apni debit aur credit lines ke sath.\n"
            "• Sidebar → *General Journal*\n"
            "• Tareekh se filter karein; voucher kholen to dono side nazar aayenge\n"
            "• Yahan direct kuch nahi likha jata: entries vouchers, adjustments aur "
            "closing se aati hain, isi liye journal hamesha ledger se milta hai.",
        ),
        "ledger": (
            "**General ledger** shows one account at a time: opening balance, every "
            "debit and credit, and the running balance.\n"
            "• Sidebar → *General Ledger* → pick an account\n"
            "• Use it to answer “why is this figure in the trial balance?”\n"
            "• The account statement can be exported to PDF for a file copy.",
            "**جنرل لیجر** ایک وقت میں ایک اکاؤنٹ دکھاتا ہے: اوپننگ بیلنس، ہر ڈیبٹ "
            "اور کریڈٹ، اور چلتا بیلنس۔\n"
            "• سائیڈبار → *General Ledger* → اکاؤنٹ منتخب کریں\n"
            "• “یہ عدد ٹرائل بیلنس میں کیوں ہے؟” کا جواب یہیں ملتا ہے\n"
            "• اکاؤنٹ اسٹیٹمنٹ PDF میں ایکسپورٹ ہو سکتا ہے۔",
            "**General ledger** ek waqt me ek account dikhata hai: opening balance, "
            "har debit aur credit, aur chalta balance.\n"
            "• Sidebar → *General Ledger* → account chunein\n"
            "• “Ye figure trial balance me kyun hai?” ka jawab yahin milta hai\n"
            "• Account statement PDF me export ho sakta hai.",
        ),
        "trial_balance": (
            "**Trial balance** shows the closing balance of every account — the debit "
            "column and the credit column must match.\n"
            "• Reports → *Trial Balance* (live, built from posted entries)\n"
            "• If the totals differ, check the entry in *General Journal / Ledger*; the "
            "system never forces a figure to match\n\n"
            "Balance-sheet check: Assets = Liabilities + Equity.",
            "**ٹرائل بیلنس** ہر اکاؤنٹ کا آخری بیلنس دکھاتا ہے — ڈیبٹ اور کریڈٹ کالم "
            "برابر ہونے چاہئیں۔\n"
            "• رپورٹس → *Trial Balance* (پوسٹ شدہ اندراجات سے تیار)\n"
            "• اگر ٹوٹل مختلف ہوں تو *General Journal / Ledger* میں اندراج دیکھیں؛ "
            "سسٹم کبھی عدد خود سے برابر نہیں کرتا\n\n"
            "بیلنس شیٹ کا اصول: اثاثے = واجبات + سرمایہ۔",
            "**Trial balance** har account ka closing balance dikhata hai — debit aur "
            "credit column barabar hone chahiye.\n"
            "• Reports → *Trial Balance* (posted entries se banta hai)\n"
            "• Agar totals different hon to *General Journal / Ledger* me entry "
            "dekhein; system kabhi figure khud se barabar nahi karta\n\n"
            "Balance sheet ka usool: Assets = Liabilities + Equity.",
        ),
        "adjustments": (
            "**Adjusting entries** are made at period end — 11 types are supported: "
            "accruals, prepayments, depreciation, outstanding expenses, prepaid income, "
            "closing stock, bad debts, provision for doubtful debts, interest on capital "
            "and drawings, and more.\n\n"
            "1. *Adjusting Entries* → New adjustment\n"
            "2. Choose the type, fill in the accounts and the amount\n"
            "3. Post it → the **Adjusted Trial Balance** is produced automatically\n"
            "4. Trading A/c, P&L and the balance sheet are built from the adjusted TB.",
            "**ایڈجسٹنگ انٹریز** مدت کے آخر میں کی جاتی ہیں — 11 اقسام شامل ہیں: "
            "اکروال، پیشگی ادائیگی، ڈیپریشن، واجب الادا اخراجات، پیشگی آمدنی، "
            "اختتامی اسٹاک، ناقابلِ وصول قرضے، مشتبہ قرضوں کا پروویژن، سرمایہ پر سود "
            "اور ڈرائنگز وغیرہ۔\n\n"
            "1. *Adjusting Entries* → نئی ایڈجسٹمنٹ\n"
            "2. قسم منتخب کریں، اکاؤنٹس اور رقم لکھیں\n"
            "3. پوسٹ کریں → **Adjusted Trial Balance** خود بن جاتا ہے\n"
            "4. ٹریڈنگ اکاؤنٹ، نفع نقصان اور بیلنس شیٹ اسی ایڈجسٹڈ ٹرائل بیلنس سے بنتے ہیں۔",
            "**Adjusting entries** period ke aakhir me ki jati hain — 11 types hain: "
            "accruals, prepayments, depreciation, outstanding expenses, prepaid income, "
            "closing stock, bad debts, doubtful debts ka provision, capital par interest "
            "aur drawings waghera.\n\n"
            "1. *Adjusting Entries* → nayi adjustment\n"
            "2. Type chunein, accounts aur amount likhein\n"
            "3. Post karein → **Adjusted Trial Balance** khud ban jata hai\n"
            "4. Trading account, P&L aur balance sheet usi adjusted TB se bante hain.",
        ),
        "closing": (
            "**Closing entries** close the revenue and expense accounts at the end of a "
            "period and move the result into capital.\n"
            "1. *Closing Entries* → **Generate**\n"
            "2. Review the entries → **Post**\n"
            "3. Then open the *Post-Closing Trial Balance* — only assets, liabilities "
            "and capital remain\n\n"
            "If you generate the entries but never post them, the post-closing TB still "
            "shows the old result.",
            "**کلوزنگ انٹریز** مدت کے آخر میں آمدنی اور اخراجات کے اکاؤنٹس بند کر کے "
            "نتیجہ سرمایہ میں منتقل کرتی ہیں۔\n"
            "1. *Closing Entries* → **Generate**\n"
            "2. انٹریز دیکھیں → **Post**\n"
            "3. پھر *Post-Closing Trial Balance* کھولیں — صرف اثاثے، واجبات اور "
            "سرمایہ باقی رہتا ہے\n\n"
            "اگر بنائیں اور پوسٹ نہ کریں تو پوسٹ کلوزنگ ٹرائل بیلنس پرانا نتیجہ دکھاتا ہے۔",
            "**Closing entries** period ke aakhir me income aur expense accounts band "
            "kar ke result capital me le jati hain.\n"
            "1. *Closing Entries* → **Generate**\n"
            "2. Entries dekhein → **Post**\n"
            "3. Phir *Post-Closing Trial Balance* kholen — sirf assets, liabilities "
            "aur capital bachta hai\n\n"
            "Agar generate kar ke post na karein to post-closing TB purana result "
            "dikhata rahega.",
        ),
        "trading_account": (
            "**Trading account** works out gross profit: opening stock + purchases − "
            "closing stock = cost of goods sold, then sales − COGS = gross profit.\n"
            "• Reports → *Trading Account*\n"
            "• It feeds the P&L: gross profit is the starting point there.",
            "**ٹریڈنگ اکاؤنٹ** گروس منافع نکالتا ہے: اوپننگ اسٹاک + خریداری − "
            "اختتامی اسٹاک = بکی ہوئی اشیا کی لاگت، پھر سیلز − لاگت = گروس منافع۔\n"
            "• رپورٹس → *Trading Account*\n"
            "• یہ نفع نقصان میں جاتا ہے: وہاں گروس منافع سے شروعات ہوتی ہے۔",
            "**Trading account** gross profit nikalta hai: opening stock + purchases − "
            "closing stock = cost of goods sold, phir sales − COGS = gross profit.\n"
            "• Reports → *Trading Account*\n"
            "• Ye P&L me jata hai: wahan gross profit se shuruaat hoti hai.",
        ),
        "profit_loss": (
            "**Profit & loss** adds every operating expense and other income to the "
            "gross profit and gives the net result.\n"
            "• Reports → *Profit & Loss*\n"
            "• Every line comes from a posted account balance — nothing is typed in by hand\n"
            "• Export to PDF for the file, or Excel to keep working on it.",
            "**نفع نقصان** گروس منافع میں تمام آپریٹنگ اخراجات اور دیگر آمدنی شامل "
            "کر کے خالص نتیجہ دیتا ہے۔\n"
            "• رپورٹس → *Profit & Loss*\n"
            "• ہر لائن پوسٹ شدہ اکاؤنٹ بیلنس سے آتی ہے — ہاتھ سے کچھ نہیں لکھا جاتا\n"
            "• فائل کے لیے PDF، کام جاری رکھنے کے لیے Excel میں ایکسپورٹ کریں۔",
            "**Profit & loss** gross profit me tamam operating expenses aur other "
            "income jod kar net result deta hai.\n"
            "• Reports → *Profit & Loss*\n"
            "• Har line posted account balance se aati hai — haath se kuch nahi likha jata\n"
            "• File ke liye PDF, kaam jari rakhne ke liye Excel me export karein.",
        ),
        "balance_sheet": (
            "**Balance sheet** lists assets, liabilities and capital on a given date and "
            "must satisfy Assets = Liabilities + Equity.\n"
            "• Reports → *Balance Sheet*\n"
            "• It is built from the adjusted trial balance, so post your adjustments first\n"
            "• If it does not balance, the difference is an unposted or one-sided entry.",
            "**بیلنس شیٹ** کسی تاریخ پر اثاثے، واجبات اور سرمایہ دکھاتی ہے اور "
            "اثاثے = واجبات + سرمایہ کی شرط پوری کرتی ہے۔\n"
            "• رپورٹس → *Balance Sheet*\n"
            "• یہ ایڈجسٹڈ ٹرائل بیلنس سے بنتی ہے، اس لیے پہلے ایڈجسٹمنٹ پوسٹ کریں\n"
            "• اگر برابر نہ ہو تو فرق کی وجہ کوئی نا پوسٹ شدہ یا یک طرفہ اندراج ہے۔",
            "**Balance sheet** kisi tareekh par assets, liabilities aur capital dikhati "
            "hai aur Assets = Liabilities + Equity poori karti hai.\n"
            "• Reports → *Balance Sheet*\n"
            "• Ye adjusted trial balance se banti hai, is liye pehle adjustments post karein\n"
            "• Agar barabar na ho to farq ki wajah koi unposted ya one-sided entry hoti hai.",
        ),
        "cash_flow": (
            "**Cash flow** explains how cash moved during the period — operating, "
            "investing and financing activities, ending with the closing cash balance.\n"
            "• Reports → *Cash Flow*\n"
            "• Opening cash + net movement = closing cash, which matches the ledger.",
            "**کیش فلو** بتاتا ہے کہ مدت میں نقدی کیسے حرکت کرتی رہی — آپریٹنگ، "
            "سرمایہ کاری اور فنانسنگ سرگرمیاں، اور آخر میں اختتامی نقدی۔\n"
            "• رپورٹس → *Cash Flow*\n"
            "• اوپننگ نقدی + خالص حرکت = اختتامی نقدی، جو لیجر سے ملتی ہے۔",
            "**Cash flow** batata hai ke period me cash kaise move hui — operating, "
            "investing aur financing activities, aur aakhir me closing cash.\n"
            "• Reports → *Cash Flow*\n"
            "• Opening cash + net movement = closing cash, jo ledger se milta hai.",
        ),
        "analysis": (
            "**Business analysis** turns the same numbers into pictures: income vs "
            "expense, profit trend, expense split and top products.\n"
            "• Sidebar → *Business Analysis*\n"
            "• Use it in a presentation — the charts follow the active period.",
            "**بزنس اینالیسس** انہی اعداد کو تصویروں میں بدلتا ہے: آمدنی اور اخراجات، "
            "نفع کا رجحان، اخراجات کی تقسیم اور بہترین پروڈکٹس۔\n"
            "• سائیڈبار → *Business Analysis*\n"
            "• پریزنٹیشن کے لیے مفید — چارٹس فعال مدت کے مطابق ہوتے ہیں۔",
            "**Business analysis** inhi numbers ko tasveeron me badalta hai: income aur "
            "expense, profit ka trend, expense split aur top products.\n"
            "• Sidebar → *Business Analysis*\n"
            "• Presentation ke liye mufeed — charts active period ke mutabiq hote hain.",
        ),
        "reports": (
            "**Reports** (all built live from the ledger): Trial Balance, Adjusted TB, "
            "Trading A/c, Profit & Loss, Balance Sheet, Cash Flow, Post-Closing TB and "
            "Business Analysis.\n\n"
            "Export: each report supports **PDF / Word / Excel** — the letterhead comes "
            "from your business profile. The *Export Center* also builds a complete "
            "17-sheet Excel workbook of the whole project.",
            "**رپورٹس** (سب لیجر سے تازہ بنتی ہیں): ٹرائل بیلنس، ایڈجسٹڈ ٹرائل بیلنس، "
            "ٹریڈنگ اکاؤنٹ، نفع نقصان، بیلنس شیٹ، کیش فلو، پوسٹ کلوزنگ ٹرائل بیلنس "
            "اور بزنس اینالیسس۔\n\n"
            "ایکسپورٹ: ہر رپورٹ **PDF / Word / Excel** میں — لیٹر ہیڈ آپ کے بزنس "
            "پروفائل سے آتا ہے۔ *Export Center* پورے پروجیکٹ کی 17 شیٹس والی ایکسل "
            "ورک بک بھی بناتا ہے۔",
            "**Reports** (sab ledger se taaza banti hain): Trial Balance, Adjusted TB, "
            "Trading A/c, Profit & Loss, Balance Sheet, Cash Flow, Post-Closing TB aur "
            "Business Analysis.\n\n"
            "Export: har report **PDF / Word / Excel** me — letterhead aap ke business "
            "profile se aata hai. *Export Center* poore project ki 17-sheet Excel "
            "workbook bhi banata hai.",
        ),
        "inventory": (
            "**Products & inventory:**\n"
            "• *Products* → add an item (code, name, unit, sale/purchase price, opening "
            "quantity)\n"
            "• *Inventory* → stock-in and stock-out movements, each one recorded\n"
            "• Link a product to a purchase or sale voucher and stock adjusts by itself\n"
            "• The dashboard shows stock and profit per product.",
            "**پروڈکٹس اور انوینٹری:**\n"
            "• *Products* → آئٹم شامل کریں (کوڈ، نام، یونٹ، خرید و فروخت قیمت، "
            "اوپننگ مقدار)\n"
            "• *Inventory* → اسٹاک اِن اور اسٹاک آؤٹ، ہر حرکت محفوظ ہوتی ہے\n"
            "• پروڈکٹ کو خرید یا فروخت واؤچر سے منسلک کریں تو اسٹاک خود ایڈجسٹ ہوتا ہے\n"
            "• ڈیش بورڈ پر ہر پروڈکٹ کا اسٹاک اور منافع نظر آتا ہے۔",
            "**Products aur inventory:**\n"
            "• *Products* → item add karein (code, name, unit, sale/purchase price, "
            "opening quantity)\n"
            "• *Inventory* → stock-in aur stock-out, har movement record hoti hai\n"
            "• Product ko purchase ya sale voucher se link karein to stock khud adjust "
            "hota hai\n"
            "• Dashboard par har product ka stock aur profit nazar aata hai.",
        ),
        "budget": (
            "**Budgets:** set planned income and planned expenses for a period "
            "(*Budgets* → New budget). The report compares actual against planned, so "
            "you can see how close you are running to budget.",
            "**بجٹ:** مدت کے لیے منصوبہ بند آمدنی اور اخراجات لکھیں (*Budgets* → نئی "
            "بجٹ)۔ رپورٹ اصل اور منصوبے کا موازنہ کرتی ہے، تاکہ پتہ چلے کہ بجٹ سے "
            "کہاں تک ہٹے ہیں۔",
            "**Budget:** period ke liye planned income aur planned expenses likhein "
            "(*Budgets* → nayi budget). Report actual aur plan ka muqabla karti hai, "
            "taake pata chale budget se kahan tak hate hain.",
        ),
        "import": (
            "**Import:** bring opening balances or vouchers in from Excel/CSV.\n"
            "1. *Import Center* → upload the file\n"
            "2. Columns are mapped automatically and every row is validated in the preview\n"
            "3. Nothing is written to the database until you confirm.",
            "**امپورٹ:** اوپننگ بیلنس یا واؤچر ایکسل/CSV سے لائیں۔\n"
            "1. *Import Center* → فائل اپلوڈ کریں\n"
            "2. کالم خود میپ ہو جاتے ہیں اور پیش نظارے میں ہر قطار چیک ہوتی ہے\n"
            "3. تصدیق سے پہلے ڈیٹا بیس میں کچھ نہیں لکھا جاتا۔",
            "**Import:** opening balances ya vouchers Excel/CSV se laayein.\n"
            "1. *Import Center* → file upload karein\n"
            "2. Columns khud map ho jate hain aur preview me har row check hoti hai\n"
            "3. Confirm karne se pehle database me kuch nahi likha jata.",
        ),
        "backup": (
            "**Backup:** *Backup & Restore* → *Download backup* saves the whole "
            "database. Restore works from the same screen and the file is validated "
            "first — a wrong file cannot replace your data.\n\nThe *Audit Log* records "
            "every action alongside it.",
            "**بیک اپ:** *Backup & Restore* → *Download backup* پورا ڈیٹا بیس محفوظ "
            "کرتا ہے۔ ریسٹور اسی اسکرین سے ہوتا ہے اور فائل پہلے چیک ہوتی ہے — غلط "
            "فائل آپ کا ڈیٹا تبدیل نہیں کر سکتی۔\n\n*Audit Log* ساتھ ساتھ ہر کارروائی "
            "محفوظ کرتا ہے۔",
            "**Backup:** *Backup & Restore* → *Download backup* poora database save "
            "karta hai. Restore usi screen se hota hai aur file pehle validate hoti "
            "hai — ghalat file aap ka data replace nahi kar sakti.\n\n*Audit Log* sath "
            "sath har action record karta hai.",
        ),
        "audit": (
            "**Audit log** is an append-only trail: who did what and when — logins, "
            "vouchers, corrections, adjustments, deletions, exports.\n"
            "• Sidebar → *Audit Log*\n"
            "• Nothing can be removed from it, so it is safe to show in a viva.",
            "**آڈٹ لاگ** صرف بڑھنے والا ریکارڈ ہے: کس نے کیا اور کب — لاگ ان، واؤچر، "
            "تصحیح، ایڈجسٹمنٹ، ڈیلیٹ، ایکسپورٹ۔\n"
            "• سائیڈبار → *Audit Log*\n"
            "• اس میں سے کچھ ہٹایا نہیں جا سکتا، اس لیے ویوا میں دکھانا محفوظ ہے۔",
            "**Audit log** sirf barhne wala record hai: kis ne kya aur kab kiya — "
            "logins, vouchers, corrections, adjustments, deletes, exports.\n"
            "• Sidebar → *Audit Log*\n"
            "• Is me se kuch remove nahi ho sakta, is liye viva me dikhana safe hai.",
        ),
        "security": (
            "**Data security:**\n"
            "• Passwords are stored as PBKDF2-SHA256 hashes — never plain text\n"
            "• Each business is isolated: you cannot see another business's data\n"
            "• Posted vouchers are immutable; reversals and corrections go to the audit log\n"
            "• Every form is CSRF-protected\n"
            "• The administrator area sits on its own URL with its own sign-in, a "
            "brute-force lock and read-only access to the books\n"
            "• Chat transcripts are stored in the database and can be reviewed by the admin.",
            "**ڈیٹا سیکیورٹی:**\n"
            "• پاس ورڈ PBKDF2-SHA256 ہیش کی صورت میں محفوظ ہوتے ہیں — کبھی سادہ نہیں\n"
            "• ہر کاروبار الگ ہے: آپ دوسرے کاروبار کا ڈیٹا نہیں دیکھ سکتے\n"
            "• پوسٹ شدہ واؤچر ناقابلِ تبدیل ہیں؛ ریورسل اور تصحیح آڈٹ لاگ میں جاتی ہے\n"
            "• ہر فارم CSRF سے محفوظ ہے\n"
            "• ایڈمنسٹریٹر ایریا اپنے الگ لنک، الگ لاگ ان، بروٹ فورس لاک اور "
            "صرف پڑھنے کی رسائی کے ساتھ ہے\n"
            "• چیٹ ریکارڈ ڈیٹا بیس میں محفوظ رہتا ہے، ایڈمن دیکھ سکتا ہے۔",
            "**Data security:**\n"
            "• Passwords PBKDF2-SHA256 hash ki shakal me save hote hain — kabhi plain "
            "text nahi\n"
            "• Har business alag hai: aap doosre business ka data nahi dekh sakte\n"
            "• Posted vouchers immutably rehte hain; reversal aur correction audit log "
            "me jate hain\n"
            "• Har form CSRF se protect hai\n"
            "• Administrator area apne alag link, alag login, brute-force lock aur "
            "read-only access ke sath hai\n"
            "• Chat transcripts database me save rehte hain, admin dekh sakta hai.",
        ),
        "login": (
            "**Account:**\n"
            "• New account: *Register* (business name + email + password)\n"
            "• Sign in: email + password\n"
            "• Forgot password: *Forgot Password* — a reset link is created (in dev mode "
            "the link is shown on screen too)\n"
            "• The administrator area is separate and has no link inside the app.",
            "**اکاؤنٹ:**\n"
            "• نیا اکاؤنٹ: *Register* (کاروبار کا نام + ای میل + پاس ورڈ)\n"
            "• سائن اِن: ای میل + پاس ورڈ\n"
            "• پاس ورڈ بھول گئے: *Forgot Password* — ری سیٹ لنک بنتا ہے (ڈیو موڈ میں "
            "لنک اسکرین پر بھی نظر آتا ہے)\n"
            "• ایڈمنسٹریٹر ایریا الگ ہے اور ایپ کے اندر اس کا کوئی لنک نہیں۔",
            "**Account:**\n"
            "• Naya account: *Register* (business ka naam + email + password)\n"
            "• Sign in: email + password\n"
            "• Password bhool gaye: *Forgot Password* — reset link banta hai (dev mode "
            "me link screen par bhi nazar aata hai)\n"
            "• Administrator area alag hai aur app ke andar uska koi link nahi.",
        ),
        "admin": (
            "The administrator area lives on its own URL with its own sign-in, separate "
            "from the business login, and it is **not linked anywhere inside the app**.\n"
            "• The admin can see users, businesses, voucher counts, the live activity "
            "feed, contact messages and chat transcripts\n"
            "• Access is read-only over the books — the admin cannot change your entries\n"
            "• 5 failed sign-ins from one address locks that address for 10 minutes\n\n"
            "If you are the owner and need the address, use the contact form.",
            "ایڈمنسٹریٹر ایریا اپنے الگ لنک پر ہے، الگ لاگ ان کے ساتھ، کاروباری لاگ ان "
            "سے علیحدہ، اور ایپ کے اندر کہیں اس کا لنک نہیں ہے۔\n"
            "• ایڈمن صارفین، کاروبار، واؤچرز کی تعداد، لائیو ایکٹیویٹی، رابطہ پیغامات "
            "اور چیٹ ریکارڈ دیکھ سکتا ہے\n"
            "• کتابوں پر رسائی صرف پڑھنے کی ہے — ایڈمن اندراج تبدیل نہیں کر سکتا\n"
            "• ایک ایڈریس سے 5 غلط کوششیں 10 منٹ کے لیے لاک کر دیتی ہیں\n\n"
            "اگر آپ مالک ہیں اور لنک چاہیے تو رابطہ فارم استعمال کریں۔",
            "Administrator area apne alag link par hai, alag login ke sath, business "
            "login se alag, aur app ke andar kahin uska link nahi hai.\n"
            "• Admin users, businesses, voucher counts, live activity, contact "
            "messages aur chat records dekh sakta hai\n"
            "• Books par access read-only hai — admin entry change nahi kar sakta\n"
            "• Ek address se 5 ghalat koshishein 10 minute ke liye lock kar deti hain\n\n"
            "Agar aap owner hain aur link chahiye to contact form use karein.",
        ),
        "pricing": (
            "**Cost:** ACCOUNTING PRO is final-year project software — there is no "
            "subscription.\n"
            "• Register and use all 17 modules, every report and PDF/Word/Excel export — free\n"
            "• For an institute or a deployment, send the *Contact* form\n\n"
            "There are no hidden charges.",
            "**قیمت:** ACCOUNTING PRO فائنل ائیر پروجیکٹ سافٹ ویئر ہے — کوئی سبسکرپشن "
            "نہیں۔\n"
            "• رجسٹر کریں اور تمام 17 ماڈیولز، ہر رپورٹ اور PDF/Word/Excel ایکسپورٹ "
            "مفت استعمال کریں\n"
            "• ادارے یا ڈیپلائمنٹ کے لیے *Contact* فارم بھیجیں\n\n"
            "کوئی چھپی ہوئی فیس نہیں۔",
            "**Price:** ACCOUNTING PRO final-year project software hai — koi "
            "subscription nahi.\n"
            "• Register karein aur tamam 17 modules, har report aur PDF/Word/Excel "
            "export free use karein\n"
            "• Institute ya deployment ke liye *Contact* form bhejein\n\n"
            "Koi hidden charges nahi.",
        ),
        "contact": (
            "**Contact:**\n"
            "• *Contact* form on the home page — the message lands in the admin area "
            "→ Messages\n"
            "• Developer: Muzamil Iqbal (final year project)\n\n"
            "You can also ask me here and I'll point you to the right screen.",
            "**رابطہ:**\n"
            "• ہوم پیج کا *Contact* فارم — پیغام ایڈمن ایریا → Messages میں پہنچتا ہے\n"
            "• ڈویلپر: مزمل اقبال (فائنل ائیر پروجیکٹ)\n\n"
            "آپ یہاں بھی پوچھ سکتے ہیں، میں صحیح اسکرین تک لے جاؤں گا۔",
            "**Contact:**\n"
            "• Home page ka *Contact* form — message admin area → Messages me jaata hai\n"
            "• Developer: Muzamil Iqbal (final year project)\n\n"
            "Aap yahan bhi pooch sakte hain, main sahi screen tak le jaunga.",
        ),
        "error": (
            "Something not working? Check these three things first:\n"
            "1. Did the page reload while you were submitting? (expired CSRF token) — "
            "refresh and try again\n"
            "2. Is an accounting period active? (shown in the top bar)\n"
            "3. Is the voucher balanced? (debit = credit)\n\n"
            "If it still fails, tell me the exact screen name and I'll give you the "
            "steps for that module.",
            "کچھ کام نہیں کر رہا؟ پہلے یہ تین چیزیں دیکھیں:\n"
            "1. کیا جمع کرواتے وقت صفحہ ری لوڈ ہو گیا؟ (CSRF ٹوکن ختم) — صفحہ ریفریش "
            "کر کے دوبارہ کوشش کریں\n"
            "2. کیا کوئی اکاؤنٹنگ مدت فعال ہے؟ (اوپر بار میں نظر آتی ہے)\n"
            "3. کیا واؤچر بیلنس ہے؟ (ڈیبٹ = کریڈٹ)\n\n"
            "پھر بھی مسئلہ ہو تو اسکرین کا نام بتائیں، میں اس ماڈیول کے قدم بتا دوں گا۔",
            "Kuch kaam nahi kar raha? Pehle ye teen cheezein dekhein:\n"
            "1. Kya submit karte waqt page reload ho gaya? (CSRF token expire) — page "
            "refresh kar ke dobara koshish karein\n"
            "2. Kya koi accounting period active hai? (oopar bar me nazar aati hai)\n"
            "3. Kya voucher balanced hai? (debit = credit)\n\n"
            "Phir bhi masla ho to screen ka naam bataein, main us module ke steps bata "
            "dunga.",
        ),
        "business_setup": (
            "**Business profile:**\n"
            "1. Register — your first business is created for you\n"
            "2. In *Business Profile* set name, address, phone, NTN, logo, currency and "
            "accounting method — this is what appears on the letterhead\n"
            "3. Create and activate the year/period in *Accounting Periods* "
            "(multi-year is supported)\n"
            "4. Then load the standard chart of accounts and start posting vouchers.",
            "**بزنس پروفائل:**\n"
            "1. رجسٹر کریں — پہلا کاروبار خود بن جاتا ہے\n"
            "2. *Business Profile* میں نام، پتہ، فون، NTN، لوگو، کرنسی اور اکاؤنٹنگ "
            "طریقہ لکھیں — یہی لیٹر ہیڈ پر آتا ہے\n"
            "3. *Accounting Periods* میں سال/مدت بنائیں اور فعال کریں (کئی سال شامل "
            "ہو سکتے ہیں)\n"
            "4. پھر معیاری چارٹ آف اکاؤنٹس لوڈ کریں اور واؤچر پوسٹ کرنا شروع کریں۔",
            "**Business profile:**\n"
            "1. Register karein — pehla business khud ban jata hai\n"
            "2. *Business Profile* me naam, address, phone, NTN, logo, currency aur "
            "accounting method likhein — yahi letterhead par aata hai\n"
            "3. *Accounting Periods* me saal/period banayein aur activate karein "
            "(multi-year support hai)\n"
            "4. Phir standard chart of accounts load karein aur voucher post karna "
            "shuru karein.",
        ),
        "period": (
            "**Periods:** one business can hold several accounting periods "
            "(*Business Profile* → Accounting periods). The active period is shown in "
            "the top bar and every report follows it.\n"
            "• To look at an older period, activate it — no data is deleted\n"
            "• A new year keeps the closing balances as opening balances.",
            "**مدتیں:** ایک کاروبار میں کئی اکاؤنٹنگ مدتیں ہو سکتی ہیں (*Business "
            "Profile* → Accounting periods)۔ فعال مدت اوپر بار میں نظر آتی ہے اور ہر "
            "رپورٹ اسی کے مطابق بنتی ہے۔\n"
            "• پرانی مدت دیکھنی ہو تو اسے فعال کریں — ڈیٹا ڈیلیٹ نہیں ہوتا\n"
            "• نیا سال پرانے کلوزنگ بیلنس کو اوپننگ بیلنس بنا لیتا ہے۔",
            "**Periods:** ek business me kai accounting periods ho sakti hain "
            "(*Business Profile* → Accounting periods). Active period oopar bar me "
            "nazar aati hai aur har report usi ke mutabiq banti hai.\n"
            "• Purani period dekhni ho to usay activate karein — data delete nahi hota\n"
            "• Naya saal purane closing balance ko opening balance bana leta hai.",
        ),
        "debit_credit": (
            "**Debit and credit** are just the two sides of every entry — not “good” "
            "or “bad”.\n"
            "• Debit (Dr) increases: assets, expenses, drawings\n"
            "• Credit (Cr) increases: liabilities, income, capital\n"
            "• Every voucher must have equal Dr and Cr, otherwise the books cannot balance.\n\n"
            "Example: goods bought for cash → Debit *Purchases*, Credit *Cash*.",
            "**ڈیبٹ اور کریڈٹ** ہر اندراج کے دو رخ ہیں — اچھا یا برا نہیں۔\n"
            "• ڈیبٹ (Dr) بڑھاتا ہے: اثاثے، اخراجات، ڈرائنگز\n"
            "• کریڈٹ (Cr) بڑھاتا ہے: واجبات، آمدنی، سرمایہ\n"
            "• ہر واؤچر میں Dr اور Cr برابر ہونے چاہئیں، ورنہ کتابیں بیلنس نہیں ہوں گی۔\n\n"
            "مثال: نقد مال خریدا → ڈیبٹ *Purchases*، کریڈٹ *Cash*۔",
            "**Debit aur credit** har entry ke do rukh hain — acha ya bura nahi.\n"
            "• Debit (Dr) barhata hai: assets, expenses, drawings\n"
            "• Credit (Cr) barhata hai: liabilities, income, capital\n"
            "• Har voucher me Dr aur Cr barabar hone chahiye, warna books balance nahi "
            "hongi.\n\n"
            "Misaal: cash me maal khareeda → Debit *Purchases*, Credit *Cash*.",
        ),
        "accrual": (
            "**Accrual vs cash basis:**\n"
            "• Accrual — income and expense are recorded when they happen, not when "
            "money moves (this is what ACCOUNTING PRO does by default)\n"
            "• Cash — recorded only when cash is received or paid\n\n"
            "The matching idea: an expense of January stays in January even if it is "
            "paid in February. That is what adjusting entries fix at period end.",
            "**اکروال اور کیش بنیاد:**\n"
            "• اکروال — آمدنی اور خرچ اسی وقت لکھے جاتے ہیں جب وہ واقع ہوں، نقدی کے "
            "لین دین پر نہیں (ACCOUNTING PRO ڈیفالٹ میں یہی کرتا ہے)\n"
            "• کیش — صرف نقدی ملنے یا دینے پر لکھا جاتا ہے\n\n"
            "موازنہ کا اصول: جنوری کا خرچ جنوری میں ہی رہتا ہے، چاہے ادائیگی فروری میں "
            "ہو۔ مدت کے آخر میں ایڈجسٹنگ انٹریز یہی درست کرتی ہیں۔",
            "**Accrual aur cash basis:**\n"
            "• Accrual — income aur expense us waqt likhe jate hain jab wo hote hain, "
            "cash ke lenden par nahi (ACCOUNTING PRO default me yahi karta hai)\n"
            "• Cash — sirf cash milne ya dene par likha jata hai\n\n"
            "Matching ka usool: January ka kharch January me hi rehta hai, chahe "
            "payment February me ho. Period ke aakhir me adjusting entries yahi theek "
            "karti hain.",
        ),
        "depreciation": (
            "**Depreciation** spreads the cost of a fixed asset over the years it is used.\n"
            "• *Adjusting Entries* → type *Depreciation* → debit Depreciation expense, "
            "credit Accumulated depreciation\n"
            "• The asset stays at cost on the balance sheet and the accumulated "
            "depreciation reduces it\n"
            "• Straight line: (cost − scrap) ÷ useful life.",
            "**ڈیپریشن** مقررہ اثاثے کی لاگت کو اس کے استعمال کے سالوں پر تقسیم کرتا ہے۔\n"
            "• *Adjusting Entries* → قسم *Depreciation* → ڈیبٹ ڈیپریشن خرچ، کریڈٹ "
            "اکیومولیٹڈ ڈیپریشن\n"
            "• بیلنس شیٹ میں اثاثہ اپنی لاگت پر رہتا ہے، اکیومولیٹڈ ڈیپریشن اسے کم کرتا ہے\n"
            "• سیدھا طریقہ: (لاگت − ری سیل ویلیو) ÷ مفید زندگی۔",
            "**Depreciation** fixed asset ki cost ko us ke istemal ke saalon par taqseem "
            "karta hai.\n"
            "• *Adjusting Entries* → type *Depreciation* → debit Depreciation expense, "
            "credit Accumulated depreciation\n"
            "• Balance sheet me asset apni cost par rehta hai, accumulated depreciation "
            "usay kam karta hai\n"
            "• Straight line: (cost − scrap) ÷ useful life.",
        ),
        "capital": (
            "**Capital and drawings:**\n"
            "• Capital — what the owner puts into the business (credit side)\n"
            "• Drawings — what the owner takes out for personal use (debit side)\n"
            "• Net profit of the period is added to capital when you post closing entries\n\n"
            "Both appear in the equity section of the balance sheet.",
            "**سرمایہ اور ڈرائنگز:**\n"
            "• سرمایہ — مالک کاروبار میں لگاتا ہے (کریڈٹ طرف)\n"
            "• ڈرائنگز — مالک ذاتی استعمال کے لیے نکالتا ہے (ڈیبٹ طرف)\n"
            "• مدت کا خالص منافع کلوزنگ انٹریز پوسٹ کرنے پر سرمایہ میں شامل ہوتا ہے\n\n"
            "دونوں بیلنس شیٹ کے سرمایہ حصے میں آتے ہیں۔",
            "**Capital aur drawings:**\n"
            "• Capital — owner business me lagata hai (credit side)\n"
            "• Drawings — owner zaati istemal ke liye nikalta hai (debit side)\n"
            "• Period ka net profit closing entries post karne par capital me shamil hota hai\n\n"
            "Dono balance sheet ke equity section me aate hain.",
        ),
        "tax": (
            "**Tax:** ACCOUNTING PRO keeps tax as ordinary accounts, so no rule is "
            "hard-coded.\n"
            "• Create *Sales Tax Payable*, *Sales Tax Input* and *Income Tax Expense* in "
            "the chart of accounts\n"
            "• Post the tax part with the voucher — sale 100 + tax 17: debit receivable "
            "117, credit sales 100, credit sales tax payable 17\n"
            "• The balance sheet then shows what is payable or refundable.",
            "**ٹیکس:** ACCOUNTING PRO ٹیکس کو عام اکاؤنٹس کی طرح رکھتا ہے، کوئی اصول "
            "سخت کوڈ نہیں۔\n"
            "• چارٹ آف اکاؤنٹس میں *Sales Tax Payable*، *Sales Tax Input* اور "
            "*Income Tax Expense* بنائیں\n"
            "• ٹیکس کا حصہ واؤچر میں لکھیں — فروخت 100 + ٹیکس 17: ڈیبٹ وصولی 117، "
            "کریڈٹ سیلز 100، کریڈٹ سیلز ٹیکس 17\n"
            "• بیلنس شیٹ میں پھر واجب الادا یا واپسی رقم نظر آتی ہے۔",
            "**Tax:** ACCOUNTING PRO tax ko aam accounts ki tarah rakhta hai, koi rule "
            "hard-coded nahi.\n"
            "• Chart of accounts me *Sales Tax Payable*, *Sales Tax Input* aur "
            "*Income Tax Expense* banayein\n"
            "• Tax ka hissa voucher me likhein — sale 100 + tax 17: debit receivable "
            "117, credit sales 100, credit sales tax 17\n"
            "• Balance sheet me phir payable ya refundable nazar aata hai.",
        ),
        "payroll": (
            "**Salaries:** record payroll as a voucher — debit *Salaries expense*, credit "
            "*Cash/Bank* when paid, or *Salaries payable* until paid.\n"
            "• Keep one expense account per department if you want the split\n"
            "• Adjusting entries can accrue the salary of the last days of the month.",
            "**تنخواہیں:** پے رول کو واؤچر کی صورت میں لکھیں — ڈیبٹ *Salaries expense*، "
            "کریڈٹ *Cash/Bank* ادائیگی پر، یا ادائیگی تک *Salaries payable*۔\n"
            "• شعبے کے حساب سے الگ خرچ اکاؤنٹ رکھ سکتے ہیں\n"
            "• ماہ کے آخری دنوں کی تنخواہ ایڈجسٹنگ انٹری سے اکرو کر سکتے ہیں۔",
            "**Salaries:** payroll ko voucher ki shakal me likhein — debit *Salaries "
            "expense*, credit *Cash/Bank* payment par, ya payment tak *Salaries payable*.\n"
            "• Department ke hisab se alag expense account rakh sakte hain\n"
            "• Maheene ke aakhri dinon ki salary adjusting entry se accrue kar sakte hain.",
        ),
        "multi_year": (
            "**New year:** create the period in *Business Profile* → Accounting periods, "
            "activate it, and the closing balances of the previous year come in as "
            "opening balances.\n"
            "• Old periods stay intact and can be re-opened any time\n"
            "• Nothing is copied twice — the same ledger feeds every period.",
            "**نیا سال:** *Business Profile* → Accounting periods میں نئی مدت بنائیں، "
            "فعال کریں، اور پچھلے سال کے کلوزنگ بیلنس اوپننگ بیلنس بن جاتے ہیں۔\n"
            "• پرانی مدتیں محفوظ رہتی ہیں، جب چاہیں دوبارہ کھولیں\n"
            "• کچھ دوہرا کاپی نہیں ہوتا — ایک ہی لیجر ہر مدت کو سہارا دیتا ہے۔",
            "**Naya saal:** *Business Profile* → Accounting periods me nayi period "
            "banayein, activate karein, aur pichle saal ke closing balances opening "
            "balances ban jate hain.\n"
            "• Purani periods safe rehti hain, jab chahein dobara kholen\n"
            "• Kuch double copy nahi hota — ek hi ledger har period ko feed karta hai.",
        ),
    }


# ---------------------------------------------------------------------------
# live answers from the caller's own books — (english, urdu, roman)
# ---------------------------------------------------------------------------
def _not_signed_in() -> tuple:
    return (
        "You are not signed in yet, so I cannot read your books.\n"
        "*Login* and ask again — I can then show your own profit, cash, receivables, "
        "assets and trial-balance status.",
        "آپ ابھی **signed in** نہیں ہیں، اس لیے میں آپ کی کتابیں نہیں پڑھ سکتا۔\n"
        "*Login* کریں اور دوبارہ پوچھیں — پھر میں آپ کا نفع، نقدی، وصولیاں، اثاثے اور "
        "ٹرائل بیلنس کی حالت دکھا سکوں گا۔",
        "Aap abhi **signed in** nahi hain, is liye main aap ki books nahi parh sakta.\n"
        "*Login* karein aur dobara poochein — phir main aap ka profit, cash, "
        "receivables, assets aur trial balance ki halat dikha sakunga.",
    )


def _profile_lines(ctx: dict) -> list:
    b = ctx["business"]
    out = [f"**{b.get('name') or 'Your business'}**"]
    if b.get("type"):
        out.append(f"Type: {b['type']}")
    if b.get("owner"):
        out.append(f"Owner: {b['owner']}")
    if b.get("period"):
        out.append(f"Active period: {b['period']}")
    if b.get("currency"):
        out.append(f"Currency: {b['currency']}")
    if b.get("method"):
        out.append(f"Accounting method: {b['method']}")
    return out


def _live(question: str, ctx: dict, lang: str) -> tuple | None:
    """Return (reply, intent) for questions that need the user's own figures."""
    if not ctx.get("business"):
        return None
    b = ctx["business"]
    name = b.get("name") or "your business"
    s = ctx.get("summary") or {}
    c = ctx.get("counts") or {}
    tb = ctx.get("tb") or {}
    i = LANG_ORDER.index(lang)
    q = _norm(question)

    def money(key, default=0):
        value = s.get(key)
        return _rs0(default if value in (None, "") else value)

    wants = {
        "profit": any(w in q for w in ("profit", "loss", "نفع", "نقصان", "munafa", "nuqsan")),
        "cash": any(w in q for w in ("cash", "bank", "نقد", "نقدی", "روکڑ")),
        "receivable": any(w in q for w in ("receivable", "debtor", "وصولی", "wasooli")),
        "payable": any(w in q for w in ("payable", "creditor", "ادائیگی", "adai")),
        "assets": any(w in q for w in ("asset", "اثاث", "total assets")),
        "products": any(w in q for w in ("product", "top", "best sell", "پروڈکٹ", "بہترین")),
        "vouchers": any(w in q for w in ("voucher", "entries", "transaction", "واؤچر",
                                         "اندراج", "kitne voucher")),
        "accounts": any(w in q for w in ("account", "accounts", "اکاؤنٹ", "khatte")),
        "trial": any(w in q for w in ("trial", "ٹرائل", "balance sheet", "بیلنس")),
        "period": any(w in q for w in ("period", "مدت", "saal", "year")),
        "profile": any(w in q for w in ("profile", "business", "کاروبار", "پروفائل",
                                        "company", "about my")),
    }
    asked = [k for k, v in wants.items() if v]
    strong = ("my", "mera", "meri", "mere", "kitna", "kitne", "batao", "show", "tell",
              "میرا", "میری", "میرے", "دکھاو", "بتاو", "کتنے", "کتنے")
    if not asked and not any(w in q for w in strong):
        return None
    data_cues = ("how much", "how many", "what is my", "total", "status", "dikhao",
                 "batao", "tell me", "show me", "kitna", "kitne", "کتنے", "دکھاو",
                 "بتاو", "حالت", "کل", "اعداد", "بیلنس", "بتائیں", "دکھائیں",
                 "رقم", "کتنا")
    how_to_cues = ("kaise", "how do", "how to", "کیسے", "طریقہ", "steps")
    concept_cues = ("kya hai", "kya hota", "what is", "what are", "کیا ہے", "کیا ہوتا",
                    "explain", "samjhao", "matlab")
    possessive = ("my", "mera", "meri", "mere", "میرا", "میری", "میرے", "mere")
    if any(w in q for w in how_to_cues):
        # "voucher kaise post karun" is a how-to, not a data question
        return None
    if any(w in q for w in concept_cues) and not any(w in q for w in possessive):
        # "trial balance kya hai" asks for the concept, not for the figures
        return None
    words = q.split()
    if len(words) <= 3 and (asked or re.search(r"\b(profit|cash|assets?|products?)\b", q)):
        pass                      # short question such as "profit", "mera cash"
    elif asked and not any(w in q for w in strong + data_cues):
        return None
    elif not asked:
        return None

    lines = _profile_lines(ctx)
    if "profit" in asked:
        lines.append("")
        lines.append(("Revenue", "آمدنی", "Revenue")[i] + f": {money('revenue')}")
        lines.append(("Expenses", "اخراجات", "Expenses")[i] + f": {money('expenses')}")
        lines.append(("Gross profit", "گروس منافع", "Gross profit")[i] +
                     f": {money('gross_profit')}")
        lines.append(("Net profit", "خالص منافع", "Net profit")[i] +
                     f": {money('net_profit')}")
        lines.append(("Net margin", "خالص مارجن", "Net margin")[i] +
                     f": {_pct(s.get('net_profit'), s.get('revenue'))}")
    if "cash" in asked:
        lines.append("")
        lines.append(("Cash & bank", "نقدی اور بینک", "Cash aur bank")[i] +
                     f": {_rs0(s.get('cash_balance'))}")
        lines.append(("Receivable", "وصولیاں", "Receivables")[i] +
                     f": {_rs0(s.get('receivable'))}")
        lines.append(("Payable", "ادائیگیاں", "Payables")[i] +
                     f": {_rs0(s.get('payable'))}")
    if "receivable" in asked and "cash" not in asked:
        lines.append("")
        lines.append(("Receivable (debtors)", "وصولیاں (debtors)", "Receivables")[i] +
                     f": {_rs0(s.get('receivable'))}")
    if "payable" in asked and "cash" not in asked:
        lines.append("")
        lines.append(("Payable (creditors)", "ادائیگیاں (creditors)", "Payables")[i] +
                     f": {_rs0(s.get('payable'))}")
    if "assets" in asked:
        lines.append("")
        lines.append(("Total assets", "کل اثاثے", "Total assets")[i] +
                     f": {_rs0(s.get('assets'))}")
        lines.append(("Liabilities", "واجبات", "Liabilities")[i] +
                     f": {_rs0(s.get('liabilities'))}")
        lines.append(("Equity / capital", "سرمایہ", "Equity / capital")[i] +
                     f": {_rs0(s.get('equity'))}")
    if "products" in asked:
        products = ctx.get("products") or []
        lines.append("")
        if products:
            lines.append(("Top products by revenue:", "آمدنی کے حساب سے بہترین پروڈکٹس:",
                          "Revenue ke hisab se top products:")[i])
            for p in products[:5]:
                lines.append(f"• {p['name']} — {_rs0(p['revenue'])} "
                             f"(stock {p['stock']}, profit {_rs0(p['profit'])})")
        else:
            lines.append(("No products added yet.", "ابھی کوئی پروڈکٹ شامل نہیں۔",
                          "Abhi koi product add nahi hua.")[i])
    if "vouchers" in asked:
        lines.append("")
        lines.append(("Posted vouchers", "پوسٹ شدہ واؤچرز", "Posted vouchers")[i] +
                     f": {c.get('posted', ctx.get('vouchers') or 0)}")
        lines.append(("Drafts", "ڈرافٹ", "Drafts")[i] + f": {c.get('drafts', 0)}")
        latest = ctx.get("latest_voucher")
        if latest:
            lines.append(("Last voucher", "آخری واؤچر", "Aakhri voucher")[i] +
                         f": {latest['no']} · {latest['date']} · "
                         f"{_rs0(latest['amount'])} · {latest['type']}")
    if "accounts" in asked:
        lines.append("")
        lines.append(("Accounts in the chart", "چارٹ میں اکاؤنٹس",
                      "Chart me accounts")[i] + f": {c.get('accounts', 0)}")
        lines.append(("Adjustments", "ایڈجسٹمنٹس", "Adjustments")[i] +
                     f": {c.get('adjustments', 0)}")
        lines.append(("Budgets", "بجٹس", "Budgets")[i] + f": {c.get('budgets', 0)}")
    if "trial" in asked:
        lines.append("")
        balanced = tb.get("balanced")
        lines.append(
            ("Trial balance", "ٹرائل بیلنس", "Trial balance")[i] + ": " +
            ("balanced ✅" if balanced else "not balanced ⚠️")
        )
        lines.append(f"• Debit {_rs0(tb.get('debit'))} · Credit {_rs0(tb.get('credit'))}")
    if not asked or "profile" in asked:
        lines.append("")
        if s:
            lines.append(
                ("Revenue", "آمدنی", "Revenue")[i] + f" {money('revenue')} · " +
                ("Net profit", "خالص منافع", "Net profit")[i] + f" {money('net_profit')} · " +
                ("Cash", "نقدی", "Cash")[i] + f" {_rs0(s.get('cash_balance'))}"
            )
        if c:
            lines.append(
                ("Accounts", "اکاؤنٹس", "Accounts")[i] + f" {c.get('accounts', 0)} · " +
                ("Posted vouchers", "پوسٹ شدہ واؤچرز", "Posted vouchers")[i] +
                f" {c.get('posted', 0)} · " +
                ("Products", "پروڈکٹس", "Products")[i] + f" {c.get('products', 0)}"
            )
    lines.append("")
    lines.append(("Full detail: *Dashboard*, *Trial Balance* and the reports.",
                  "تفصیل: *Dashboard*، *Trial Balance* اور رپورٹس میں دیکھیں۔",
                  "Tafseel: *Dashboard*, *Trial Balance* aur reports me dekhein.")[i])
    return "\n".join(lines), "who_am_i"


# ---------------------------------------------------------------------------
# quick suggestions
# ---------------------------------------------------------------------------
QUICK_BY_INTENT = {
    "modules": FALLBACK_QUICK,
    "voucher": {
        EN: ["What is a trial balance?", "How do adjustments work?", "Export to Excel"],
        UR: ["ٹرائل بیلنس کیا ہے؟", "ایڈجسٹمنٹ کیسے کرتے ہیں؟", "ایکسل میں ایکسپورٹ"],
        ROMAN: ["Trial balance kya hai?", "Adjustments kaise karte hain?",
                "Excel me export kaise karun?"],
    },
    "trial_balance": {
        EN: ["Why is my trial balance not matching?", "Show me my business figures",
             "How do I close the period?"],
        UR: ["ٹرائل بیلنس میل کیوں نہیں کھا رہا؟", "میرے کاروبار کے اعداد دکھائیں",
             "مدت کیسے بند کروں؟"],
        ROMAN: ["Trial balance match kyun nahi ho raha?", "Mere figures batao",
                "Period kaise close karun?"],
    },
    "who_am_i": {
        EN: ["Show my top products", "What is my trial-balance status?",
             "How do I export to Excel?"],
        UR: ["میری بہترین پروڈکٹس دکھائیں", "ٹرائل بیلنس کی حالت بتائیں",
             "ایکسل میں ایکسپورٹ کیسے کروں؟"],
        ROMAN: ["Meri top products batao", "Trial balance ki halat batao",
                "Excel me export kaise karun?"],
    },
}


# ---------------------------------------------------------------------------
# public entry point
# ---------------------------------------------------------------------------
def answer(text: str, ctx: dict | None = None) -> dict:
    ctx = ctx or {}
    lang = detect_language(text)
    idx = LANG_ORDER.index(lang)
    kb = _kb(ctx)
    raw = _norm(text)

    def say(entry) -> str:
        if isinstance(entry, tuple):
            return entry[idx]
        return entry

    def out(intent, entry, quick=None):
        return {"reply": say(entry), "intent": intent, "lang": lang,
                "quick": quick if quick is not None else FALLBACK_QUICK[lang]}

    if not raw:
        return out("greeting", kb["greeting"])

    # 1. live data questions first (only when something in the books is asked)
    if ctx.get("business"):
        live = _live(text, ctx, lang)
        if live:
            reply, intent = live
            return {"reply": reply, "intent": intent, "lang": lang,
                    "quick": QUICK_BY_INTENT.get("who_am_i", FALLBACK_QUICK)[lang]}
    elif any(w in raw for w in ("my profit", "mera profit", "meri profit",
                                "میرا نفع", "میرے اعداد", "my cash", "mera cash")):
        return out("who_am_i", _not_signed_in())

    # 2. score intents by phrase hits
    best, best_score = None, 0
    for intent, keys in INTENTS:
        score = 0
        for k in keys:
            if " " in k:
                if k in raw:
                    score += 3
            elif re.search(rf"(?<!\w){re.escape(k)}(?!\w)", raw):
                score += 1
        if score > best_score:
            best, best_score = intent, score

    if best is None or best not in kb:
        entry = (
            "I didn't catch that — could you say it a little differently?\n"
            "You can ask me about *vouchers*, *trial balance*, *adjustments*, "
            "*closing entries*, *reports (PDF/Word/Excel)*, *inventory*, *budgets*, "
            "*import*, *backup*, *login* — or ask for your own profit, cash and assets.\n\n"
            "Tip: read the steps on screen first, then ask me about the step you are "
            "stuck on.",
            "میں سمجھ نہیں سکا — ذرا دوسرے الفاظ میں بتائیں۔\n"
            "آپ *واؤچرز*، *ٹرائل بیلنس*، *ایڈجسٹمنٹ*، *کلوزنگ*، *رپورٹس "
            "(PDF/Word/Excel)*، *انوینٹری*، *بجٹ*، *امپورٹ*، *بیک اپ* یا *لاگ ان* کے "
            "بارے میں پوچھ سکتے ہیں — یا اپنا نفع، نقدی اور اثاثے پوچھیں۔\n\n"
            "مشورہ: پہلے اسکرین پر قدم دیکھیں، پھر جہاں رکیں وہاں مجھ سے پوچھیں۔",
            "Main samajh nahi saka — zara doosre alfaz me bataein.\n"
            "Aap *vouchers*, *trial balance*, *adjustments*, *closing entries*, "
            "*reports (PDF/Word/Excel)*, *inventory*, *budget*, *import*, *backup* ya "
            "*login* ke bare me pooch sakte hain — ya apna profit, cash aur assets "
            "poochein.\n\n"
            "Tip: pehle screen par steps dekhein, phir jahan rukein wahan mujh se "
            "poochein.",
        )
        return out("unknown", entry)

    reply = say(kb[best])

    # trial-balance and report answers carry the live state as well
    if best in ("trial_balance", "reports") and ctx.get("business") and ctx.get("tb"):
        tb = ctx["tb"]
        tag = (
            f"\n\n**Your books right now:** debit {_rs0(tb.get('debit'))} · "
            f"credit {_rs0(tb.get('credit'))} · "
            f"{'balanced ✅' if tb.get('balanced') else 'not balanced ⚠️'}",
            f"\n\n**آپ کی کتابیں ابھی:** ڈیبٹ {_rs0(tb.get('debit'))} · "
            f"کریڈٹ {_rs0(tb.get('credit'))} · "
            f"{'بیلنس ہے ✅' if tb.get('balanced') else 'بیلنس نہیں ⚠️'}",
            f"\n\n**Aap ki books abhi:** debit {_rs0(tb.get('debit'))} · "
            f"credit {_rs0(tb.get('credit'))} · "
            f"{'balanced hai ✅' if tb.get('balanced') else 'balanced nahi ⚠️'}",
        )
        reply += tag[idx]

    return {"reply": reply, "intent": best, "lang": lang,
            "quick": QUICK_BY_INTENT.get(best, FALLBACK_QUICK)[lang]}
