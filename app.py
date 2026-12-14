"""
MIZAN - Complete Computerized Accounting & Business Management System.

Run:  python app.py      ->  http://127.0.0.1:5000
"""
import json
import os
import re
import secrets
import shutil
import sqlite3
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, send_file, session, url_for, current_app)
from sqlalchemy import func, or_

from config import Config, ensure_dirs, prepare_data_dir, IS_SERVERLESS
from extensions import db

import models
from models import (Account, AccountingPeriod, Adjustment, AuditLog, Budget, ChatMessage,
                    Branch, Business, ClosingEntry, JournalEntry, JournalLine, Product,
                    Sale, Purchase, InventoryTransaction, User, UserSettings,
                    ACTIVE_ENTRY_STATUS, ADJUSTMENT_KINDS, ACCOUNTING_METHODS,
                    CATEGORIES, ENTRY_TYPES, NORMAL_BALANCE, PERIOD_KINDS,
                    SUBCATEGORIES, SUBCATEGORY_CHOICES, money, ZERO)

from accounting import journal as journal_engine
from accounting import adjustments as adjustment_engine
from accounting import closing as closing_engine
from accounting import analytics
from accounting import inventory as inventory_engine
from accounting.ledger import (account_balances, cash_balance, ledger_rows,
                               posted_journal_lines, subcategory_items,
                               sum_subcategories)
from accounting.reports import journal_rows
from accounting.validation import validate_voucher
from accounting import logins
from accounting.logins import deliver_login
from permissions import (PERMISSIONS, ROLE_ACCOUNTANT, ROLE_MANAGER, ROLE_VIEWER, ROLES,
                         can, matrix_rows, require, role_of)

# ---------------------------------------------------------------------------
# Asset versioning
# ---------------------------------------------------------------------------
def _asset_version():
    """A short token that changes on every deployment.

    Static files are served with a long cache lifetime, so a visitor who keeps
    an old stylesheet can end up with new HTML + old CSS — which is exactly how
    an un-sized inline SVG turns into a full-page icon. Tying every ?v= to the
    deployed commit makes that pairing impossible.
    """
    sha = os.environ.get("VERCEL_GIT_COMMIT_SHA", "")
    if not sha:
        try:
            import subprocess
            sha = subprocess.check_output(
                ["git", "rev-parse", "--short=8", "HEAD"],
                stderr=subprocess.DEVNULL, timeout=3).decode().strip()
        except Exception:
            sha = ""
    return (sha or "20261122")[:8]


ASSET_V = _asset_version()

# ---------------------------------------------------------------------------
# Smart voucher entry — templates built from the business's own chart of accounts
# ---------------------------------------------------------------------------
#: subcategory key -> role name used by the voucher templates
_VOUCHER_ROLES = {
    "cash": "cash",
    "bank": "bank",
    "accounts_receivable": "receivable",
    "accounts_payable": "payable",
    "sales": "sales",
    "purchases": "purchases",
    "inventory": "inventory",
    "capital": "capital",
    "drawings": "drawings",
    "direct_expenses": "direct_expense",
    "indirect_expenses": "indirect_expense",
}

#: label, transaction type, description, debit role, credit role, hint
_VOUCHER_TEMPLATE_SPECS = [
    ("Cash Sale", "Cash Sale of goods", "cash", "sales", "Customer pays cash today",
     "Cash Sale"),
    ("Credit Sale", "Credit sale - invoice raised to customer", "receivable", "sales",
     "Customer will pay later", "Credit Sale"),
    ("Cash Purchase", "Cash purchase of goods", "purchases", "cash",
     "Goods bought and paid for", "Cash Purchase"),
    ("Credit Purchase", "Credit purchase - supplier bill received", "purchases", "payable",
     "Supplier will be paid later", "Credit Purchase"),
    ("Receive from customer", "Cash received from customer against receivables", "cash",
     "receivable", "Settles a credit sale", "Cash Receipt"),
    ("Pay supplier", "Payment made to supplier", "payable", "cash",
     "Settles a credit purchase", "Cash Payment"),
    ("Owner investment", "Capital introduced by the owner", "cash", "capital",
     "Owner puts money into the business", "Capital"),
    ("Owner drawing", "Cash withdrawn by the owner", "drawings", "cash",
     "Owner takes money out", "Drawings"),
    ("Cash to bank", "Cash deposited into the bank account", "bank", "cash",
     "Moves cash into bank", "Bank Deposit"),
    ("Bank to cash", "Cash withdrawn from the bank", "cash", "bank",
     "Moves bank money into cash", "Cash Receipt"),
]


def _build_voucher_templates(accounts):
    """Return quick-entry templates that fit *this* business's own accounts.

    A template is only offered when both of its accounts exist, so a business
    with a trimmed chart of accounts still gets a clean, truthful list.
    """
    by_role = {}
    for account in accounts:
        role = _VOUCHER_ROLES.get(account.subcategory or "")
        if role and role not in by_role:
            by_role[role] = account

    # expenses need a choice: list the usual running expenses first so the
    # default is something a shop owner actually records (rent, salaries, bills)
    _preferred = ("salar", "rent", "electric", "utilit", "wages", "carriage", "advertis")

    def _expense_rank(account):
        name = (account.name or "").lower()
        for pos, word in enumerate(_preferred):
            if word in name:
                return pos
        return (len(_preferred) + 1) if account.subcategory == "indirect_expenses" \
            else (len(_preferred) + 2)

    expense_options = sorted(
        (a for a in accounts
         if (a.subcategory or "") in ("indirect_expenses", "direct_expenses")),
        key=_expense_rank)

    templates = []
    for label, desc, debit_role, credit_role, hint, entry_type in _VOUCHER_TEMPLATE_SPECS:
        debit = by_role.get(debit_role)
        credit = by_role.get(credit_role)
        if not debit or not credit:
            continue
        templates.append({
            "key": label.lower().replace(" ", "_"),
            "label": label,
            "type": entry_type,
            "desc": desc,
            "hint": hint,
            "debit": debit.id,
            "credit": credit.id,
            "debit_label": f"{debit.code} · {debit.name}",
            "credit_label": f"{credit.code} · {credit.name}",
        })

    # "pay an expense" is handled separately because the debit side is a choice
    cash = by_role.get("cash")
    bank = by_role.get("bank") or cash
    if expense_options and bank:
        templates.insert(5, {
            "key": "pay_expense",
            "label": "Pay an expense",
            "type": "Expense",
            "desc": "Expense paid",
            "hint": "Pick which expense, then the amount",
            "debit": expense_options[0].id,
            "credit": bank.id,
            "debit_label": f"{expense_options[0].code} · {expense_options[0].name}",
            "credit_label": f"{bank.code} · {bank.name}",
            "expense_picker": True,
        })

    expenses = [{"id": a.id, "label": f"{a.code} · {a.name}"} for a in expense_options]
    return templates, expenses


def ensure_schema():
    """Add the columns/tables that arrived after the first release.

    Serverless deployments copy the shipped database, so an older copy must be
    upgraded in place - SQLite (and libsql) support ADD COLUMN, and the branch
    table is created on demand. Every step is idempotent.
    """
    from sqlalchemy import inspect, text

    try:
        inspector = inspect(db.engine)
        tables = set(inspector.get_table_names())
        if "branches" in tables:
            pass
        elif "businesses" in tables:
            models_branch_table().create(db.engine, checkfirst=True)

        if "users" in tables:
            columns = {c["name"] for c in inspector.get_columns("users")}
            if "role" not in columns:
                db.session.execute(text(
                    "ALTER TABLE users ADD COLUMN role VARCHAR(20) DEFAULT 'Manager'"))
                db.session.execute(text("UPDATE users SET role = 'Manager' WHERE role IS NULL"))
            if "business_id" not in columns:
                db.session.execute(text(
                    "ALTER TABLE users ADD COLUMN business_id INTEGER"))
        if "journal_entries" in tables:
            columns = {c["name"] for c in inspector.get_columns("journal_entries")}
            if "branch_id" not in columns:
                db.session.execute(text(
                    "ALTER TABLE journal_entries ADD COLUMN branch_id INTEGER"))
        db.session.commit()
    except Exception:                                    # never block a cold start
        db.session.rollback()
        current_app.logger.exception("ensure_schema failed")


def models_branch_table():
    from models import Branch
    return Branch.__table__


def ensure_default_branch_all():
    """Give every existing business a Head Office branch (one-off)."""
    from models import Branch
    try:
        changed = False
        for business in Business.query.all():
            if Branch.query.filter_by(business_id=business.id).count():
                continue
            branch = Branch(business_id=business.id, code="HO",
                            name="Head Office",
                            country="Pakistan",
                            city=(business.address or "").split(",")[-1].strip()[:80] or None,
                            currency=business.currency or "PKR", is_hq=True,
                            manager_name=business.owner_name,
                            phone=business.phone)
            db.session.add(branch)
            db.session.flush()
            JournalEntry.query.filter_by(business_id=business.id,
                                         branch_id=None).update(
                {"branch_id": branch.id}, synchronize_session=False)
            changed = True
        if changed:
            db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("ensure_default_branch_all failed")


def ensure_default_branch(business):
    """The HQ branch of one business, created on demand."""
    from models import Branch
    if business is None:
        return None
    branches = Branch.query.filter_by(business_id=business.id).all()
    if branches:
        return next((b for b in branches if b.is_hq), branches[0])
    branch = Branch(business_id=business.id, code="HO", name="Head Office",
                    country="Pakistan", currency=business.currency or "PKR",
                    is_hq=True, manager_name=business.owner_name,
                    phone=business.phone)
    db.session.add(branch)
    db.session.flush()
    JournalEntry.query.filter_by(business_id=business.id, branch_id=None).update(
        {"branch_id": branch.id}, synchronize_session=False)
    return branch


def profile_extra_context(business):
    """Branches, team and the access matrix for the Business Profile page."""
    from models import Branch
    stats = {}
    for branch in branches_of(business):
        stats[branch.id] = (JournalEntry.query
                            .filter_by(business_id=business.id, branch_id=branch.id)
                            .filter(JournalEntry.status.in_(["posted", "draft", "reversed"]))
                            .count())
    team = (User.query.filter_by(business_id=business.id, is_active=True)
            .order_by(User.name).all())
    # removed logins stay visible so they can be brought back (the query above
    # only lists people who can sign in right now)
    removed = (User.query.filter_by(business_id=business.id, is_active=False)
               .order_by(User.name).all())
    return {"branch_stats": stats, "team_members": team,
            "removed_members": removed, "access_rows": matrix_rows()}


def branches_of(business):
    from models import Branch
    if business is None:
        return []
    return (Branch.query.filter_by(business_id=business.id)
            .order_by(Branch.is_hq.desc(), Branch.id).all())


def current_branch(business):
    """The branch selected in the top bar (session scoped)."""
    if business is None:
        return None
    choice = session.get("branch_id")
    options = branches_of(business)
    for branch in options:
        if str(branch.id) == str(choice):
            return branch
    return next((b for b in options if b.is_hq), options[0] if options else None)


def _voucher_entry_context(business, accounts_list):
    """Everything the New / Edit / Correct voucher page needs for quick entry."""
    voucher_templates, expense_accounts = _build_voucher_templates(accounts_list)
    products_list = (Product.query.filter_by(business_id=business.id, is_active=True)
                     .order_by(Product.name).all())
    return {"voucher_templates": voucher_templates,
            "expense_accounts": expense_accounts,
            "products": products_list}




from accounting.trial_balance import (trial_balance, adjusted_trial_balance,
                                      post_closing_trial_balance)
from accounting.financial_statements import (trading_account, profit_and_loss,
                                             balance_sheet, cash_flow)
from accounting.journal import JournalError

from exports.reports_data import build_report, REPORT_TITLES
from exports.pdf_export import render_pdf, export_filename
from exports.word_export import render_word
from exports.excel_export import (render_excel, render_full_workbook, to_bytes,
                                  _business_sheet, _accounts_sheet, _opening_sheet,
                                  _journal_sheet, _ledger_sheet, _trial_balance_sheet,
                                  _adjusted_tb_sheet, _two_side_sheet, _pl_sheet,
                                  _bs_sheet, _closing_sheet, _post_closing_sheet,
                                  _annual_sheet, _product_sheets, _budget_sheet)

from imports.processor import (IMPORT_KINDS, auto_map, parse_upload, validate_rows,
                               apply_import)
from admin_panel import register_admin

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------
def create_app(config_object=Config):
    app = Flask(__name__)
    app.config.from_object(config_object)
    # Serverless platforms mount the code bundle read-only: make sure the
    # writable data directory holds a database before SQLAlchemy connects.
    prepare_data_dir()
    db.init_app(app)
    ensure_dirs()
    register_jinja(app)
    register_routes(app)
    register_admin(app)
    with app.app_context():
        db.create_all()
        ensure_schema()
        ensure_default_branch_all()
    _bootstrap_demo_accounts(app)
    return app


def ensure_showcase_accountant(app):
    """The demo Accountant login (sana@) - hosted data predates it."""
    try:
        with app.app_context():
            if User.query.filter_by(email="sana@accountingpro.local").first():
                return
            owner = User.query.filter_by(email="ahmed@accountingpro.local").first()
            if owner is None:
                return
            business = Business.query.filter_by(user_id=owner.id).first()
            if business is None:
                return
            accountant = User(name="Sana Iqbal", email="sana@accountingpro.local",
                              role=ROLE_ACCOUNTANT, business_id=business.id,
                              is_active=True)
            accountant.set_password("Demo12345")
            db.session.add(accountant)
            db.session.flush()
            db.session.add(UserSettings(user_id=accountant.id))
            db.session.commit()
            BOOTSTRAP_REPORT["accountant_login"] = "sana@accountingpro.local"
    except Exception:
        db.session.rollback()
        app.logger.exception("ensure_showcase_accountant failed")


def ensure_showcase_branches(app):
    """Give the seeded showcase company its overseas branch (demo data only).

    Hosted deployments keep their data in a persistent database, so the branch
    rows that ship inside the bundled SQLite file never reach them. This runs
    once per boot, touches only the demo business (ahmed@), and does nothing if
    more than one branch already exists.
    """
    from models import Branch

    try:
        with app.app_context():
            user = User.query.filter_by(email="ahmed@accountingpro.local").first()
            if user is None:
                return
            business = (Business.query.filter_by(user_id=user.id).first()
                        or Business.query.filter_by(name="Al-Noor Traders").first())
            if business is None:
                return
            branches = Branch.query.filter_by(business_id=business.id).all()
            if len(branches) > 1:
                return
            hq = branches[0] if branches else ensure_default_branch(business)
            codes = {b.code for b in Branch.query.filter_by(business_id=business.id)}
            if "LHR" not in codes:
                hq.code = "LHR"
            hq.name = "Lahore Head Office"
            hq.city = hq.city or "Lahore"
            hq.country = hq.country or "Pakistan"
            db.session.flush()

            dubai = Branch.query.filter_by(business_id=business.id, code="DXB").first()
            if dubai is None:
                dubai = Branch(business_id=business.id, code="DXB", name="Dubai Branch",
                               country="United Arab Emirates", city="Dubai",
                               currency="AED", manager_name="Bilal Ahmed",
                               phone="+971 4 555 1212",
                               notes="Overseas branch - books stay in PKR, the branch "
                                     "keeps its own currency for local reporting.")
                db.session.add(dubai)
                db.session.flush()
            # a few vouchers belong to the overseas branch
            for voucher_no in ("JV-0021", "JV-0023", "JV-0024"):
                entry = JournalEntry.query.filter_by(business_id=business.id,
                                                     voucher_no=voucher_no).first()
                if entry is not None:
                    entry.branch_id = dubai.id
            db.session.commit()
            BOOTSTRAP_REPORT.setdefault("branches", "seeded")
    except Exception:
        db.session.rollback()
        app.logger.exception("ensure_showcase_branches failed")


BOOTSTRAP_REPORT = {"ran": False, "done": [], "errors": {}}


def _bootstrap_demo_accounts(app):
    """On a serverless deploy, give every fresh instance the demo accounts.

    Vercel (and any read-only bundle host) starts with an empty writable /tmp
    per instance, so the seeded logins would only exist on the instance that
    happened to copy the bundled database.  When the database has no users at
    all, the demo datasets are created through the normal accounting engine —
    the same code path as `python seed_*.py`.
    """
    BOOTSTRAP_REPORT["ran"] = True
    if os.environ.get("ACCOUNTING_PRO_AUTO_SEED", "1") == "0":
        BOOTSTRAP_REPORT["errors"]["disabled"] = "ACCOUNTING_PRO_AUTO_SEED=0"
        return
    try:
        from config import IS_SERVERLESS
    except Exception:
        return
    if not IS_SERVERLESS:
        return
    from models import User
    demo_emails = ("mayo@accountingpro.local",
                   "demo@accountingpro.local",
                   "ahmed@accountingpro.local")
    try:
        with app.app_context():
            present = {u.email for u in User.query.filter(User.email.in_(demo_emails))}
            BOOTSTRAP_REPORT["demo_present"] = len(present)
            BOOTSTRAP_REPORT["uri_scheme"] = str(
                app.config.get("SQLALCHEMY_DATABASE_URI", "")).split(":")[0]
            BOOTSTRAP_REPORT["user_total"] = User.query.count()
        if len(present) == len(demo_emails):
            # the demo logins already exist, but the branch/role extras may not
            ensure_showcase_branches(app)
            ensure_showcase_accountant(app)
            return
        # each dataset is optional: a deployment may ship only some of them
        # order matters: the smallest, most-used set first, so a slow hosted
        # database still ends up with a usable demo login after one cold start
        for module_name, runner in (("seed_showcase", "build"),
                                    ("seed_demo", "build"),
                                    ("seed_mayo", "seed")):
            try:
                module = __import__(module_name)
                getattr(module, runner)(app=app)
                BOOTSTRAP_REPORT["done"].append(module_name)
            except Exception as exc:
                BOOTSTRAP_REPORT["errors"][module_name] = f"{type(exc).__name__}: {exc}"
                app.logger.exception("seed %s failed", module_name)
        with app.app_context():
            done_emails = sorted(u.email for u in User.query.filter(User.email.in_(demo_emails)))
            BOOTSTRAP_REPORT["demo_present_after"] = len(done_emails)
            BOOTSTRAP_REPORT["user_total_after"] = User.query.count()
        ensure_showcase_branches(app)
        ensure_showcase_accountant(app)
        app.logger.info("demo bootstrap finished: %s", done_emails)
    except Exception:                                   # never break a cold start
        app.logger.exception("demo bootstrap failed")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def current_user():
    if "user_id" not in session:
        return None
    return db.session.get(User, session["user_id"])


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user():
            flash("Please sign in to continue.", "warning")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def _cached_notifications(business):
    """Compute the bell counts once per request."""
    cached = g.get("_notifications")
    if cached is not None:
        return cached
    data = {"total": 0, "items": []}
    if business is not None:
        drafts = JournalEntry.query.filter_by(business_id=business.id,
                                              status="draft").count()
        adj = Adjustment.query.filter_by(business_id=business.id, status="draft").count()
        closing = ClosingEntry.query.filter_by(business_id=business.id,
                                               status="draft").count()
        items = []
        if drafts:
            items.append({"label": f"{drafts} voucher draft{'' if drafts == 1 else 's'} to post",
                          "url": url_for("transactions"), "icon": "file-text"})
        if adj:
            items.append({"label": f"{adj} adjusting entr{'y' if adj == 1 else 'ies'} to post",
                          "url": url_for("adjustments"), "icon": "sliders"})
        if closing:
            items.append({"label": f"{closing} closing entr{'y' if closing == 1 else 'ies'} to post",
                          "url": url_for("closing_entries_page"), "icon": "lock"})
        data = {"total": drafts + adj + closing, "items": items}
    g._notifications = data
    return data


def ensure_business(user):
    # a team member (accountant / branch manager) signs in to the owner's books
    if getattr(user, "business_id", None):
        shared = db.session.get(Business, user.business_id)
        if shared is not None:
            return shared
    business = (Business.query.filter_by(user_id=user.id)
                .order_by(Business.id).first())
    if business:
        return business
    business = Business(
        user_id=user.id,
        name="",
        currency=app_currency(user),
        fy_start=date.fromisoformat(Config.DEFAULT_PERIOD_START),
        fy_end=date.fromisoformat(Config.DEFAULT_PERIOD_END),
        accounting_method="Accrual",
    )
    db.session.add(business)
    db.session.flush()
    db.session.add(AccountingPeriod(
        business_id=business.id,
        label="1 Jan 2026 - 31 Mar 2026",
        kind="Quarterly",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 3, 31),
        is_active=True,
    ))
    if not user.settings:
        db.session.add(UserSettings(user_id=user.id))
    db.session.commit()
    # a brand new business must start with a chart of accounts, otherwise the
    # voucher form opens with an empty account list and nothing can be posted
    starting_chart(business)
    db.session.commit()
    return business


def app_currency(user):
    if user and user.settings and user.settings.currency:
        return user.settings.currency
    return Config.DEFAULT_CURRENCY


def user_businesses(user):
    """Every business this login can open: the ones it owns, plus a shared one."""
    if user is None:
        return []
    owned = (Business.query.filter_by(user_id=user.id)
             .order_by(Business.id).all())
    result = list(owned)
    shared_id = getattr(user, "business_id", None)
    if shared_id and all(b.id != shared_id for b in result):
        shared = db.session.get(Business, shared_id)
        if shared is not None:
            result.insert(0, shared)
    return result


def pick_business(user):
    """The business selected in the top bar, falling back to the first one."""
    options = user_businesses(user)
    if not options:
        return None
    choice = session.get("business_id")
    for business in options:
        if str(business.id) == str(choice):
            return business
    return options[0]


def starting_chart(business):
    """The standard chart of accounts for a brand new business."""
    from models import Account, NORMAL_BALANCE
    created = 0
    for code, name, category, sub in DEFAULT_CHART:
        if Account.query.filter_by(business_id=business.id, code=code).first():
            continue
        db.session.add(Account(business_id=business.id, code=code, name=name,
                               category=category, subcategory=sub,
                               normal_balance=NORMAL_BALANCE[category]))
        created += 1
    db.session.flush()
    return created


def get_business():
    """
    The signed-in user's business.

    The cached value is keyed by user id so that a cached business can never be
    served for a different signed-in user (data isolation).
    """
    user = current_user()
    if not user:
        return None
    cached = g.get("business")
    if cached is not None and g.get("business_user_id") == user.id \
            and str(g.get("business_choice")) == str(session.get("business_id")):
        return cached
    business = pick_business(user)
    if business is None:
        business = ensure_business(user)
    if business is not None:
        ensure_default_branch(business)
    g.business = business
    g.business_user_id = user.id
    g.business_choice = session.get("business_id")
    return business


def business_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not get_business():
            flash("Please complete your business profile first.", "warning")
            return redirect(url_for("business_profile"))
        return view(*args, **kwargs)
    return wrapped


def audit(action, record_type=None, record_id=None, previous=None, new=None):
    user = current_user()
    try:
        db.session.add(AuditLog(
            user_id=user.id if user else None,
            business_id=get_business().id if user and get_business() else None,
            action=action, record_type=record_type, record_id=record_id,
            previous_values=json.dumps(previous, default=str)[:4000] if previous else None,
            new_values=json.dumps(new, default=str)[:4000] if new else None,
            ip_address=request.remote_addr,
        ))
        db.session.commit()
    except Exception:
        db.session.rollback()


def _parse_date(value):
    if not value:
        return None
    if isinstance(value, date):
        return value
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(str(value).strip()[:10], fmt).date()
        except ValueError:
            continue
    return None


def period_range():
    """Working period: query args > session override > active period."""
    business = get_business()
    active = business.active_period() if business else None
    default_start = active.start_date if active else business.fy_start
    default_end = active.end_date if active else business.fy_end
    start = (_parse_date(request.args.get("start"))
             or _parse_date(session.get("pr_start")) or default_start)
    end = (_parse_date(request.args.get("end"))
           or _parse_date(session.get("pr_end")) or default_end)
    if start > end:
        start, end = end, start
    return start, end


def default_entry_date():
    """A sensible default voucher date: today if inside the period, else period end."""
    start, end = period_range()
    today = date.today()
    if start and end and start <= today <= end:
        return today
    return end or today


def period_label(start, end):
    if not start or not end:
        return "All periods"
    return f"{start.strftime('%d %b %Y')} - {end.strftime('%d %b %Y')}"


def safe_amount(raw, field="Amount"):
    try:
        return journal_engine.parse_amount(raw, field)
    except JournalError as exc:
        raise ValueError(str(exc))


def save_upload(file, subfolder, allowed=None):
    if not file or not file.filename:
        return None
    allowed = allowed or {"png", "jpg", "jpeg", "webp", "gif", "pdf", "doc", "docx",
                          "xls", "xlsx", "csv"}
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in allowed:
        raise ValueError(f"File type .{ext} is not allowed.")
    name = f"{uuid.uuid4().hex}.{ext}"
    folder = os.path.join(Config.UPLOAD_FOLDER, subfolder)
    os.makedirs(folder, exist_ok=True)
    file.save(os.path.join(folder, name))
    return name


class Pagination:
    def __init__(self, items, page, per_page, total):
        self.items = items
        self.page = page
        self.per_page = per_page
        self.total = total

    @property
    def pages(self):
        return max(1, (self.total + self.per_page - 1) // self.per_page)

    @property
    def has_prev(self):
        return self.page > 1

    @property
    def has_next(self):
        return self.page < self.pages

    @property
    def prev_num(self):
        return self.page - 1

    @property
    def next_num(self):
        return self.page + 1

    @property
    def start_index(self):
        return (self.page - 1) * self.per_page + 1

    def iter_pages(self):
        return range(1, self.pages + 1)


# ---------------------------------------------------------------------------
# Jinja
# ---------------------------------------------------------------------------
def snapshot_sqlite(target_path):
    """Write a portable SQLite copy of the live database to *target_path*.

    A file copy only works when the app owns a local SQLite file. On a hosted
    connection (libSQL / Turso) there is no file to copy, so the schema is
    rebuilt in a fresh SQLite file and every row is streamed into it. The result
    is a plain ``.db`` the Restore page accepts, whichever driver is in use.
    """
    import sqlite3

    from sqlalchemy.dialects import sqlite as sqlite_dialect
    from sqlalchemy.schema import CreateTable

    # the engine hands back Decimal / date objects; teach sqlite3 to store them
    sqlite3.register_adapter(Decimal, lambda value: str(value))
    sqlite3.register_adapter(datetime, lambda value: value.isoformat(sep=" "))
    sqlite3.register_adapter(date, lambda value: value.isoformat())

    dialect = sqlite_dialect.dialect()
    if os.path.exists(target_path):
        os.remove(target_path)
    con = sqlite3.connect(target_path)
    written = 0
    try:
        con.execute("PRAGMA foreign_keys=OFF")
        con.execute("PRAGMA journal_mode=MEMORY")
        with db.engine.connect() as conn:
            for table in db.metadata.sorted_tables:
                con.execute(str(CreateTable(table).compile(dialect=dialect)))
                columns = [c.name for c in table.columns]
                rows = conn.execute(table.select()).fetchall()
                if not rows:
                    continue
                marks = ",".join("?" * len(columns))
                names = ",".join(f'"{c}"' for c in columns)
                con.executemany(
                    f'INSERT INTO "{table.name}" ({names}) VALUES ({marks})',
                    [tuple(row) for row in rows])
                written += len(rows)
        con.commit()
    finally:
        con.close()
    return written


def restore_into_hosted_db(sqlite_path):
    """Load a .db backup into the database the app is actually using.

    ``shutil.copy2`` only makes sense when the app owns a local SQLite file.  On
    a hosted engine (PostgreSQL, libSQL) the tables have to be refilled through
    SQLAlchemy instead: everything is deleted, then the backup's rows are
    inserted in dependency order, with the users <-> businesses cycle broken the
    same way the migration tool does it.
    """
    import sqlite3 as _sqlite3

    source = _sqlite3.connect(sqlite_path)
    source.row_factory = _sqlite3.Row
    restored = 0
    try:
        tables = [t for t in db.metadata.sorted_tables if t.name != "users"]
        users_table = next((t for t in db.metadata.sorted_tables if t.name == "users"), None)
        if users_table is not None:
            tables.insert(0, users_table)

        db.session.execute(db.text("SET CONSTRAINTS ALL DEFERRED")) \
            if db.engine.dialect.name == "postgresql" else None
        for table in reversed(db.metadata.sorted_tables):
            try:
                db.session.execute(table.delete())
            except Exception:
                db.session.rollback()
        db.session.commit()

        owner_links = {}
        for table in tables:
            try:
                rows = source.execute(f'SELECT * FROM "{table.name}"').fetchall()
            except _sqlite3.DatabaseError:
                continue
            if not rows:
                continue
            cols = [c for c in rows[0].keys() if c in table.columns]
            payload = [{c: row[c] for c in cols} for row in rows]
            if table.name == "users":
                owner_links = {row["id"]: row.get("business_id") for row in payload}
                for row in payload:
                    row["business_id"] = None
            db.session.execute(table.insert(), payload)
            db.session.commit()
            restored += len(payload)
        if owner_links:
            for uid, bid in owner_links.items():
                if bid:
                    db.session.execute(db.text("UPDATE users SET business_id = :b WHERE id = :u"),
                                       {"b": bid, "u": uid})
            db.session.commit()
    finally:
        source.close()
    return restored


def register_jinja(app):
    @app.template_filter("rs")
    def rs_filter(value, symbol="Rs."):
        if value is None or value == "":
            return f"{symbol} 0.00"
        try:
            return f"{symbol} {Decimal(str(value)):,.2f}"
        except (InvalidOperation, ValueError):
            return str(value)

    @app.template_filter("rs0")
    def rs0_filter(value):
        """Rupee amount without cents when the figure is whole (dashboard KPIs)."""
        try:
            amount = Decimal(str(value))
        except (InvalidOperation, ValueError):
            return "Rs. 0"
        if amount == amount.to_integral_value():
            return f"Rs. {amount:,.0f}"
        return f"Rs. {amount:,.2f}"

    @app.template_filter("rs_short")
    def rs_short_filter(value):
        """Compact rupee amount for tight spots (Rs. 2.65M, Rs. 26.5 lac)."""
        try:
            amount = Decimal(str(value))
        except (InvalidOperation, ValueError):
            return "Rs. 0"
        sign = "-" if amount < 0 else ""
        amount = abs(amount)
        if amount >= Decimal("10000000"):
            return f"{sign}Rs. {amount / Decimal('10000000'):.2f} cr"
        if amount >= Decimal("100000"):
            return f"{sign}Rs. {amount / Decimal('100000'):.2f} lac"
        return f"{sign}Rs. {amount:,.0f}"

    @app.template_filter("num")
    def num_filter(value):
        try:
            return f"{Decimal(str(value)):,.2f}"
        except (InvalidOperation, ValueError):
            return "0.00"

    @app.template_filter("mdfmt")
    def mdfmt_filter(value):
        """Tiny, safe markdown for chat transcripts (**bold**, *italic*, `code`).

        The text is escaped first, then the markers are turned into tags, so no
        user input can ever inject HTML.
        """
        from markupsafe import Markup, escape
        text = str(escape(str(value or "")))
        text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
        text = re.sub(r"(?<![*])\*([^*\n]+)\*(?![*])", r"<em>\1</em>", text)
        text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
        return Markup(text)

    @app.template_filter("dt")
    def dt_filter(value, fmt="%d %b %Y"):
        if not value:
            return "-"
        try:
            return value.strftime(fmt)
        except AttributeError:
            return str(value)

    @app.template_filter("neg")
    def neg_filter(value):
        try:
            return Decimal(str(value)) < 0
        except (InvalidOperation, ValueError):
            return False

    def _short_period(start, end):
        """Compact period text for narrow top bars (01 Jan - 31 Dec 2026)."""
        if not start or not end:
            return ""
        left = start.strftime("%d %b")
        right = end.strftime("%d %b %Y") if end.year != start.year else end.strftime("%d %b %Y")
        return f"{left} - {right}"

    @app.context_processor
    def inject_globals():
        user = current_user()
        business = get_business() if user else None
        start, end = (period_range() if business else (None, None))
        return {
            "current_user": user,
            "business": business,
            "period_start": start,
            "period_end": end,
            "period_range_short": _short_period(start, end),
            "period_label": period_label(start, end),
            "csrf_token": lambda: session.get("_csrf", ""),
            "currency_symbol": "Rs.",
            "app_name": "MIZAN",
            "asset_v": ASSET_V,
            "today": date.today(),
            "active_period": business.active_period() if business else None,
            "categories": CATEGORIES,
            "subcategory_choices": SUBCATEGORY_CHOICES,
            "entry_types": ENTRY_TYPES,
            "adjustment_kinds": ADJUSTMENT_KINDS,
            "period_kinds": PERIOD_KINDS,
            "accounting_methods": ACCOUNTING_METHODS,
            "report_titles": REPORT_TITLES,
            "notifications": _cached_notifications(business),
            "can_do": lambda permission: can(user, permission),
            "user_role": role_of(user) if user else None,
            "roles": ROLES,
            "branch_list": branches_of(business) if business else [],
            "active_branch": current_branch(business) if business else None,
            "branch_scope": session.get("branch_id"),
            "my_businesses": user_businesses(user) if user else [],
        }

    @app.template_filter("tojson_safe")
    def tojson_safe(value):
        return json.dumps(value, default=str)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
def register_routes(app):

    # -- security ---------------------------------------------------------
    @app.before_request
    def csrf_protect():
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            if app.config.get("WTF_CSRF_ENABLED", True) is False or app.testing:
                return
            token = session.get("_csrf")
            sent = request.form.get("_csrf_token") or request.headers.get("X-CSRF-Token")
            if not token or token != sent:
                abort(400, description="Invalid or missing CSRF token. Please reload the page.")

    @app.before_request
    def load_user():
        if "_csrf" not in session:
            session["_csrf"] = secrets.token_urlsafe(32)
        g.user = current_user()

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    @app.errorhandler(500)
    def handle_error(exc):
        code = getattr(exc, "code", 500)
        messages = {
            400: ("Bad request", getattr(exc, "description", "The request could not be processed.")),
            403: ("Access denied", "You do not have permission to view this resource."),
            404: ("Page not found", "The page you are looking for does not exist."),
            413: ("File too large", "The uploaded file exceeds the 8 MB limit."),
            500: ("Server error", "Something went wrong. Your data has not been changed."),
        }
        title, message = messages.get(code, ("Error", "An unexpected error occurred."))
        return render_template("error.html", code=code, title=title,
                               message=message), code

    # -- public home page -------------------------------------------------
    @app.route("/")
    def index():
        """Public home page — the first screen a visitor sees.

        Signing in still lands on the existing dashboard; protected routes keep
        their own authentication, so nothing about the application flow changes.
        """
        return render_template(
            "home.html",
            form={},
            contact_errors=None,
            contact_sent=session.pop("contact_sent", False),
        )

    @app.route("/contact", methods=["POST"])
    def contact():
        """Contact form on the home page.

        Validated server-side (the browser's own validation is a convenience,
        never the guarantee). Messages are appended to a JSON-lines log inside
        the application's upload folder - no database table is added or changed.
        """
        import re as _re

        form = request.form
        errors = []

        # honeypot: a real visitor never fills this hidden field
        if (form.get("website") or "").strip():
            return redirect(url_for("index") + "#contact")

        name = (form.get("name") or "").strip()
        email = (form.get("email") or "").strip()
        subject = (form.get("subject") or "").strip()
        message = (form.get("message") or "").strip()

        if len(name) < 2:
            errors.append("Please enter your full name.")
        if not _re.match(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$", email):
            errors.append("Please enter a valid email address.")
        if len(subject) > 120:
            errors.append("Subject is too long (120 characters maximum).")
        if len(message) < 10:
            errors.append("Please write a message of at least 10 characters.")
        if len(message) > 2000:
            errors.append("Message is too long (2000 characters maximum).")

        if errors:
            return render_template("home.html", form=form,
                                   contact_errors=errors, contact_sent=False), 400

        record = {
            "received_at": datetime.now().isoformat(timespec="seconds"),
            "name": name,
            "email": email,
            "subject": subject,
            "message": message,
        }
        try:
            folder = current_app.config["UPLOAD_FOLDER"]
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "contact_messages.jsonl"), "a",
                      encoding="utf-8") as handle:
                handle.write(json.dumps(record) + "\n")
        except OSError:
            # never lose the visitor's message because of a disk problem
            flash("Your message could not be saved just now. Please try again.", "danger")
            return redirect(url_for("index") + "#contact")

        # also store it in the database so the administrator panel sees every
        # message immediately (the JSON-lines file above is only a local copy)
        try:
            db.session.add(AuditLog(
                user_id=None, business_id=None, action="Contact message",
                record_type="Contact", record_id=None,
                new_values=json.dumps(record)[:4000],
                ip_address=request.remote_addr))
            db.session.commit()
        except Exception:                                # pragma: no cover
            db.session.rollback()

        session["contact_sent"] = True
        return redirect(url_for("index") + "#contact")

    @app.route("/privacy")
    def privacy():
        return render_template("privacy.html")

    @app.route("/terms")
    def terms():
        return render_template("terms.html")

    # -- auth -------------------------------------------------------------

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            name = (request.form.get("name") or "").strip()
            email = (request.form.get("email") or "").strip().lower()
            password = request.form.get("password") or ""
            confirm = request.form.get("confirm_password") or ""
            errors = []
            if len(name) < 2:
                errors.append("Please enter your full name.")
            if "@" not in email or len(email) < 6:
                errors.append("Please enter a valid email address.")
            if len(password) < 8:
                errors.append("Password must be at least 8 characters.")
            if password != confirm:
                errors.append("Passwords do not match.")
            if User.query.filter_by(email=email).first():
                errors.append("An account with this email already exists.")
            if errors:
                for e in errors:
                    flash(e, "danger")
                return render_template("register.html", form=request.form)
            user = User(name=name, email=email)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            ensure_business(user)
            session.clear()
            session["_csrf"] = secrets.token_urlsafe(32)
            session["user_id"] = user.id
            audit("User registered", "User", user.id, new={"email": email})
            session["login_slip"] = deliver_login(
                name=user.name, email=user.email, password=password,
                role=user.role, business=None,
                base_url=request.host_url) | {"kind": "account"}
            flash("Welcome to MIZAN! Your sign-in details are ready below.", "success")
            return redirect(url_for("login_details"))
        return render_template("register.html", form={})

    @app.route("/login-details")
    @login_required
    def login_details():
        """One-time credential slip for a login we just created."""
        slip = session.pop("login_slip", None)
        if not slip:
            flash("Those sign-in details were already shown.", "info")
            return redirect(url_for("dashboard"))
        return render_template("login_details.html", slip=slip)

    @app.route("/login-details/outbox")
    @login_required
    @require("manage_team")
    def login_outbox():
        """Every slip handed out on this server (no passwords are kept)."""
        outbox = logins.outbox_dir()
        files = []
        for name in sorted(os.listdir(outbox), reverse=True):
            if not name.endswith(".txt"):
                continue
            path = os.path.join(outbox, name)
            with open(path, encoding="utf-8", errors="replace") as handle:
                head = handle.read().splitlines()
            files.append({
                "name": name,
                "when": datetime.fromtimestamp(os.path.getmtime(path)),
                "email": next((line.split(":", 1)[1].strip() for line in head
                               if line.startswith("Login e-mail")), "—"),
                "role": next((line.split(":", 1)[1].strip() for line in head
                              if line.startswith("Role")), "—"),
                "business": next((line.split(":", 1)[1].strip() for line in head
                                  if line.startswith("Business")), "—"),
                "body": "\n".join(head),
            })
        return render_template("login_outbox.html", files=files[:60],
                               outbox=outbox)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            email = (request.form.get("email") or "").strip().lower()
            # a trailing space from a phone keyboard must not fail the login
            password = (request.form.get("password") or "").strip()
            user = User.query.filter_by(email=email).first()
            if not user or not user.check_password(password):
                flash("Invalid email or password.", "danger")
                return render_template("login.html", form=request.form)
            if not user.is_active:
                flash("This account has been deactivated.", "danger")
                return render_template("login.html", form=request.form)
            session.clear()
            session["_csrf"] = secrets.token_urlsafe(32)
            session["user_id"] = user.id
            session.permanent = True
            user.last_login = datetime.utcnow()
            db.session.commit()
            ensure_business(user)
            audit("User login", "User", user.id)
            return redirect(url_for("dashboard"))
        return render_template("login.html", form={})

    @app.route("/logout", methods=["POST", "GET"])
    def logout():
        if current_user():
            audit("User logout", "User", session.get("user_id"))
        session.clear()
        flash("You have been signed out.", "success")
        return redirect(url_for("login"))

    @app.route("/forgot-password", methods=["GET", "POST"])
    def forgot_password():
        token = None
        if request.method == "POST":
            email = (request.form.get("email") or "").strip().lower()
            user = User.query.filter_by(email=email).first()
            if user:
                user.reset_token = secrets.token_urlsafe(32)
                user.reset_expires = datetime.utcnow() + timedelta(hours=2)
                db.session.commit()
                token = user.reset_token
                flash("Reset link generated. In this offline build the link is shown "
                      "below - no email is sent.", "info")
            else:
                flash("If that email exists, a reset link has been generated.", "info")
        return render_template("forgot_password.html", token=token)

    @app.route("/reset-password/<token>", methods=["GET", "POST"])
    def reset_password(token):
        user = User.query.filter_by(reset_token=token).first()
        if not user or not user.reset_expires or user.reset_expires < datetime.utcnow():
            flash("This password reset link is invalid or has expired.", "danger")
            return redirect(url_for("forgot_password"))
        if request.method == "POST":
            password = request.form.get("password") or ""
            confirm = request.form.get("confirm_password") or ""
            if len(password) < 8:
                flash("Password must be at least 8 characters.", "danger")
            elif password != confirm:
                flash("Passwords do not match.", "danger")
            else:
                user.set_password(password)
                user.reset_token = None
                user.reset_expires = None
                db.session.commit()
                audit("Password reset", "User", user.id)
                flash("Password updated. Please sign in.", "success")
                return redirect(url_for("login"))
        return render_template("reset_password.html", token=token)

    # -- period ------------------------------------------------------------
    @app.route("/period", methods=["POST"])
    @business_required
    def set_period():
        start = _parse_date(request.form.get("start"))
        end = _parse_date(request.form.get("end"))
        if not start or not end:
            flash("Please provide a valid date range.", "danger")
        elif start > end:
            flash("Start date must be before end date.", "danger")
        else:
            session["pr_start"] = start.isoformat()
            session["pr_end"] = end.isoformat()
            flash(f"Working period set to {period_label(start, end)}.", "success")
        return redirect(request.referrer or url_for("dashboard"))

    @app.route("/period/reset", methods=["POST"])
    @business_required
    def reset_period():
        session.pop("pr_start", None)
        session.pop("pr_end", None)
        flash("Working period reset to the active accounting period.", "success")
        return redirect(request.referrer or url_for("dashboard"))

    # -- dashboard ---------------------------------------------------------
    @app.route("/dashboard")
    @business_required
    def dashboard():
        business = get_business()
        start, end = period_range()
        summary = analytics.dashboard_summary(business.id, start, end)
        series = analytics.sales_expense_by_month(business.id, start, end)

        recent = (JournalEntry.query
                  .filter_by(business_id=business.id)
                  .order_by(JournalEntry.created_at.desc()).limit(8).all())
        drafts = (JournalEntry.query
                  .filter_by(business_id=business.id, status="draft")
                  .order_by(JournalEntry.created_at.desc()).limit(5).all())
        recent_adjustments = (Adjustment.query
                              .filter_by(business_id=business.id)
                              .order_by(Adjustment.created_at.desc()).limit(5).all())
        products = analytics.product_performance(business.id)[:6]
        counts = {
            "accounts": Account.query.filter_by(business_id=business.id).count(),
            "entries": JournalEntry.query.filter_by(business_id=business.id).count(),
            "posted": JournalEntry.query.filter_by(business_id=business.id,
                                                   status="posted").count(),
            "adjustments": Adjustment.query.filter_by(business_id=business.id).count(),
        }
        # ---- previous equal-length period: growth chips only when data exists
        span = (end - start).days + 1
        prev_end = start - timedelta(days=1)
        prev_start = prev_end - timedelta(days=span - 1)
        previous = analytics.dashboard_summary(business.id, prev_start, prev_end)
        growth = {}
        if previous["has_data"]:
            for key in ("total_income", "total_expenses", "gross_profit", "net_profit",
                        "cash_balance", "receivable", "payable"):
                value = summary[key]
                base = previous[key]
                if key in ("gross_profit",) and not summary["is_gross_profit"]:
                    value = -summary["gross_loss"]
                    base = -previous["gross_loss"] if not previous["is_gross_profit"] \
                        else previous["gross_profit"]
                if key == "net_profit" and not summary["is_profit"]:
                    value = -summary["net_loss"]
                    base = -previous["net_loss"] if not previous["is_profit"] \
                        else previous["net_profit"]
                growth[key] = analytics.growth(value, base)

        # ---- expense analysis (share of total expenses by sub-category)
        expense_balances = account_balances(business.id, start, end, include_adjustments=True)
        buckets = {}
        for row in expense_balances.values():
            account = row["account"]
            if account.category != "Expenses":
                continue
            amount = row["debit_balance"] - row["credit_balance"]
            if amount <= 0:
                continue
            label = account.subcategory_label or account.name
            buckets[label] = buckets.get(label, ZERO) + amount
        ordered = sorted(buckets.items(), key=lambda item: item[1], reverse=True)
        top, rest = ordered[:4], ordered[4:]
        if rest:
            top.append(("Other", sum((amount for _, amount in rest), ZERO)))
        expense_total = sum((amount for _, amount in top), ZERO)
        expense_breakdown = [
            {"label": label,
             "amount": money(amount),
             "percent": money(amount / expense_total * 100) if expense_total else ZERO}
            for label, amount in top
        ]

        chart_data = {
            "labels": series["labels"],
            "sales": series["sales"],
            "income": series["income"],
            "expenses": series["expenses"],
            "profit": series["profit"],
            "products": [p["name"] for p in products],
            "product_revenue": [float(p["revenue"]) for p in products],
            "product_profit": [float(p["profit"]) for p in products],
            "expense_labels": [row["label"] for row in expense_breakdown],
            "expense_values": [float(row["amount"]) for row in expense_breakdown],
            "summary": {
                "income": float(summary["total_income"]),
                "expenses": float(summary["total_expenses"]),
                "assets": float(summary["total_assets"]),
                "liabilities": float(summary["total_liabilities"]),
            },
        }
        return render_template("dashboard.html", summary=summary, chart_data=chart_data,
                               recent=recent, drafts=drafts,
                               recent_adjustments=recent_adjustments, counts=counts,
                               products=products, growth=growth,
                               expense_breakdown=expense_breakdown,
                               previous=previous, previous_label=period_label(prev_start, prev_end),
                               previous_start=prev_start, previous_end=prev_end,
                               user_first_name=(current_user().name or "there").split(" ")[0])

    def _md5(path):
        try:
            import hashlib
            with open(path, "rb") as fh:
                return hashlib.md5(fh.read()).hexdigest()
        except Exception:
            return ""

    # -- robots.txt --------------------------------------------------------
    @app.route("/robots.txt")
    def robots_txt():
        """Keep the administrator area out of search engines."""
        body = ("User-agent: *\n"
                "Disallow: /login\n"
                "Disallow: /register\n"
                "Disallow: /forgot-password\n"
                "Disallow: /reset-password\n"
                "Allow: /\n")
        return app.response_class(body, mimetype="text/plain")

    # -- deployment diagnostics --------------------------------------------
    @app.route("/healthz")
    def healthz():
        """Public, read-only facts about this instance (used to verify deploys)."""
        import config as cfg
        from models import JournalEntry
        bundle = os.path.join(cfg.BASE_DIR, cfg.DB_FILENAME)
        target = os.path.join(cfg.DATA_DIR, cfg.DB_FILENAME)
        payload = {
            "app": app.config.get("APP_NAME", "MIZAN"),
            "serverless": cfg.IS_SERVERLESS,
            "data_dir": cfg.DATA_DIR,
            "db_target": target,
            "db_target_exists": os.path.exists(target),
            "db_target_bytes": os.path.getsize(target) if os.path.exists(target) else 0,
            "bundle_db": bundle,
            "bundle_db_exists": os.path.exists(bundle),
            "bundle_db_bytes": os.path.getsize(bundle) if os.path.exists(bundle) else 0,
            "seed_from_bundle": cfg.SEED_FROM_BUNDLE,
            "bootstrap": BOOTSTRAP_REPORT,
            "db_kind": ("libsql" if str(app.config.get("SQLALCHEMY_DATABASE_URI", "")).startswith("sqlite+libsql")
                        else "postgres" if str(app.config.get("SQLALCHEMY_DATABASE_URI", "")).startswith("postgresql")
                        else "sqlite"),
            "commit": os.environ.get("VERCEL_GIT_COMMIT_SHA", "")[:12],
            "bundle_db_md5": _md5(bundle),
            "db_target_md5": _md5(target),
        }
        try:
            from models import User
            payload["users"] = User.query.count()
            payload["vouchers"] = JournalEntry.query.count()
        except Exception as exc:                        # pragma: no cover
            payload["db_error"] = str(exc)
        return jsonify(payload)

    # -- global search -----------------------------------------------------
    @app.route("/search")
    @login_required
    def search():
        """Search accounts, vouchers and products of the signed-in business."""
        business = get_business()
        query = (request.args.get("q") or "").strip()
        accounts_found, vouchers_found, products_found = [], [], []
        if len(query) >= 2:
            like = f"%{query}%"
            accounts_found = (Account.query
                              .filter(Account.business_id == business.id,
                                      or_(Account.code.ilike(like),
                                          Account.name.ilike(like),
                                          Account.subcategory.ilike(like)))
                              .order_by(Account.code).limit(25).all())
            vouchers_found = (JournalEntry.query
                              .filter(JournalEntry.business_id == business.id,
                                      or_(JournalEntry.voucher_no.ilike(like),
                                          JournalEntry.description.ilike(like),
                                          JournalEntry.narration.ilike(like),
                                          JournalEntry.reference.ilike(like)))
                              .order_by(JournalEntry.entry_date.desc()).limit(25).all())
            products_found = (Product.query
                              .filter(Product.business_id == business.id,
                                      or_(Product.code.ilike(like),
                                          Product.name.ilike(like),
                                          Product.category.ilike(like)))
                              .order_by(Product.code).limit(25).all())
        return render_template("search.html", q=query,
                               accounts_found=accounts_found,
                               vouchers_found=vouchers_found,
                               products_found=products_found,
                               total=len(accounts_found) + len(vouchers_found)
                                     + len(products_found))

    # -- business profile --------------------------------------------------
    @app.route("/business", methods=["GET", "POST"])
    @login_required
    def business_profile():
        business = get_business()
        if request.method == "POST":
            previous = {"name": business.name, "owner_name": business.owner_name,
                        "currency": business.currency}
            name = (request.form.get("name") or "").strip()
            if not name:
                flash("Business name is required.", "danger")
                return render_template("business_profile.html", business=business)
            fy_start = _parse_date(request.form.get("fy_start"))
            fy_end = _parse_date(request.form.get("fy_end"))
            if not fy_start or not fy_end or fy_start > fy_end:
                flash("Please provide a valid financial year start and end date.", "danger")
                return render_template("business_profile.html", business=business)
            try:
                logo = save_upload(request.files.get("logo"), "logos",
                                   {"png", "jpg", "jpeg", "webp", "gif"})
                if logo:
                    business.logo = logo
            except ValueError as exc:
                flash(str(exc), "danger")
                return render_template("business_profile.html", business=business)

            business.name = name
            business.owner_name = (request.form.get("owner_name") or "").strip()
            business.address = (request.form.get("address") or "").strip()
            business.phone = (request.form.get("phone") or "").strip()
            business.email = (request.form.get("email") or "").strip()
            business.business_type = (request.form.get("business_type") or "").strip()
            business.currency = (request.form.get("currency") or "PKR").strip()
            business.fy_start = fy_start
            business.fy_end = fy_end
            business.accounting_method = request.form.get("accounting_method") or "Accrual"
            business.description = (request.form.get("description") or "").strip()
            db.session.commit()
            audit("Business profile updated", "Business", business.id, previous,
                  {"name": business.name})
            flash("Business profile saved.", "success")
            return redirect(url_for("business_profile"))
        periods = (AccountingPeriod.query.filter_by(business_id=business.id)
                   .order_by(AccountingPeriod.start_date).all())
        return render_template("business_profile.html", business=business, periods=periods,
                               **profile_extra_context(business))

    @app.route("/business/switch", methods=["POST"])
    @login_required
    def business_switch():
        """Open another business (a login can own as many as it likes)."""
        user = current_user()
        wanted = request.form.get("business_id") or ""
        for business in user_businesses(user):
            if str(business.id) == wanted:
                session["business_id"] = str(business.id)
                session.pop("branch_id", None)          # each business has its own branches
                db.session.commit()
                flash(f"Switched to {business.name or 'the new business'}.", "success")
                break
        else:
            flash("That business is not on your account.", "danger")
        return redirect(request.form.get("next") or url_for("dashboard"))

    @app.route("/business/new", methods=["GET", "POST"])
    @login_required
    @require("manage_businesses")
    def business_new():
        """Create an additional business - its own chart, period and head office."""
        user = current_user()
        if request.method == "POST":
            name = (request.form.get("name") or "").strip()
            if not name:
                flash("Every business needs a name.", "warning")
                return render_template("business_new.html", form=request.form)
            clash = [b for b in user_businesses(user)
                     if (b.name or "").strip().lower() == name.lower()]
            if clash:
                flash(f'You already keep the books of a business called "{clash[0].name}". '
                      "Pick a different name so the two sets of accounts stay apart.",
                      "warning")
                return render_template("business_new.html", form=request.form)
            fy_start = _parse_date(request.form.get("fy_start")) or date(2026, 1, 1)
            fy_end = _parse_date(request.form.get("fy_end")) or date(2026, 12, 31)
            if fy_start > fy_end:
                flash("The financial year must start before it ends.", "danger")
                return render_template("business_new.html", form=request.form)
            try:
                logo = save_upload(request.files.get("logo"), "logos",
                                   {"png", "jpg", "jpeg", "webp", "gif"})
            except ValueError as exc:
                flash(str(exc), "danger")
                return render_template("business_new.html", form=request.form)

            business = Business(
                user_id=user.id,
                name=name,
                owner_name=(request.form.get("owner_name") or "").strip(),
                logo=logo,
                address=(request.form.get("address") or "").strip(),
                phone=(request.form.get("phone") or "").strip(),
                email=(request.form.get("email") or "").strip(),
                business_type=(request.form.get("business_type") or "").strip(),
                currency=(request.form.get("currency") or "PKR").strip().upper()[:8],
                fy_start=fy_start, fy_end=fy_end,
                accounting_method=request.form.get("accounting_method") or "Accrual",
                description=(request.form.get("description") or "").strip(),
            )
            db.session.add(business)
            db.session.flush()
            db.session.add(AccountingPeriod(
                business_id=business.id,
                label=period_label(fy_start, fy_end),
                kind="Yearly", start_date=fy_start, end_date=fy_end, is_active=True))
            started = starting_chart(business)
            branch = Branch(business_id=business.id, code="HO", name="Head Office",
                            country=(request.form.get("country") or "Pakistan").strip(),
                            city=(request.form.get("city") or "").strip() or None,
                            currency=business.currency, is_hq=True,
                            manager_name=business.owner_name, phone=business.phone)
            db.session.add(branch)
            db.session.commit()
            audit("Business created", "Business", business.id,
                  new={"name": business.name, "accounts": started})
            session["business_id"] = str(business.id)
            session.pop("branch_id", None)

            # optional: give this new set of books its own login as well
            login_email = (request.form.get("login_email") or "").strip().lower()
            login_password = (request.form.get("login_password") or "").strip()
            if login_email or login_password:
                problem = None
                if "@" not in login_email or len(login_email) < 6:
                    problem = "Enter a valid e-mail for the new login, or leave it empty."
                elif len(login_password) < 8:
                    problem = ("The password for the new login needs at least 8 "
                               "characters (the business itself was created).")
                elif User.query.filter_by(email=login_email).first():
                    problem = f"{login_email} already has a login (the business itself was created)."
                if problem:
                    flash(f"{business.name} is ready, but the login was not created. "
                          f"{problem}", "warning")
                    return redirect(url_for("business_profile") + "#my-businesses")
                member = User(name=business.owner_name or business.name,
                              email=login_email, role=ROLE_MANAGER,
                              business_id=business.id, is_active=True)
                member.set_password(login_password)
                db.session.add(member)
                db.session.flush()
                db.session.add(UserSettings(user_id=member.id))
                db.session.commit()
                audit("Business login created", "User", member.id,
                      new={"email": login_email, "business": business.name})
                session["login_slip"] = deliver_login(
                    name=member.name, email=member.email, password=login_password,
                    role=member.role, business=business.name,
                    base_url=request.host_url) | {"kind": "business"}
                flash(f"{business.name} is ready - {started} accounts, one accounting "
                      f"period, a head office branch and its own login.", "success")
                return redirect(url_for("login_details"))

            flash(f"{business.name} is ready - {started} accounts, one accounting "
                  f"period and a head office branch were created for it.", "success")
            return redirect(url_for("business_profile"))
        return render_template("business_new.html", form={})

    @app.route("/business/logo/remove", methods=["POST"])
    @login_required
    def remove_business_logo():
        """Remove the uploaded logo only — every other business field is untouched."""
        business = get_business()
        if not business.logo:
            flash("There is no logo to remove.", "info")
            return redirect(url_for("business_profile"))
        previous_logo = business.logo
        business.logo = None
        db.session.commit()
        audit("Business logo removed", "Business", business.id,
              previous={"logo": previous_logo})
        flash("Business logo removed. Reports will use the plain letterhead.", "success")
        return redirect(url_for("business_profile"))

    @app.route("/business/periods", methods=["POST"])
    @business_required
    def add_period():
        business = get_business()
        label = (request.form.get("label") or "").strip()
        start = _parse_date(request.form.get("start_date"))
        end = _parse_date(request.form.get("end_date"))
        kind = request.form.get("kind") or "Custom"
        if not label or not start or not end or start > end:
            flash("Period label and a valid date range are required.", "danger")
            return redirect(url_for("business_profile"))
        if AccountingPeriod.query.filter_by(business_id=business.id, label=label).first():
            flash("A period with that label already exists.", "danger")
            return redirect(url_for("business_profile"))
        db.session.add(AccountingPeriod(business_id=business.id, label=label, kind=kind,
                                        start_date=start, end_date=end, is_active=False))
        db.session.commit()
        audit("Accounting period created", "AccountingPeriod", None, new={"label": label})
        flash(f"Accounting period '{label}' created.", "success")
        return redirect(url_for("business_profile"))

    @app.route("/business/periods/<int:period_id>/activate", methods=["POST"])
    @business_required
    def activate_period(period_id):
        business = get_business()
        for p in business.periods:
            p.is_active = (p.id == period_id)
        db.session.commit()
        session.pop("pr_start", None)
        session.pop("pr_end", None)
        flash("Active accounting period updated.", "success")
        return redirect(url_for("business_profile"))

    @app.route("/business/periods/<int:period_id>/delete", methods=["POST"])
    @business_required
    def delete_period(period_id):
        business = get_business()
        period = AccountingPeriod.query.filter_by(id=period_id,
                                                  business_id=business.id).first_or_404()
        if period.is_active:
            flash("The active period cannot be deleted.", "danger")
            return redirect(url_for("business_profile"))
        db.session.delete(period)
        db.session.commit()
        flash("Accounting period deleted.", "success")
        return redirect(url_for("business_profile"))

    # -- chart of accounts -------------------------------------------------
    @app.route("/accounts")
    @business_required
    def accounts():
        business = get_business()
        category = request.args.get("category") or ""
        search = (request.args.get("q") or "").strip().lower()
        status = request.args.get("status") or ""
        query = Account.query.filter_by(business_id=business.id)
        if category:
            query = query.filter_by(category=category)
        if status == "active":
            query = query.filter_by(is_active=True)
        elif status == "inactive":
            query = query.filter_by(is_active=False)
        items = query.order_by(Account.code).all()
        if search:
            items = [a for a in items
                     if search in a.name.lower() or search in a.code.lower()
                     or search in (a.description or "").lower()]
        balances = account_balances(business.id, *period_range(), include_adjustments=True)
        totals = {a.id: balances.get(a.id, {}).get("net", ZERO) for a in items}
        return render_template("accounts.html", accounts=items, balances=totals,
                               category=category, search=search, status=status)

    @app.route("/accounts/new", methods=["POST"])
    @business_required
    def account_create():
        business = get_business()
        data = request.form
        code = (data.get("code") or "").strip()
        name = (data.get("name") or "").strip()
        category = data.get("category")
        subcategory = data.get("subcategory")
        if not code or not name:
            flash("Account code and name are required.", "danger")
            return redirect(url_for("accounts"))
        if category not in CATEGORIES:
            flash("Please select a valid account category.", "danger")
            return redirect(url_for("accounts"))
        if not subcategory or SUBCATEGORIES.get(subcategory, ("", None))[1] != category:
            flash("Please select a valid subcategory for the chosen category.", "danger")
            return redirect(url_for("accounts"))
        if Account.query.filter_by(business_id=business.id, code=code).first():
            flash(f"Account code {code} already exists. Codes must be unique.", "danger")
            return redirect(url_for("accounts"))
        try:
            od = safe_amount(data.get("opening_debit"), "Opening debit")
            oc = safe_amount(data.get("opening_credit"), "Opening credit")
        except ValueError as exc:
            flash(str(exc), "danger")
            return redirect(url_for("accounts"))
        if od and oc:
            flash("Enter either an opening debit or an opening credit, not both.", "danger")
            return redirect(url_for("accounts"))
        account = Account(business_id=business.id, code=code, name=name,
                          category=category, subcategory=subcategory,
                          normal_balance=NORMAL_BALANCE[category],
                          opening_debit=od, opening_credit=oc,
                          description=(data.get("description") or "").strip(),
                          is_active=data.get("is_active", "on") == "on")
        db.session.add(account)
        db.session.commit()
        audit("Account created", "Account", account.id, new={"code": code, "name": name})
        flash(f"Account '{name}' created.", "success")
        return redirect(url_for("accounts"))

    @app.route("/accounts/<int:account_id>/edit", methods=["POST"])
    @business_required
    def account_edit(account_id):
        business = get_business()
        account = Account.query.filter_by(id=account_id,
                                         business_id=business.id).first_or_404()
        data = request.form
        previous = {"code": account.code, "name": account.name,
                    "opening_debit": str(account.opening_debit),
                    "opening_credit": str(account.opening_credit)}
        code = (data.get("code") or "").strip()
        name = (data.get("name") or "").strip()
        category = data.get("category")
        subcategory = data.get("subcategory")
        if not code or not name or category not in CATEGORIES:
            flash("Account code, name and a valid category are required.", "danger")
            return redirect(url_for("accounts"))
        if not subcategory or SUBCATEGORIES.get(subcategory, ("", None))[1] != category:
            flash("Please select a valid subcategory for the chosen category.", "danger")
            return redirect(url_for("accounts"))
        clash = Account.query.filter(Account.business_id == business.id,
                                     Account.code == code,
                                     Account.id != account.id).first()
        if clash:
            flash(f"Account code {code} is already used by another account.", "danger")
            return redirect(url_for("accounts"))
        if category != account.category:
            used = JournalLine.query.filter_by(account_id=account.id).count()
            if used:
                flash("The category cannot be changed because this account already has "
                      "posted transactions.", "danger")
                return redirect(url_for("accounts"))
        try:
            od = safe_amount(data.get("opening_debit"), "Opening debit")
            oc = safe_amount(data.get("opening_credit"), "Opening credit")
        except ValueError as exc:
            flash(str(exc), "danger")
            return redirect(url_for("accounts"))
        if od and oc:
            flash("Enter either an opening debit or an opening credit, not both.", "danger")
            return redirect(url_for("accounts"))
        account.code, account.name = code, name
        account.category, account.subcategory = category, subcategory
        account.normal_balance = NORMAL_BALANCE[category]
        account.opening_debit, account.opening_credit = od, oc
        account.description = (data.get("description") or "").strip()
        account.is_active = data.get("is_active", "on") == "on"
        db.session.commit()
        audit("Account updated", "Account", account.id, previous,
              {"code": code, "name": name})
        flash("Account updated.", "success")
        return redirect(url_for("accounts"))

    @app.route("/accounts/<int:account_id>/toggle", methods=["POST"])
    @business_required
    def account_toggle(account_id):
        business = get_business()
        account = Account.query.filter_by(id=account_id,
                                         business_id=business.id).first_or_404()
        account.is_active = not account.is_active
        db.session.commit()
        audit("Account status changed", "Account", account.id,
              {"is_active": not account.is_active}, {"is_active": account.is_active})
        flash(f"Account '{account.name}' is now "
              f"{'active' if account.is_active else 'inactive'}.", "success")
        return redirect(url_for("accounts"))

    def _per_page_arg(raw, default=100, allowed=(20, 50, 100, 250, 500)):
        """Page size from the query string, clamped to a sane allowed value."""
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return default
        if value in allowed:
            return value
        return min(allowed, key=lambda option: abs(option - value))

    @app.route("/accounts/load-default", methods=["POST"])
    @business_required
    def load_default_accounts():
        business = get_business()
        created = 0
        for code, name, category, sub in DEFAULT_CHART:
            if Account.query.filter_by(business_id=business.id, code=code).first():
                continue
            db.session.add(Account(business_id=business.id, code=code, name=name,
                                   category=category, subcategory=sub,
                                   normal_balance=NORMAL_BALANCE[category]))
            created += 1
        db.session.commit()
        audit("Standard chart of accounts loaded", "Account", None,
              new={"accounts_created": created})
        flash(f"{created} standard accounts added. Edit them to match your business.", "success")
        return redirect(url_for("accounts"))

    # -- transactions ------------------------------------------------------
    @app.route("/transactions")
    @business_required
    def transactions():
        business = get_business()
        page = max(1, int(request.args.get("page", 1) or 1))
        # how many vouchers to show at once - up to 500, the largest page the
        # list is allowed to render (phone users can pick a smaller size)
        per_page = _per_page_arg(request.args.get("per_page"), default=500,
                                 allowed=(20, 50, 100, 250, 500))
        query = JournalEntry.query.filter_by(business_id=business.id)
        start = _parse_date(request.args.get("start"))
        end = _parse_date(request.args.get("end"))
        status = request.args.get("status") or ""
        entry_type = request.args.get("type") or ""
        account_id = request.args.get("account_id", type=int)
        search = (request.args.get("q") or "").strip()
        if start:
            query = query.filter(JournalEntry.entry_date >= start)
        if end:
            query = query.filter(JournalEntry.entry_date <= end)
        if status:
            query = query.filter(JournalEntry.status == status)
        if entry_type:
            query = query.filter(JournalEntry.entry_type == entry_type)
        if search:
            query = query.filter(db.or_(JournalEntry.voucher_no.ilike(f"%{search}%"),
                                        JournalEntry.description.ilike(f"%{search}%"),
                                        JournalEntry.narration.ilike(f"%{search}%")))
        if account_id:
            query = query.join(JournalLine).filter(JournalLine.account_id == account_id)
        total = query.distinct().count()
        items = (query.distinct().order_by(JournalEntry.entry_date.desc(),
                                           JournalEntry.id.desc())
                 .offset((page - 1) * per_page).limit(per_page).all())
        accounts_list = (Account.query.filter_by(business_id=business.id)
                         .order_by(Account.code).all())
        pagination = Pagination(items, page, per_page, total)
        return render_template("transactions.html", pagination=pagination, items=items,
                               accounts=accounts_list, status=status, entry_type=entry_type,
                               account_id=account_id, search=search,
                               start=start, end=end, per_page=per_page,
                               per_page_choices=(20, 50, 100, 250, 500))

    @app.route("/transactions/new", methods=["GET", "POST"])
    @business_required
    def transaction_new():
        business = get_business()
        # businesses created before the chart was seeded (or emptied by hand)
        # would otherwise show an empty account picker - load the standard chart
        if not Account.query.filter_by(business_id=business.id).first():
            created = starting_chart(business)
            db.session.commit()
            audit("Standard chart of accounts loaded", "Account", None,
                  new={"accounts_created": created, "reason": "voucher form opened"})
            flash(f"{created} standard accounts were loaded for "
                  f"{business.name or 'your business'} so you can post right away.",
                  "info")
        accounts_list = (Account.query.filter_by(business_id=business.id, is_active=True)
                         .order_by(Account.code).all())
        if request.method == "POST":
            rows = []
            for i in range(1, 41):
                rows.append({"account_id": request.form.get(f"account_id_{i}"),
                             "debit": request.form.get(f"debit_{i}"),
                             "credit": request.form.get(f"credit_{i}"),
                             "description": request.form.get(f"description_{i}")})
            data = {
                "voucher_no": request.form.get("voucher_no"),
                "entry_date": request.form.get("entry_date"),
                "entry_type": request.form.get("entry_type"),
                "description": request.form.get("description"),
                "narration": request.form.get("narration"),
                "reference": request.form.get("reference"),
            }
            branch_id = request.form.get("branch_id", type=int) or \
                (current_branch(business).id if current_branch(business) else None)
            action = request.form.get("action", "post")
            wanted = "post_voucher" if action != "draft" else "create_voucher"
            if not can(current_user(), wanted):
                flash(f"Your role ({role_of(current_user())}) cannot "
                      f"{'post' if wanted == 'post_voucher' else 'create'} vouchers.",
                      "danger")
                return redirect(url_for("transactions"))

            # look at the whole voucher before touching the books, so the user
            # sees every problem at once instead of one per attempt
            checks = validate_voucher(business, data, rows)
            if not checks["ok"]:
                checks["attempted"] = True
                context = _voucher_entry_context(business, accounts_list)
                return render_template(
                    "transaction_entry.html", accounts=accounts_list, form=request.form,
                    entry=None, issues=checks,
                    suggested_no=journal_engine.next_voucher_no(business.id),
                    default_date=default_entry_date(), **context)
            try:
                attachment = save_upload(request.files.get("attachment"), "attachments")
                if attachment:
                    data["attachment"] = attachment
                status = "draft" if action == "draft" else "posted"
                entry = journal_engine.create_entry(
                    business.id, current_user().id, data, rows, status=status,
                    period_id=(business.active_period().id if business.active_period() else None))
                if branch_id:
                    entry.branch_id = branch_id
                    db.session.commit()
                audit("Transaction created", "JournalEntry", entry.id, new={
                    "voucher_no": entry.voucher_no, "amount": str(entry.total_debit),
                    "status": entry.status})
                if entry.status == "draft":
                    flash(f"Draft {entry.voucher_no} saved. Post it when you are ready.",
                          "success")
                else:
                    flash(f"{entry.voucher_no} posted successfully "
                          f"(Dr {entry.total_debit} = Cr {entry.total_credit}).", "success")
                return redirect(url_for("transaction_view", entry_id=entry.id))
            except (JournalError, ValueError) as exc:
                db.session.rollback()
                flash(str(exc), "danger")
                checks = validate_voucher(business, data, rows)
                checks["errors"].insert(0, {"level": "error", "title": "The books refused this voucher",
                                            "message": str(exc), "field": None, "hint": None})
                checks["ok"] = False
                voucher_templates, expense_accounts = _build_voucher_templates(accounts_list)
                products_list = (Product.query.filter_by(business_id=business.id,
                                                         is_active=True)
                                 .order_by(Product.name).all())
                return render_template("transaction_entry.html", accounts=accounts_list,
                                       form=request.form, entry=None, issues=checks,
                                       voucher_templates=voucher_templates,
                                       expense_accounts=expense_accounts,
                                       products=products_list,
                                       suggested_no=journal_engine.next_voucher_no(business.id),
                                       default_date=default_entry_date())
        voucher_templates, expense_accounts = _build_voucher_templates(accounts_list)
        products_list = (Product.query.filter_by(business_id=business.id, is_active=True)
                         .order_by(Product.name).all())
        return render_template("transaction_entry.html", accounts=accounts_list, form={},
                               entry=None,
                               voucher_templates=voucher_templates,
                               expense_accounts=expense_accounts,
                               products=products_list,
                               suggested_no=journal_engine.next_voucher_no(business.id),
                               default_date=default_entry_date())

    @app.route("/transactions/<int:entry_id>")
    @business_required
    def transaction_view(entry_id):
        business = get_business()
        entry = JournalEntry.query.filter_by(id=entry_id,
                                             business_id=business.id).first_or_404()
        accounts_map = {a.id: a for a in
                        Account.query.filter_by(business_id=business.id).all()}
        reversal = JournalEntry.query.filter_by(business_id=business.id,
                                                reversal_of_id=entry.id).first()
        return render_template("transaction_view.html", entry=entry,
                               accounts=accounts_map, reversal=reversal)

    @app.route("/transactions/<int:entry_id>/edit", methods=["GET", "POST"])
    @business_required
    def transaction_edit(entry_id):
        business = get_business()
        entry = JournalEntry.query.filter_by(id=entry_id,
                                             business_id=business.id).first_or_404()
        if entry.status != "draft":
            flash("Posted vouchers cannot be edited. Post a reversal entry instead.", "warning")
            return redirect(url_for("transaction_view", entry_id=entry.id))
        if request.method == "POST":
            rows = []
            for i in range(1, max(21, len(entry.lines) + 6)):
                rows.append({"account_id": request.form.get(f"account_id_{i}"),
                             "debit": request.form.get(f"debit_{i}"),
                             "credit": request.form.get(f"credit_{i}"),
                             "description": request.form.get(f"description_{i}")})
            data = {
                "voucher_no": request.form.get("voucher_no"),
                "entry_date": request.form.get("entry_date"),
                "entry_type": request.form.get("entry_type"),
                "description": request.form.get("description"),
                "narration": request.form.get("narration"),
                "reference": request.form.get("reference"),
            }
            try:
                journal_engine.update_draft(entry, data, rows)
                audit("Draft transaction updated", "JournalEntry", entry.id,
                      new={"voucher_no": entry.voucher_no})
                if request.form.get("action") == "post":
                    journal_engine.post_draft(entry)
                    audit("Transaction posted", "JournalEntry", entry.id,
                          new={"status": "posted"})
                    flash(f"{entry.voucher_no} posted successfully.", "success")
                else:
                    flash("Draft updated.", "success")
                return redirect(url_for("transaction_view", entry_id=entry.id))
            except (JournalError, ValueError) as exc:
                db.session.rollback()
                flash(str(exc), "danger")
        accounts_list = (Account.query.filter_by(business_id=business.id, is_active=True)
                         .order_by(Account.code).all())
        return render_template("transaction_entry.html", accounts=accounts_list,
                               form={}, entry=entry, suggested_no=entry.voucher_no,
                               default_date=default_entry_date(),
                               **_voucher_entry_context(business, accounts_list))

    @app.route("/transactions/<int:entry_id>/post", methods=["POST"])
    @business_required
    def transaction_post(entry_id):
        business = get_business()
        entry = JournalEntry.query.filter_by(id=entry_id,
                                             business_id=business.id).first_or_404()
        try:
            journal_engine.post_draft(entry)
            audit("Transaction posted", "JournalEntry", entry.id, new={"status": "posted"})
            flash(f"{entry.voucher_no} posted.", "success")
        except JournalError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("transaction_view", entry_id=entry.id))

    @app.route("/transactions/delete", methods=["GET"])
    @business_required
    def transactions_delete():
        """Delete Transactions - the safe way to take an entry out of the books."""
        business = get_business()
        status = (request.args.get("status") or "all").lower()
        search = (request.args.get("q") or "").strip()
        branch_id = request.args.get("branch_id", type=int)

        query = JournalEntry.query.filter_by(business_id=business.id)
        if status == "draft":
            query = query.filter(JournalEntry.status == "draft")
        elif status == "posted":
            query = query.filter(JournalEntry.status == "posted")
        elif status == "deleted":
            query = query.filter(JournalEntry.status == "deleted")
        else:
            query = query.filter(JournalEntry.status.in_(["draft", "posted", "reversed"]))
        if search:
            like = f"%{search}%"
            query = query.filter(or_(JournalEntry.voucher_no.ilike(like),
                                     JournalEntry.description.ilike(like),
                                     JournalEntry.reference.ilike(like)))
        if branch_id:
            query = query.filter(JournalEntry.branch_id == branch_id)

        items = (query.order_by(JournalEntry.entry_date.desc(), JournalEntry.id.desc())
                 .limit(300).all())
        deleted_count = (JournalEntry.query
                         .filter_by(business_id=business.id, status="deleted").count())
        return render_template("transactions_delete.html", items=items, status=status,
                               search=search, branch_id=branch_id,
                               deleted_count=deleted_count)

    @app.route("/transactions/<int:entry_id>/delete", methods=["POST"])
    @business_required
    def transaction_delete(entry_id):
        business = get_business()
        entry = JournalEntry.query.filter_by(id=entry_id,
                                             business_id=business.id).first_or_404()
        back = request.form.get("next") or url_for("transactions_delete")
        user = current_user()
        try:
            voucher = entry.voucher_no
            if entry.status == "draft":
                if not can(user, "delete_draft"):
                    flash(f"Your role ({role_of(user)}) cannot delete vouchers. "
                          "Ask the business owner for Manager access.", "danger")
                    return redirect(back)
                journal_engine.delete_draft(entry)
                audit("Draft transaction deleted", "JournalEntry", entry_id,
                      previous={"voucher_no": voucher})
                flash(f"Draft {voucher} deleted.", "success")
                return redirect(back)
            # posted: keep the row for the audit trail, take it out of the books
            if not can(user, "delete_posted"):
                flash(f"Posted vouchers can only be deleted by a Manager. "
                      f"Your role is {role_of(user)} - you can reverse it instead.",
                      "danger")
                return redirect(back)
            if entry.status == "deleted":
                flash(f"{voucher} is already deleted.", "warning")
                return redirect(back)
            entry.status = "deleted"
            entry.voucher_no = f"{voucher}-DEL{entry.id}"
            db.session.commit()
            audit("Posted transaction deleted", "JournalEntry", entry_id,
                  previous={"voucher_no": voucher, "amount": str(entry.total_debit)},
                  new={"status": "deleted"})
            flash(f"{voucher} deleted. It no longer affects any report, and the "
                  f"audit log keeps a record of who removed it.", "success")
            return redirect(back)
        except JournalError as exc:
            flash(str(exc), "danger")
            return redirect(back)


    # ------------------------------------------------------------------
    # Branches (local and overseas)
    # ------------------------------------------------------------------
    @app.route("/branches/select", methods=["POST"])
    @business_required
    def branch_select():
        business = get_business()
        value = request.form.get("branch_id") or ""
        valid = {str(b.id) for b in branches_of(business)}
        if value in valid:
            session["branch_id"] = value
        else:
            session.pop("branch_id", None)
        return redirect(request.form.get("next") or request.referrer or
                        url_for("dashboard"))

    @app.route("/branches/add", methods=["POST"])
    @business_required
    @require("manage_branches")
    def branch_add():
        from models import Branch
        business = get_business()
        name = (request.form.get("name") or "").strip()
        if not name:
            flash("Give the branch a name first.", "warning")
            return redirect(url_for("business_profile") + "#branches")
        code = (request.form.get("code") or "").strip().upper()
        if not code:
            code = f"BR{Branch.query.filter_by(business_id=business.id).count() + 1:02d}"
        if Branch.query.filter_by(business_id=business.id, code=code).first():
            flash(f"Branch code {code} is already used.", "danger")
            return redirect(url_for("business_profile") + "#branches")
        branch = Branch(
            business_id=business.id, code=code, name=name,
            country=(request.form.get("country") or "").strip() or None,
            city=(request.form.get("city") or "").strip() or None,
            currency=(request.form.get("currency") or business.currency or "PKR").upper()[:8],
            manager_name=(request.form.get("manager_name") or "").strip() or None,
            phone=(request.form.get("phone") or "").strip() or None,
            notes=(request.form.get("notes") or "").strip() or None,
            is_hq=False)
        db.session.add(branch)
        db.session.commit()
        audit("Branch created", "Branch", branch.id, new={"name": branch.name,
                                                          "country": branch.country})
        flash(f"Branch {branch.name} added. It is available in the branch selector "
              f"and on every new voucher.", "success")
        return redirect(url_for("business_profile") + "#branches")

    @app.route("/branches/<int:branch_id>/update", methods=["POST"])
    @business_required
    @require("manage_branches")
    def branch_update(branch_id):
        from models import Branch
        business = get_business()
        branch = Branch.query.filter_by(id=branch_id,
                                        business_id=business.id).first_or_404()
        branch.name = (request.form.get("name") or branch.name).strip()
        branch.country = (request.form.get("country") or branch.country)
        branch.city = (request.form.get("city") or branch.city)
        branch.currency = (request.form.get("currency") or branch.currency).upper()[:8]
        branch.manager_name = (request.form.get("manager_name") or branch.manager_name)
        branch.phone = (request.form.get("phone") or branch.phone)
        db.session.commit()
        flash(f"Branch {branch.name} updated.", "success")
        return redirect(url_for("business_profile") + "#branches")

    @app.route("/branches/<int:branch_id>/toggle", methods=["POST"])
    @business_required
    @require("manage_branches")
    def branch_toggle(branch_id):
        from models import Branch
        business = get_business()
        branch = Branch.query.filter_by(id=branch_id,
                                        business_id=business.id).first_or_404()
        if branch.is_hq and branch.is_active:
            flash("The head office branch cannot be switched off.", "warning")
            return redirect(url_for("business_profile") + "#branches")
        branch.is_active = not branch.is_active
        db.session.commit()
        flash(f"{branch.name} {'activated' if branch.is_active else 'archived'}.",
              "success")
        return redirect(url_for("business_profile") + "#branches")

    # ------------------------------------------------------------------
    # Team & access (Manager vs Accountant vs Viewer)
    # ------------------------------------------------------------------
    @app.route("/team/add", methods=["POST"])
    @business_required
    @require("manage_team")
    def team_add():
        business = get_business()
        name = (request.form.get("name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = (request.form.get("password") or "").strip()
        role = (request.form.get("role") or ROLE_ACCOUNTANT)
        if role not in ROLES:
            role = ROLE_ACCOUNTANT
        if not name or not email or len(password) < 8:
            flash("Name, email and a password of at least 8 characters are required.",
                  "warning")
            return redirect(url_for("business_profile") + "#team")
        if User.query.filter_by(email=email).first():
            flash(f"{email} already has a login.", "danger")
            return redirect(url_for("business_profile") + "#team")
        member = User(name=name, email=email, role=role, business_id=business.id,
                      is_active=True)
        member.set_password(password)
        db.session.add(member)
        db.session.flush()
        db.session.add(UserSettings(user_id=member.id))
        db.session.commit()
        audit("Team member added", "User", member.id,
              new={"email": email, "role": role})
        session["login_slip"] = deliver_login(
            name=member.name, email=member.email, password=password, role=role,
            business=business.name, base_url=request.host_url) | {"kind": "team"}
        flash(f"{name} can now sign in as {role} inside "
              f"{business.name or 'your business'} — the sign-in details are below.",
              "success")
        return redirect(url_for("login_details"))

    @app.route("/team/<int:user_id>/role", methods=["POST"])
    @business_required
    @require("manage_team")
    def team_role(user_id):
        business = get_business()
        role = request.form.get("role")
        member = User.query.filter_by(id=user_id, business_id=business.id).first()
        if member is None or role not in ROLES:
            flash("That team member could not be updated.", "danger")
            return redirect(url_for("business_profile") + "#team")
        member.role = role
        db.session.commit()
        audit("Team role changed", "User", member.id, new={"role": role})
        flash(f"{member.name} is now {role}.", "success")
        return redirect(url_for("business_profile") + "#team")

    @app.route("/team/<int:user_id>/remove", methods=["POST"])
    @business_required
    @require("manage_team")
    def team_remove(user_id):
        business = get_business()
        member = User.query.filter_by(id=user_id, business_id=business.id).first()
        if member is None:
            flash("That team member no longer exists.", "warning")
            return redirect(url_for("business_profile") + "#team")
        member.is_active = False
        db.session.commit()
        audit("Team member deactivated", "User", member.id)
        flash(f"{member.name} can no longer sign in.", "success")
        return redirect(url_for("business_profile") + "#team")

    @app.route("/team/<int:user_id>/restore", methods=["POST"])
    @business_required
    @require("manage_team")
    def team_restore(user_id):
        business = get_business()
        member = User.query.filter_by(id=user_id, business_id=business.id,
                                      is_active=False).first()
        if member is None:
            flash("That login is no longer in this business.", "warning")
            return redirect(url_for("business_profile") + "#team")
        member.is_active = True
        db.session.commit()
        audit("Team member reactivated", "User", member.id)
        flash(f"{member.name} can sign in again.", "success")
        return redirect(url_for("business_profile") + "#team")

    @app.route("/transactions/<int:entry_id>/reverse", methods=["POST"])
    @business_required
    def transaction_reverse(entry_id):
        business = get_business()
        entry = JournalEntry.query.filter_by(id=entry_id,
                                             business_id=business.id).first_or_404()
        try:
            reason = (request.form.get("reason") or "").strip()
            reversal_date = _parse_date(request.form.get("reversal_date"))
            reversal = journal_engine.reverse_entry(entry, current_user().id, reason,
                                                    reversal_date)
            audit("Transaction reversed", "JournalEntry", entry.id,
                  previous={"voucher_no": entry.voucher_no},
                  new={"reversal": reversal.voucher_no, "reason": reason})
            flash(f"Reversal voucher {reversal.voucher_no} posted. "
                  f"Original {entry.voucher_no} marked as reversed.", "success")
        except JournalError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("transaction_view", entry_id=entry.id))

    @app.route("/transactions/<int:entry_id>/correct", methods=["GET", "POST"])
    @business_required
    def transaction_correct(entry_id):
        """Alter a posted voucher: reverses the original and posts the correction."""
        business = get_business()
        entry = JournalEntry.query.filter_by(id=entry_id,
                                            business_id=business.id).first_or_404()
        if entry.status != "posted":
            flash("Only posted vouchers can be corrected.", "warning")
            return redirect(url_for("transaction_view", entry_id=entry.id))
        accounts_list = (Account.query.filter_by(business_id=business.id, is_active=True)
                         .order_by(Account.code).all())
        if request.method == "POST":
            rows = []
            for i in range(1, max(21, len(entry.lines) + 6)):
                rows.append({"account_id": request.form.get(f"account_id_{i}"),
                             "debit": request.form.get(f"debit_{i}"),
                             "credit": request.form.get(f"credit_{i}"),
                             "description": request.form.get(f"description_{i}")})
            data = {"entry_date": request.form.get("entry_date"),
                    "entry_type": request.form.get("entry_type") or entry.entry_type,
                    "description": request.form.get("description"),
                    "narration": request.form.get("narration"),
                    "reference": request.form.get("reference")}
            try:
                reversal, corrected = journal_engine.correct_entry(
                    entry, current_user().id, data, rows)
                audit("Transaction corrected", "JournalEntry", entry.id,
                      previous={"voucher_no": entry.voucher_no},
                      new={"reversal": reversal.voucher_no,
                           "corrected": corrected.voucher_no})
                flash(f"{entry.voucher_no} reversed by {reversal.voucher_no} and the "
                      f"corrected voucher {corrected.voucher_no} posted. Every report "
                      f"now shows the corrected figures.", "success")
                return redirect(url_for("transaction_view", entry_id=corrected.id))
            except (JournalError, ValueError) as exc:
                db.session.flush()
                db.session.rollback()
                flash(str(exc), "danger")
        return render_template("transaction_entry.html", accounts=accounts_list,
                               form={}, entry=entry, suggested_no=entry.voucher_no,
                               mode="correct", page_title=f"Correct {entry.voucher_no}",
                               **_voucher_entry_context(business, accounts_list))

    # -- reports -----------------------------------------------------------
    @app.route("/journal")
    @business_required
    def journal():
        business = get_business()
        start, end = period_range()
        account_id = request.args.get("account_id", type=int)
        search = (request.args.get("q") or "").strip()
        data = journal_rows(business.id, start, end, account_id, search)
        accounts_list = (Account.query.filter_by(business_id=business.id)
                         .order_by(Account.code).all())
        return render_template("journal.html", data=data, accounts=accounts_list,
                               account_id=account_id, search=search)

    @app.route("/ledger")
    @business_required
    def ledger():
        business = get_business()
        start, end = period_range()
        accounts_list = (Account.query.filter_by(business_id=business.id)
                         .order_by(Account.code).all())
        account_id = request.args.get("account_id", type=int)

        # Opening the page with no account chosen used to leave an empty card on
        # screen. Pick the first account that actually has postings in the
        # business, so the ledger opens with real rows (and the dropdown shows
        # which account the figures belong to).
        if not account_id and accounts_list:
            in_use = {row[0] for row in
                      db.session.query(JournalLine.account_id)
                      .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
                      .filter(JournalEntry.business_id == business.id)
                      .distinct().all()}
            default = next((a for a in accounts_list if a.id in in_use), accounts_list[0])
            account_id = default.id

        account = None
        report = None
        if account_id:
            account = Account.query.filter_by(id=account_id,
                                              business_id=business.id).first_or_404()
            report = ledger_rows(business.id, account, start, end,
                                 include_adjustments=True, include_closing=True)
        return render_template("ledger.html", accounts=accounts_list, account=account,
                               report=report, account_id=account_id)

    @app.route("/trial-balance")
    @business_required
    def trial_balance_page():
        business = get_business()
        start, end = period_range()
        data = trial_balance(business.id, start, end)
        by_cat = {}
        for row in data["rows"]:
            by_cat.setdefault(row["category"], []).append(row)
        return render_template("trial_balance.html", data=data, by_cat=by_cat,
                               include_zero=request.args.get("zero") == "1")

    @app.route("/trial-balance/manual", methods=["GET", "POST"])
    @business_required
    def trial_balance_manual():
        """Enter or import a trial balance directly into opening balances."""
        business = get_business()
        preview = None
        if request.method == "POST":
            action = request.form.get("action", "preview")
            entries = []
            for i in range(1, 26):
                code = (request.form.get(f"code_{i}") or "").strip()
                debit = request.form.get(f"debit_{i}")
                credit = request.form.get(f"credit_{i}")
                if not code:
                    continue
                entries.append({"code": code,
                                "debit": safe_amount(debit) if debit else ZERO,
                                "credit": safe_amount(credit) if credit else ZERO})
            total_d = sum((e["debit"] for e in entries), ZERO)
            total_c = sum((e["credit"] for e in entries), ZERO)
            unknown = [e["code"] for e in entries if not
                       Account.query.filter_by(business_id=business.id,
                                               code=e["code"]).first()]
            preview = {"entries": entries, "total_debit": money(total_d),
                       "total_credit": money(total_c),
                       "difference": money(total_d - total_c),
                       "unknown": unknown,
                       "is_balanced": money(total_d) == money(total_c)}
            if action == "apply":
                if unknown:
                    flash("Unknown account codes: " + ", ".join(unknown)
                          + ". Create the accounts first.", "danger")
                elif money(total_d) != money(total_c):
                    flash("Cannot apply: the trial balance does not balance. "
                          f"Difference Rs. {money(total_d - total_c):,}.", "danger")
                else:
                    for e in entries:
                        acc = Account.query.filter_by(business_id=business.id,
                                                      code=e["code"]).first()
                        acc.opening_debit = e["debit"]
                        acc.opening_credit = e["credit"]
                    db.session.commit()
                    audit("Trial balance entered manually", "Account", None,
                          new={"accounts": len(entries), "total": str(money(total_d))})
                    flash(f"Opening balances saved for {len(entries)} accounts.", "success")
                    return redirect(url_for("trial_balance_page"))
        accounts_list = (Account.query.filter_by(business_id=business.id)
                         .order_by(Account.code).all())
        return render_template("trial_balance_manual.html", accounts=accounts_list,
                               preview=preview, rows=range(1, 26))

    @app.route("/adjustments")
    @business_required
    def adjustments():
        business = get_business()
        start, end = period_range()
        items = (Adjustment.query.filter_by(business_id=business.id)
                 .filter(Adjustment.adj_date >= start, Adjustment.adj_date <= end)
                 .order_by(Adjustment.adj_date.desc(), Adjustment.id.desc()).all())
        accounts_map = {a.id: a for a in
                        Account.query.filter_by(business_id=business.id).all()}
        total = sum((a.total_debit for a in items), ZERO)
        return render_template("adjustments.html", items=items, accounts=accounts_map,
                               total=money(total))

    @app.route("/adjustments/new", methods=["GET", "POST"])
    @business_required
    def adjustment_new():
        business = get_business()
        accounts_list = (Account.query.filter_by(business_id=business.id, is_active=True)
                         .order_by(Account.code).all())
        if request.method == "POST":
            rows = []
            for i in range(1, 11):
                rows.append({"account_id": request.form.get(f"account_id_{i}"),
                             "debit": request.form.get(f"debit_{i}"),
                             "credit": request.form.get(f"credit_{i}"),
                             "description": request.form.get(f"description_{i}")})
            data = {"adj_no": request.form.get("adj_no"),
                    "adj_date": request.form.get("adj_date"),
                    "kind": request.form.get("kind"),
                    "description": request.form.get("description"),
                    "narration": request.form.get("narration")}
            try:
                adj = adjustment_engine.create_adjustment(
                    business.id, current_user().id, data, rows,
                    status="draft" if request.form.get("action") == "draft" else "posted",
                    period_id=business.active_period().id if business.active_period() else None)
                audit("Adjustment created", "Adjustment", adj.id,
                      new={"adj_no": adj.adj_no, "amount": str(adj.total_debit)})
                flash(f"Adjustment {adj.adj_no} saved ({adj.status}).", "success")
                return redirect(url_for("adjustments"))
            except (JournalError, ValueError) as exc:
                db.session.rollback()
                flash(str(exc), "danger")
        suggested = journal_engine.next_voucher_no(business.id, prefix="ADJ-",
                                                   model=Adjustment, field="adj_no")
        return render_template("adjustment_form.html", accounts=accounts_list,
                               form=request.form, suggested_no=suggested,
                               guide=adjustment_engine.ADJUSTMENT_GUIDE,
                               line_rows=range(1, 11))

    @app.route("/adjustments/<int:adjustment_id>/post", methods=["POST"])
    @business_required
    def adjustment_post(adjustment_id):
        business = get_business()
        adj = Adjustment.query.filter_by(id=adjustment_id,
                                         business_id=business.id).first_or_404()
        try:
            adjustment_engine.post_adjustment(adj)
            audit("Adjustment posted", "Adjustment", adj.id, new={"status": "posted"})
            flash(f"Adjustment {adj.adj_no} posted.", "success")
        except JournalError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("adjustments"))

    @app.route("/adjustments/<int:adjustment_id>/delete", methods=["POST"])
    @business_required
    def adjustment_delete(adjustment_id):
        business = get_business()
        adj = Adjustment.query.filter_by(id=adjustment_id,
                                         business_id=business.id).first_or_404()
        try:
            no = adj.adj_no
            adjustment_engine.delete_adjustment(adj)
            audit("Adjustment deleted", "Adjustment", adjustment_id, previous={"adj_no": no})
            flash(f"Adjustment {no} deleted.", "success")
        except JournalError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("adjustments"))

    @app.route("/adjusted-trial-balance")
    @business_required
    def adjusted_trial_balance_page():
        business = get_business()
        start, end = period_range()
        data = adjusted_trial_balance(business.id, start, end)
        return render_template("adjusted_trial_balance.html", data=data)

    @app.route("/trading-account")
    @business_required
    def trading_account_page():
        business = get_business()
        start, end = period_range()
        data = trading_account(business.id, start, end)
        return render_template("trading_account.html", t=data)

    @app.route("/profit-loss")
    @business_required
    def profit_loss_page():
        business = get_business()
        start, end = period_range()
        bal = None
        t = trading_account(business.id, start, end)
        pl = profit_and_loss(business.id, start, end, trading=t)
        return render_template("profit_loss.html", pl=pl, t=t)

    @app.route("/balance-sheet")
    @business_required
    def balance_sheet_page():
        business = get_business()
        start, end = period_range()
        pl = profit_and_loss(business.id, start, end)
        bs = balance_sheet(business.id, start, end, pl=pl)
        return render_template("balance_sheet.html", bs=bs, pl=pl)

    @app.route("/closing-entries")
    @business_required
    def closing_entries_page():
        business = get_business()
        start, end = period_range()
        preview = closing_engine.preview_closing(business.id, start, end)
        entries = (ClosingEntry.query.filter_by(business_id=business.id)
                   .order_by(ClosingEntry.entry_date.desc()).all())
        accounts_map = {a.id: a for a in
                        Account.query.filter_by(business_id=business.id).all()}
        return render_template("closing_entries.html", preview=preview, entries=entries,
                               accounts=accounts_map)

    @app.route("/closing-entries/generate", methods=["POST"])
    @business_required
    def closing_generate():
        business = get_business()
        start, end = period_range()
        try:
            entry = closing_engine.create_closing_entry(
                business.id, current_user().id, start, end,
                entry_date=request.form.get("entry_date") or end,
                period_id=business.active_period().id if business.active_period() else None,
                description=request.form.get("description"))
            audit("Closing entry created", "ClosingEntry", entry.id,
                  new={"entry_no": entry.entry_no, "net": str(entry.net_result)})
            if request.form.get("action") == "post":
                closing_engine.post_closing_entry(entry)
                audit("Closing entry posted", "ClosingEntry", entry.id,
                      new={"status": "posted"})
                flash(f"Closing entry {entry.entry_no} posted. Temporary accounts are closed.",
                      "success")
            else:
                flash(f"Closing entry {entry.entry_no} saved as draft for review.", "success")
        except JournalError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("closing_entries_page"))

    @app.route("/closing-entries/<int:closing_id>/post", methods=["POST"])
    @business_required
    def closing_post(closing_id):
        business = get_business()
        entry = ClosingEntry.query.filter_by(id=closing_id,
                                             business_id=business.id).first_or_404()
        try:
            closing_engine.post_closing_entry(entry)
            audit("Closing entry posted", "ClosingEntry", entry.id, new={"status": "posted"})
            flash(f"Closing entry {entry.entry_no} posted.", "success")
        except JournalError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("closing_entries_page"))

    @app.route("/closing-entries/<int:closing_id>/delete", methods=["POST"])
    @business_required
    def closing_delete(closing_id):
        business = get_business()
        entry = ClosingEntry.query.filter_by(id=closing_id,
                                             business_id=business.id).first_or_404()
        try:
            closing_engine.delete_closing_entry(entry)
            audit("Closing entry deleted", "ClosingEntry", closing_id)
            flash("Closing entry draft deleted.", "success")
        except JournalError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("closing_entries_page"))

    @app.route("/post-closing-trial-balance")
    @business_required
    def post_closing_tb_page():
        business = get_business()
        start, end = period_range()
        data = post_closing_trial_balance(business.id, start, end)
        drafts = (ClosingEntry.query
                  .filter_by(business_id=business.id, status="draft")
                  .filter(ClosingEntry.entry_date >= start,
                          ClosingEntry.entry_date <= end)
                  .order_by(ClosingEntry.entry_date).all())
        return render_template("post_closing_trial_balance.html", data=data,
                               draft_closings=drafts)

    @app.route("/cash-flow")
    @business_required
    def cash_flow_page():
        business = get_business()
        start, end = period_range()
        data = cash_flow(business.id, start, end)
        return render_template("cash_flow.html", cf=data)

    @app.route("/analysis")
    @business_required
    def analysis_page():
        business = get_business()
        grain = request.args.get("grain") or "monthly"
        start = _parse_date(request.args.get("start"))
        end = _parse_date(request.args.get("end"))
        comparison = analytics.period_comparison(business.id, grain, start, end)
        annual = analytics.annual_analysis(business.id, start or end or date.today())
        series = analytics.sales_expense_by_month(
            business.id, min(comparison["start"], comparison["prev_start"]),
            max(comparison["end"], comparison["prev_end"]))
        chart = {
            "labels": series["labels"], "income": series["income"],
            "expenses": series["expenses"], "profit": series["profit"],
            "cur_label": comparison["label"], "prev_label": comparison["prev_label"],
            "cur_income": float(comparison["current"]["total_income"]),
            "cur_expenses": float(comparison["current"]["total_expenses"]),
            "prev_income": float(comparison["previous"]["total_income"]),
            "prev_expenses": float(comparison["previous"]["total_expenses"]),
        }
        return render_template("analysis.html", comparison=comparison, annual=annual,
                               chart=chart, grain=grain, series=series)

    @app.route("/api/charts/analysis")
    @business_required
    def api_analysis_charts():
        business = get_business()
        grain = request.args.get("grain") or "monthly"
        comparison = analytics.period_comparison(business.id, grain)
        series = analytics.sales_expense_by_month(business.id, comparison["prev_start"],
                                                  comparison["end"])
        return jsonify({"series": series,
                        "current": {k: str(v) for k, v in comparison["current"].items()
                                    if isinstance(v, Decimal)}})

    # -- assistant (local rules engine, transcripts stored in chat_messages) --
    def _chat_context():
        """Live figures for the assistant — only ever the caller's own business.

        The assistant answers from these numbers, so anything the dashboard or a
        report can show is injected here: profile, period, income statement,
        balance sheet totals, cash, stock, products, counts, latest activity.
        """
        ctx = {"business": None, "vouchers": None, "tb": None,
               "net_profit": None, "cash": None}
        business = get_business()
        if not business:
            return ctx
        start, end = period_range()
        ctx["business_id"] = business.id
        ctx["business"] = {
            "name": business.name,
            "owner": getattr(business, "owner_name", None),
            "type": getattr(business, "business_type", None),
            "address": getattr(business, "address", None),
            "phone": getattr(business, "phone", None),
            "email": getattr(business, "email", None),
            "currency": business.currency,
            "method": getattr(business, "accounting_method", None),
            "period": (f"{start.strftime('%d %b %Y')} – {end.strftime('%d %b %Y')}"
                       if start and end else None),
            "logo": bool(getattr(business, "logo", None)),
            "periods": len(business.periods) if hasattr(business, "periods") else None,
        }
        ctx["vouchers"] = (JournalEntry.query
                           .filter_by(business_id=business.id, status="posted").count())
        tb = trial_balance(business.id, start, end)
        ctx["tb"] = {"debit": tb["total_debit"], "credit": tb["total_credit"],
                     "balanced": tb["is_balanced"],
                     "accounts": len(tb.get("rows") or [])}
        try:
            summary = analytics.dashboard_summary(business.id, start, end)
            ctx["summary"] = {
                "revenue": summary["total_income"],
                "expenses": summary["total_expenses"],
                "gross_profit": (summary["gross_profit"] if summary["is_gross_profit"]
                                 else -summary["gross_loss"]),
                "net_profit": (summary["net_profit"] if summary["is_profit"]
                               else -summary["net_loss"]),
                "assets": summary["total_assets"],
                "liabilities": summary.get("total_liabilities"),
                "equity": summary.get("owner_capital"),
                "receivable": summary.get("receivable"),
                "payable": summary.get("payable"),
                "cash_balance": summary.get("cash_balance"),
                "has_data": summary.get("has_data"),
            }
            ctx["net_profit"] = ctx["summary"]["net_profit"]
            ctx["cash"] = ctx["summary"]["cash_balance"]
        except Exception:
            ctx["summary"] = None
        try:
            ctx["products"] = analytics.product_performance(business.id)[:5]
        except Exception:
            ctx["products"] = []
        try:
            ctx["counts"] = {
                "accounts": Account.query.filter_by(business_id=business.id).count(),
                "entries": JournalEntry.query.filter_by(business_id=business.id).count(),
                "posted": JournalEntry.query.filter_by(business_id=business.id,
                                                       status="posted").count(),
                "drafts": JournalEntry.query.filter_by(business_id=business.id,
                                                       status="draft").count(),
                "adjustments": Adjustment.query.filter_by(business_id=business.id).count(),
                "products": Product.query.filter_by(business_id=business.id).count(),
                "budgets": Budget.query.filter_by(business_id=business.id).count(),
            }
        except Exception:
            ctx["counts"] = None
        try:
            latest = (JournalEntry.query.filter_by(business_id=business.id)
                      .order_by(JournalEntry.id.desc()).first())
            ctx["latest_voucher"] = ({"no": latest.voucher_no,
                                      "date": latest.entry_date.strftime("%d %b %Y"),
                                      "amount": latest.total_debit,
                                      "type": latest.entry_type,
                                      "status": latest.status} if latest else None)
        except Exception:
            ctx["latest_voucher"] = None
        try:
            active = business.active_period()
            ctx["period_active"] = bool(active)
        except Exception:
            ctx["period_active"] = None
        if ctx["cash"] is None:
            try:
                ctx["cash"] = cash_balance(business.id, start, end)
            except Exception:
                pass
        return ctx

    @app.route("/api/chat", methods=["POST"])
    def api_chat():
        """Local assistant endpoint. No external AI service, no API key.

        POST {"message": "...", "session": "..."} -> JSON reply.
        Both the question and the answer are written to chat_messages so the
        conversation is auditable from the admin panel.
        """
        import chatbot as assistant

        payload = request.get_json(silent=True) or {}
        text = (payload.get("message") or "").strip()
        session_id = (payload.get("session") or "").strip()[:64]
        page = (payload.get("page") or "")[:120]
        if not text:
            return jsonify({"error": "empty message"}), 400
        if len(text) > 800:
            text = text[:800]
        if not session_id or not re.match(r"^[A-Za-z0-9_-]{8,64}$", session_id):
            session_id = secrets.token_urlsafe(16)

        ctx = _chat_context()
        user = current_user()
        result = assistant.answer(text, ctx)
        ip = request.headers.get("X-Forwarded-For", request.remote_addr or "")[:60]

        def _store(role, content, intent=None):
            db.session.add(ChatMessage(
                session_id=session_id, role=role, content=content[:4000],
                intent=intent, page=page,
                user_id=user.id if user else None,
                business_id=ctx.get("business_id"),
                ip_address=ip.split(",")[0].strip()))
        _store("user", text)
        _store("bot", result["reply"], result["intent"])
        db.session.commit()

        return jsonify({"reply": result["reply"], "intent": result["intent"],
                        "lang": result.get("lang", "en"),
                        "quick": result.get("quick", []), "session": session_id})

    @app.route("/api/chat/history")
    def api_chat_history():
        session_id = (request.args.get("session") or "")[:64]
        if not session_id:
            return jsonify({"messages": []})
        rows = (ChatMessage.query.filter_by(session_id=session_id)
                .order_by(ChatMessage.id.asc()).limit(200).all())
        return jsonify({"messages": [
            {"role": r.role, "content": r.content,
             "at": r.created_at.strftime("%d %b %Y %H:%M")} for r in rows]})

    # -- products / inventory / budgets ------------------------------------
    @app.route("/products", methods=["GET", "POST"])
    @business_required
    def products():
        business = get_business()
        if request.method == "POST":
            code = (request.form.get("code") or "").strip()
            name = (request.form.get("name") or "").strip()
            if not code or not name:
                flash("Product code and name are required.", "danger")
                return redirect(url_for("products"))
            if Product.query.filter_by(business_id=business.id, code=code).first():
                flash(f"Product code {code} already exists.", "danger")
                return redirect(url_for("products"))
            try:
                product = Product(
                    business_id=business.id, code=code, name=name,
                    category=(request.form.get("category") or "").strip(),
                    purchase_cost=safe_amount(request.form.get("purchase_cost")),
                    selling_price=safe_amount(request.form.get("selling_price")),
                    opening_qty=int(request.form.get("opening_qty") or 0),
                    reorder_level=int(request.form.get("reorder_level") or 0),
                    discount_percent=float(request.form.get("discount_percent") or 0))
            except (ValueError, TypeError) as exc:
                flash(str(exc), "danger")
                return redirect(url_for("products"))
            db.session.add(product)
            db.session.commit()
            audit("Product created", "Product", product.id, new={"code": code, "name": name})
            flash(f"Product '{name}' created.", "success")
            return redirect(url_for("products"))
        summary = inventory_engine.inventory_summary(business.id)
        return render_template("products.html", summary=summary)

    @app.route("/products/<int:product_id>/edit", methods=["POST"])
    @business_required
    def product_edit(product_id):
        business = get_business()
        product = Product.query.filter_by(id=product_id,
                                          business_id=business.id).first_or_404()
        try:
            product.name = (request.form.get("name") or product.name).strip()
            product.category = (request.form.get("category") or "").strip()
            product.purchase_cost = safe_amount(request.form.get("purchase_cost"))
            product.selling_price = safe_amount(request.form.get("selling_price"))
            product.opening_qty = int(request.form.get("opening_qty") or 0)
            product.reorder_level = int(request.form.get("reorder_level") or 0)
            db.session.commit()
            audit("Product updated", "Product", product.id, new={"name": product.name})
            flash("Product updated.", "success")
        except (ValueError, TypeError) as exc:
            db.session.rollback()
            flash(str(exc), "danger")
        return redirect(url_for("products"))

    @app.route("/products/<int:product_id>/delete", methods=["POST"])
    @business_required
    def product_delete(product_id):
        business = get_business()
        product = Product.query.filter_by(id=product_id,
                                          business_id=business.id).first_or_404()
        db.session.delete(product)
        db.session.commit()
        audit("Product deleted", "Product", product_id, previous={"code": product.code})
        flash("Product deleted.", "success")
        return redirect(url_for("products"))

    @app.route("/inventory", methods=["GET", "POST"])
    @business_required
    def inventory():
        business = get_business()
        if request.method == "POST":
            kind = request.form.get("kind")
            product = Product.query.filter_by(id=request.form.get("product_id", type=int),
                                              business_id=business.id).first()
            if not product:
                flash("Please select a valid product.", "danger")
                return redirect(url_for("inventory"))
            try:
                if kind == "sale":
                    sale, entry = inventory_engine.record_sale(
                        business.id, current_user().id, product,
                        request.form.get("quantity"), request.form.get("rate"),
                        request.form.get("txn_date"), request.form.get("party"),
                        request.form.get("document_no"),
                        request.form.get("discount") or ZERO,
                        post_journal=request.form.get("post_journal") == "on")
                    audit("Sale recorded", "Sale", sale.id,
                          new={"amount": str(sale.amount), "product": product.name,
                               "journal": entry.voucher_no if entry else None})
                    flash(f"Sale recorded for {product.name}. "
                          + (f"Journal draft {entry.voucher_no} created."
                             if entry else ""), "success")
                elif kind == "purchase":
                    purchase, entry = inventory_engine.record_purchase(
                        business.id, current_user().id, product,
                        request.form.get("quantity"), request.form.get("rate"),
                        request.form.get("txn_date"), request.form.get("party"),
                        request.form.get("document_no"),
                        post_journal=request.form.get("post_journal") == "on")
                    audit("Purchase recorded", "Purchase", purchase.id,
                          new={"amount": str(purchase.amount), "product": product.name})
                    flash(f"Purchase recorded for {product.name}. "
                          + (f"Journal draft {entry.voucher_no} created."
                             if entry else ""), "success")
                else:
                    flash("Unknown transaction type.", "danger")
            except (JournalError, ValueError) as exc:
                db.session.rollback()
                flash(str(exc), "danger")
            return redirect(url_for("inventory"))
        summary = inventory_engine.inventory_summary(business.id)
        txns = (InventoryTransaction.query.filter_by(business_id=business.id)
                .order_by(InventoryTransaction.txn_date.desc(),
                          InventoryTransaction.id.desc()).limit(50).all())
        products_map = {p.id: p for p in summary["products"]}
        sales = (Sale.query.filter_by(business_id=business.id)
                 .order_by(Sale.sale_date.desc()).limit(20).all())
        purchases = (Purchase.query.filter_by(business_id=business.id)
                     .order_by(Purchase.purchase_date.desc()).limit(20).all())
        return render_template("inventory.html", summary=summary, txns=txns,
                               products_map=products_map, sales=sales,
                               purchases=purchases, default_date=default_entry_date())

    @app.route("/budgets", methods=["GET", "POST"])
    @business_required
    def budgets():
        business = get_business()
        if request.method == "POST":
            name = (request.form.get("name") or "").strip()
            start = _parse_date(request.form.get("start_date"))
            end = _parse_date(request.form.get("end_date"))
            if not name or not start or not end or start > end:
                flash("Budget name and a valid period are required.", "danger")
                return redirect(url_for("budgets"))
            try:
                budget = Budget(business_id=business.id, name=name,
                                kind=request.form.get("kind") or "Monthly",
                                start_date=start, end_date=end,
                                planned_income=safe_amount(request.form.get("planned_income")),
                                planned_expenses=safe_amount(request.form.get("planned_expenses")),
                                notes=(request.form.get("notes") or "").strip())
            except ValueError as exc:
                flash(str(exc), "danger")
                return redirect(url_for("budgets"))
            db.session.add(budget)
            db.session.commit()
            audit("Budget created", "Budget", budget.id, new={"name": name})
            flash(f"Budget '{name}' created.", "success")
            return redirect(url_for("budgets"))
        items = (Budget.query.filter_by(business_id=business.id)
                 .order_by(Budget.start_date.desc()).all())
        analyses = [analytics.budget_analysis(business.id, b) for b in items]
        chart = {
            "labels": [a["budget"].name for a in analyses],
            "planned_income": [float(a["planned_income"]) for a in analyses],
            "actual_income": [float(a["actual_income"]) for a in analyses],
            "planned_expenses": [float(a["planned_expenses"]) for a in analyses],
            "actual_expenses": [float(a["actual_expenses"]) for a in analyses],
        }
        return render_template("budgets.html", analyses=analyses, chart=chart)

    @app.route("/budgets/<int:budget_id>/delete", methods=["POST"])
    @business_required
    def budget_delete(budget_id):
        business = get_business()
        budget = Budget.query.filter_by(id=budget_id,
                                        business_id=business.id).first_or_404()
        db.session.delete(budget)
        db.session.commit()
        audit("Budget deleted", "Budget", budget_id, previous={"name": budget.name})
        flash("Budget deleted.", "success")
        return redirect(url_for("budgets"))

    # -- import center -----------------------------------------------------
    @app.route("/import")
    @business_required
    def import_center():
        return render_template("import_center.html", kinds=IMPORT_KINDS,
                               info=session.get("import_info"))

    @app.route("/import/upload", methods=["POST"])
    @business_required
    def import_upload():
        kind = request.form.get("kind")
        if kind not in IMPORT_KINDS:
            flash("Please choose what you want to import.", "danger")
            return redirect(url_for("import_center"))
        file = request.files.get("file")
        if not file or not file.filename:
            flash("Please choose a file to upload.", "danger")
            return redirect(url_for("import_center"))
        try:
            name = save_upload(file, "imports", {"xlsx", "xls", "csv"})
        except ValueError as exc:
            flash(str(exc), "danger")
            return redirect(url_for("import_center"))
        path = os.path.join(Config.UPLOAD_FOLDER, "imports", name)
        try:
            headers, rows = parse_upload(path)
        except Exception as exc:
            flash(f"Could not read the file: {exc}", "danger")
            return redirect(url_for("import_center"))
        if not rows:
            flash("The uploaded file contains no data rows.", "danger")
            return redirect(url_for("import_center"))
        mapping = auto_map(kind, headers)
        session["import_info"] = {"kind": kind, "path": path, "filename": file.filename,
                                  "headers": headers, "mapping": mapping,
                                  "row_count": len(rows)}
        flash(f"{len(rows)} rows read from {file.filename}. Review the preview below.", "success")
        return redirect(url_for("import_preview"))

    @app.route("/import/preview", methods=["GET", "POST"])
    @business_required
    def import_preview():
        info = session.get("import_info")
        if not info:
            flash("Please upload a file first.", "warning")
            return redirect(url_for("import_center"))
        if request.method == "POST":
            mapping = dict(info.get("mapping") or {})
            seen = False
            for field, _label, _req in IMPORT_KINDS[info["kind"]]["fields"]:
                key = f"map_{field}"
                if key in request.form:
                    seen = True
                    col = request.form.get(key)
                    if col:
                        mapping[field] = col
                    else:
                        mapping.pop(field, None)
            if seen:
                info["mapping"] = mapping
                session["import_info"] = info
        kind = info["kind"]
        try:
            headers, rows = parse_upload(info["path"])
        except Exception as exc:
            flash(f"Could not re-read the file: {exc}", "danger")
            return redirect(url_for("import_center"))
        result = validate_rows(kind, rows, info.get("mapping", {}), get_business().id)
        return render_template("import_preview.html", info=info, result=result,
                               kinds=IMPORT_KINDS, preview_rows=rows[:10])

    @app.route("/import/confirm", methods=["POST"])
    @business_required
    def import_confirm():
        info = session.get("import_info")
        if not info:
            flash("Please upload a file first.", "warning")
            return redirect(url_for("import_center"))
        kind = info["kind"]
        headers, rows = parse_upload(info["path"])
        result = validate_rows(kind, rows, info.get("mapping", {}), get_business().id)
        if not result["valid"]:
            flash("No valid rows to import. Please fix the errors and try again.", "danger")
            return redirect(url_for("import_preview"))
        business = get_business()
        summary = apply_import(kind, result["valid"], business.id, current_user().id,
                               period_id=(business.active_period().id
                                          if business.active_period() else None),
                               post_drafts=request.form.get("as_draft") == "on")
        audit("Data imported", "Import", None,
              new={"kind": kind, "created": summary["created"],
                   "skipped": summary["skipped"], "file": info.get("filename")})
        try:
            os.remove(info["path"])
        except OSError:
            pass
        session.pop("import_info", None)
        flash(f"Import complete: {summary['created']} record(s) created, "
              f"{summary['skipped']} skipped, {summary['updated']} updated.", "success")
        for msg in summary["messages"][:5]:
            flash(msg, "warning")
        return redirect(url_for("import_center"))

    @app.route("/import/cancel", methods=["POST"])
    @business_required
    def import_cancel():
        info = session.pop("import_info", None)
        if info:
            try:
                os.remove(info["path"])
            except OSError:
                pass
        flash("Import cancelled. No data was written.", "info")
        return redirect(url_for("import_center"))

    # -- export center -----------------------------------------------------
    @app.route("/export")
    @business_required
    def export_center():
        business = get_business()
        start, end = period_range()
        accounts_list = Account.query.filter_by(business_id=business.id).order_by(
            Account.code).all()
        return render_template("export_center.html", titles=REPORT_TITLES,
                               accounts=accounts_list)

    @app.route("/export/<fmt>/<report_name>")
    @business_required
    def export_report(fmt, report_name):
        business = get_business()
        start, end = period_range()
        account_id = request.args.get("account_id", type=int)
        if report_name not in REPORT_TITLES:
            abort(404)
        if fmt not in ("pdf", "word", "excel"):
            abort(404)
        report = build_report(report_name, business, start, end, account_id=account_id)
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        base = export_filename(business, report_name)
        try:
            if fmt == "pdf":
                buffer = render_pdf(report)
                mimetype = "application/pdf"
                filename = f"{base[:-4]}_{stamp}.pdf"
            elif fmt == "word":
                buffer = render_word(report)
                mimetype = ("application/vnd.openxmlformats-officedocument"
                            ".wordprocessingml.document")
                filename = f"{report_name}_{stamp}.docx"
            else:
                wb = render_excel(report, business)
                buffer = to_bytes(wb)
                mimetype = ("application/vnd.openxmlformats-officedocument"
                            ".spreadsheetml.sheet")
                filename = f"{report_name}_{stamp}.xlsx"
        except Exception as exc:  # pragma: no cover
            flash(f"Export failed: {exc}", "danger")
            return redirect(url_for("export_center"))
        audit("Report exported", "Export", None,
              new={"report": report_name, "format": fmt})
        return send_file(buffer, mimetype=mimetype, as_attachment=True,
                         download_name=filename)

    @app.route("/export/<fmt>/full-project")
    @business_required
    def export_full(fmt):
        business = get_business()
        start, end = period_range()
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        if fmt == "pdf":
            report = build_report("full_project", business, start, end)
            buffer = render_pdf(report)
            mimetype, filename = "application/pdf", f"complete_accounting_file_{stamp}.pdf"
        elif fmt == "word":
            report = build_report("full_project", business, start, end)
            buffer = render_word(report)
            mimetype = ("application/vnd.openxmlformats-officedocument"
                        ".wordprocessingml.document")
            filename = f"complete_accounting_file_{stamp}.docx"
        elif fmt == "excel":
            wb = render_full_workbook(business, start, end, period_label(start, end))
            buffer = to_bytes(wb)
            mimetype = ("application/vnd.openxmlformats-officedocument"
                        ".spreadsheetml.sheet")
            filename = f"complete_accounting_file_{stamp}.xlsx"
        else:
            abort(404)
        audit("Full project exported", "Export", None, new={"format": fmt})
        return send_file(buffer, mimetype=mimetype, as_attachment=True,
                         download_name=filename)

    # -- settings / audit / backup ----------------------------------------
    @app.route("/settings", methods=["GET", "POST"])
    @login_required
    def settings():
        business = get_business()
        user = current_user()
        settings_row = user.settings or UserSettings(user_id=user.id)
        if request.method == "POST":
            section = request.form.get("section")
            if section == "profile":
                user.name = (request.form.get("name") or user.name).strip()
                email = (request.form.get("email") or user.email).strip().lower()
                clash = User.query.filter(User.email == email,
                                          User.id != user.id).first()
                if clash:
                    flash("That email address is already in use.", "danger")
                else:
                    user.email = email
                    db.session.commit()
                    audit("User profile updated", "User", user.id)
                    flash("Profile updated.", "success")
            elif section == "password":
                current = request.form.get("current_password") or ""
                new = request.form.get("new_password") or ""
                confirm = request.form.get("confirm_password") or ""
                if not user.check_password(current):
                    flash("Current password is incorrect.", "danger")
                elif len(new) < 8:
                    flash("New password must be at least 8 characters.", "danger")
                elif new != confirm:
                    flash("New passwords do not match.", "danger")
                else:
                    user.set_password(new)
                    db.session.commit()
                    audit("Password changed", "User", user.id)
                    flash("Password changed successfully.", "success")
            elif section == "preferences":
                settings_row.currency = request.form.get("currency") or "PKR"
                settings_row.currency_symbol = request.form.get("currency_symbol") or "Rs."
                settings_row.theme = request.form.get("theme") or "light"
                settings_row.invoice_prefix = request.form.get("invoice_prefix") or "INV-"
                settings_row.invoice_terms = request.form.get("invoice_terms") or ""
                settings_row.report_footer = request.form.get("report_footer") or ""
                settings_row.show_decimals = request.form.get("show_decimals") == "on"
                if settings_row.id is None:
                    db.session.add(settings_row)
                if business:
                    business.currency = settings_row.currency
                db.session.commit()
                audit("Preferences updated", "UserSettings", settings_row.id)
                flash("Settings saved.", "success")
            return redirect(url_for("settings"))
        counts = {
            "accounts": Account.query.filter_by(business_id=business.id).count() if business else 0,
            "entries": JournalEntry.query.filter_by(business_id=business.id).count() if business else 0,
            "products": Product.query.filter_by(business_id=business.id).count() if business else 0,
            "budgets": Budget.query.filter_by(business_id=business.id).count() if business else 0,
        }
        return render_template("settings.html", settings=settings_row, counts=counts,
                               user=user)

    @app.route("/audit-log")
    @login_required
    def audit_log():
        page = max(1, int(request.args.get("page", 1) or 1))
        per_page = 40
        query = AuditLog.query.filter_by(user_id=current_user().id)
        action = (request.args.get("action") or "").strip()
        if action:
            query = query.filter(AuditLog.action.ilike(f"%{action}%"))
        total = query.count()
        items = (query.order_by(AuditLog.created_at.desc())
                 .offset((page - 1) * per_page).limit(per_page).all())
        return render_template("audit_log.html",
                               pagination=Pagination(items, page, per_page, total),
                               action=action)

    @app.route("/backup")
    @login_required
    def backup_page():
        folder = os.path.join(Config.UPLOAD_FOLDER, "backups")
        os.makedirs(folder, exist_ok=True)
        files = []
        for f in sorted(os.listdir(folder), reverse=True)[:20]:
            path = os.path.join(folder, f)
            if os.path.isfile(path):
                files.append({"name": f,
                              "size": round(os.path.getsize(path) / 1024, 1),
                              "modified": datetime.fromtimestamp(os.path.getmtime(path))})
        db_path = app.config["SQLALCHEMY_DATABASE_URI"].replace("sqlite:///", "")
        db_size = (round(os.path.getsize(db_path) / 1024, 1)
                   if os.path.exists(db_path) else 0)
        return render_template("backup.html", files=files, db_size=db_size)

    @app.route("/backup/download")
    @login_required
    def backup_download():
        folder = os.path.join(Config.UPLOAD_FOLDER, "backups")
        os.makedirs(folder, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        name = f"accounting_pro_backup_{stamp}.db"
        target = os.path.join(folder, name)

        uri = app.config["SQLALCHEMY_DATABASE_URI"]
        db_path = uri.replace("sqlite:///", "") if uri.startswith("sqlite:///") else ""
        copied = False
        if db_path and os.path.exists(db_path) and not uri.startswith("sqlite+libsql"):
            try:
                db.session.remove()
                shutil.copy2(db_path, target)
                copied = True
            except Exception:
                copied = False
        if not copied:
            try:
                snapshot_sqlite(target)
            except Exception as exc:
                app.logger.warning("backup snapshot failed: %s", exc)
                flash(f"Could not build the backup file ({exc}).", "danger")
                return redirect(url_for("backup_page"))

        try:
            with open(target, "rb") as handle:
                header = handle.read(16)
            size = os.path.getsize(target)
        except OSError:
            header, size = b"", 0
        if not header.startswith(b"SQLite format 3") or size < 1024:
            flash("The backup file could not be verified.", "danger")
            return redirect(url_for("backup_page"))

        audit("Database backup downloaded", "Backup", None,
              new={"file": name, "bytes": size, "mode": "copy" if copied else "snapshot"})
        return send_file(target, as_attachment=True, download_name=name,
                         mimetype="application/x-sqlite3")

    @app.route("/backup/restore", methods=["POST"])
    @login_required
    def backup_restore():
        file = request.files.get("file")
        if request.form.get("confirm") != "yes":
            flash("Please tick the confirmation box before restoring - this replaces "
                  "the current database.", "danger")
            return redirect(url_for("backup_page"))
        if not file or not file.filename.lower().endswith(".db"):
            flash("Please upload a .db backup file.", "danger")
            return redirect(url_for("backup_page"))
        folder = os.path.join(Config.UPLOAD_FOLDER, "backups")
        os.makedirs(folder, exist_ok=True)
        tmp = os.path.join(folder, "restore_upload.db")
        file.save(tmp)
        with open(tmp, "rb") as fh:
            header = fh.read(16)
        if not header.startswith(b"SQLite format 3"):
            os.remove(tmp)
            flash("The uploaded file is not a valid SQLite database.", "danger")
            return redirect(url_for("backup_page"))
        try:
            con = sqlite3.connect(tmp)
            tables = {row[0] for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            con.close()
        except sqlite3.DatabaseError:
            os.remove(tmp)
            flash("The backup file is corrupted and could not be opened.", "danger")
            return redirect(url_for("backup_page"))
        required = {"users", "accounts", "journal_entries", "journal_lines"}
        if not required.issubset(tables):
            os.remove(tmp)
            flash("The backup is missing required tables and was rejected. "
                  f"Found: {', '.join(sorted(tables)) or 'none'}.", "danger")
            return redirect(url_for("backup_page"))

        uri = app.config["SQLALCHEMY_DATABASE_URI"]
        db_path = uri.replace("sqlite:///", "") if uri.startswith("sqlite:///") else ""
        safety = os.path.join(folder, "pre_restore_"
                              + datetime.now().strftime("%Y%m%d_%H%M%S") + ".db")
        hosted = not (db_path and os.path.exists(db_path))
        if hosted:
            # no local file to overwrite: keep a snapshot of what is live now
            try:
                snapshot_sqlite(safety)
            except Exception as exc:
                app.logger.warning("pre-restore snapshot failed: %s", exc)
        else:
            shutil.copy2(db_path, safety)
        if hosted:
            try:
                rows = restore_into_hosted_db(tmp)
            except Exception as exc:
                app.logger.exception("restore failed")
                os.remove(tmp)
                flash(f"The restore could not be applied: {exc}", "danger")
                return redirect(url_for("backup_page"))
            os.remove(tmp)
            db.session.remove()
            session.clear()
            audit("Database restored from backup", "Backup", None,
                  new={"rows": rows, "mode": "hosted"})
            flash(f"Database restored successfully from {file.filename} "
                  f"({rows} rows). Please sign in again.", "success")
            return redirect(url_for("login"))

        db.session.remove()
        db.engine.dispose()
        shutil.copy2(tmp, db_path)
        os.remove(tmp)
        session.clear()
        flash("Database restored successfully. Please sign in again. "
              f"A safety copy of the previous database was saved as "
              f"{os.path.basename(safety)}.", "success")
        return redirect(url_for("login"))

    # -- uploads -----------------------------------------------------------
    @app.route("/uploads/<path:filename>")
    @login_required
    def uploaded_file(filename):
        safe = os.path.normpath(filename).lstrip("/\\")
        if ".." in safe.split(os.sep):
            abort(404)
        path = os.path.join(Config.UPLOAD_FOLDER, safe)
        if not os.path.exists(path):
            abort(404)
        return send_file(path)

    # -- misc --------------------------------------------------------------
    @app.route("/manifest.json")
    def manifest():
        return send_file(os.path.join(BASE_DIR, "static", "manifest.json"))

    @app.route("/service-worker.js")
    def service_worker():
        return send_file(os.path.join(BASE_DIR, "static", "service-worker.js"),
                         mimetype="application/javascript")


#: A standard, editable chart of accounts (structure only - no business data).
DEFAULT_CHART = [
    ("1000", "Cash in Hand", "Assets", "cash"),
    ("1010", "Bank Account", "Assets", "bank"),
    ("1020", "Accounts Receivable", "Assets", "accounts_receivable"),
    ("1030", "Closing Stock / Inventory", "Assets", "inventory"),
    ("1040", "Opening Stock", "Assets", "opening_stock"),
    ("1050", "Furniture & Fixtures", "Assets", "fixed_asset"),
    ("1060", "Office Equipment", "Assets", "fixed_asset"),
    ("1070", "Machinery", "Assets", "fixed_asset"),
    ("1080", "Building", "Assets", "fixed_asset"),
    ("1090", "Prepaid Expenses", "Assets", "other_asset"),
    ("1100", "Outstanding Income (Accrued)", "Assets", "other_asset"),
    ("2000", "Accounts Payable", "Liabilities", "accounts_payable"),
    ("2010", "Outstanding Expenses", "Liabilities", "outstanding_expenses"),
    ("2020", "Bank Loan", "Liabilities", "loan"),
    ("2030", "Other Liabilities", "Liabilities", "other_liability"),
    ("2040", "Income Received in Advance", "Liabilities", "other_liability"),
    ("3000", "Owner's Capital", "Equity", "capital"),
    ("3010", "Drawings", "Equity", "drawings"),
    ("3020", "Retained Earnings", "Equity", "retained_earnings"),
    ("4000", "Sales", "Revenue", "sales"),
    ("4010", "Sales Returns", "Revenue", "sales_returns"),
    ("4020", "Other Income", "Revenue", "other_income"),
    ("4030", "Trading A/c (Closing Stock Contra)", "Revenue", "trading_contra"),
    ("4040", "Interest on Drawings", "Revenue", "other_income"),
    ("5000", "Purchases", "Expenses", "purchases"),
    ("5010", "Purchase Returns", "Expenses", "purchase_returns"),
    ("5020", "Carriage Inward", "Expenses", "direct_expenses"),
    ("5030", "Wages", "Expenses", "direct_expenses"),
    ("5040", "Salaries", "Expenses", "indirect_expenses"),
    ("5050", "Rent", "Expenses", "indirect_expenses"),
    ("5060", "Electricity & Utilities", "Expenses", "indirect_expenses"),
    ("5070", "Advertising", "Expenses", "indirect_expenses"),
    ("5080", "Depreciation", "Expenses", "depreciation"),
    ("5090", "Bad Debts", "Expenses", "bad_debts"),
    ("5100", "Provision for Doubtful Debts", "Expenses", "indirect_expenses"),
    ("5110", "Interest on Capital", "Expenses", "indirect_expenses"),
]


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=True)
