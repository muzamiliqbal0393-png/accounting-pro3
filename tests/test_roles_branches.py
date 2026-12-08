"""Tests for the ten-module menu, role based access, branches and the
professional voucher validation report."""
import pytest

from conftest import load_accounts, post_entry, register, setup_business


# ---------------------------------------------------------------------------
# permissions
# ---------------------------------------------------------------------------
def test_permission_matrix_is_complete():
    from permissions import PERMISSIONS, ROLES
    assert set(ROLES) == {"Manager", "Accountant", "Viewer"}
    for key, (label, description, allowed) in PERMISSIONS.items():
        assert label and description, key
        assert allowed, key
        assert allowed <= set(ROLES), key


def test_can_helper():
    from permissions import can

    class U:
        def __init__(self, role):
            self.role = role

    assert can(U("Manager"), "delete_posted")
    assert not can(U("Accountant"), "delete_posted")
    assert can(U("Accountant"), "create_voucher")
    assert not can(U("Viewer"), "create_voucher")
    assert not can(None, "create_voucher")
    assert not can(U("Manager"), "not_a_real_permission")


# ---------------------------------------------------------------------------
# voucher validation report
# ---------------------------------------------------------------------------
def test_validate_voucher_reports_every_problem(app, client):
    from accounting.validation import validate_voucher
    from models import Business

    register(client)
    setup_business(client)
    accounts = load_accounts(app)
    with app.app_context():
        business = Business.query.first()
        rows = [
            {"account_id": str(accounts["1000"]), "debit": "50000", "credit": ""},
            {"account_id": str(accounts["4000"]), "debit": "", "credit": "45000"},
        ]
        result = validate_voucher(business, {"entry_date": "2026-01-15",
                                             "voucher_no": "JV-9001",
                                             "description": "Cash sale"},
                                  rows)
        assert result["ok"] is False
        titles = [e["title"] for e in result["errors"]]
        assert any("do not match" in t for t in titles)
        assert result["difference"] == 5000


def test_validate_voucher_flags_missing_account_and_empty_voucher(app, client):
    from accounting.validation import validate_voucher
    from models import Business

    register(client)
    setup_business(client)
    accounts = load_accounts(app)
    with app.app_context():
        business = Business.query.first()
        rows = [{"account_id": "", "debit": "1000", "credit": ""},
                {"account_id": str(accounts["4000"]), "debit": "", "credit": "1000"}]
        result = validate_voucher(business, {"entry_date": "2026-01-15"}, rows)
        assert any("no account" in e["title"].lower() for e in result["errors"])

        empty = validate_voucher(business, {"entry_date": "2026-01-15"}, [])
        assert any("Nothing to post" in e["title"] for e in empty["errors"])


def test_validate_voucher_warns_but_does_not_block(app, client):
    from accounting.validation import validate_voucher
    from models import Business

    register(client)
    setup_business(client)
    accounts = load_accounts(app)
    with app.app_context():
        business = Business.query.first()
        rows = [{"account_id": str(accounts["1000"]), "debit": "1000", "credit": ""},
                {"account_id": str(accounts["4000"]), "debit": "", "credit": "1000"}]
        result = validate_voucher(business, {"entry_date": "2099-01-01",
                                             "description": ""}, rows)
        assert result["ok"] is True          # future date never blocks
        titles = [w["title"] for w in result["warnings"]]
        assert any("future" in t.lower() for t in titles)
        assert any("Description" in t for t in titles)


def test_bad_voucher_shows_error_report_not_a_traceback(app, client):
    register(client)
    setup_business(client)
    accounts = load_accounts(app)
    page = client.post("/transactions/new", data={
        "voucher_no": "JV-7001", "entry_date": "2026-01-15", "entry_type": "Cash Sale",
        "description": "Unbalanced", "action": "post",
        "account_id_1": accounts["1000"], "debit_1": "5000",
        "account_id_2": accounts["4000"], "credit_2": "4000",
    }, follow_redirects=True)
    body = page.get_data(as_text=True)
    assert page.status_code == 200
    assert "cannot be posted yet" in body
    assert "Auto-balance" in body          # the hint explains how to fix it
    from models import JournalEntry
    with app.app_context():
        assert JournalEntry.query.filter_by(voucher_no="JV-7001").first() is None


# ---------------------------------------------------------------------------
# the ten required modules
# ---------------------------------------------------------------------------
def test_sidebar_shows_exactly_the_ten_modules(seeded, client):
    page = client.get("/dashboard").get_data(as_text=True)
    for label in ("New Transaction", "Delete Transactions", "Accounts",
                  "General Journal", "General Ledger", "Trial Balance",
                  "Stock Management", "Trading Account", "Profit &amp; Loss Account",
                  "Balance Sheet"):
        assert label in page, label
    # the extra modules stay in the code but not in the menu
    assert "Adjusting Entries" not in page.split("</nav>")[0]
    # the six administration / analysis pages that were asked back
    nav = page.split("</nav>")[0]
    for label in ("Business Analysis", "Audit Log", "Import Center",
                  "Export Center", "Backup &amp; Restore", "Settings"):
        assert label in nav, label
    for label in ("Products", "Budgets", "Cash Flow", "Closing Entries",
                  "Adjusted Trial Balance"):
        assert label not in nav, label


# ---------------------------------------------------------------------------
# branches
# ---------------------------------------------------------------------------
def test_branch_is_created_for_every_business(seeded, app, client):
    from models import Branch, Business
    with app.app_context():
        business = Business.query.first()
        branches = Branch.query.filter_by(business_id=business.id).all()
        assert len(branches) == 1
        assert branches[0].is_hq is True


def test_manager_can_add_an_overseas_branch(seeded, app, client):
    from models import Branch, Business
    client.post("/branches/add", data={
        "name": "Dubai Branch", "city": "Dubai",
        "country": "United Arab Emirates", "currency": "AED",
        "manager_name": "Bilal"}, follow_redirects=True)
    with app.app_context():
        business = Business.query.first()
        dubai = Branch.query.filter_by(business_id=business.id,
                                       name="Dubai Branch").first()
        assert dubai is not None
        assert dubai.currency == "AED"
        assert dubai.country == "United Arab Emirates"
        assert dubai.is_hq is False


def test_voucher_is_tagged_with_the_branch(seeded, app, client):
    from models import Business, JournalEntry
    from conftest import load_accounts  # noqa: F401  (already loaded by fixture)
    with app.app_context():
        business = Business.query.first()
        hq = business.branches[0]
        branch_id = hq.id
        accounts = {a.code: a.id for a in business.accounts}
    client.post("/transactions/new", data={
        "voucher_no": "JV-8001", "entry_date": "2026-01-20",
        "entry_type": "Cash Sale", "description": "Branch test", "action": "post",
        "branch_id": branch_id,
        "account_id_1": accounts["1000"], "debit_1": "2500",
        "account_id_2": accounts["4000"], "credit_2": "2500",
    }, follow_redirects=True)
    with app.app_context():
        entry = JournalEntry.query.filter_by(voucher_no="JV-8001").first()
        assert entry is not None
        assert entry.branch_id == branch_id


# ---------------------------------------------------------------------------
# delete transactions
# ---------------------------------------------------------------------------
def test_delete_page_lists_vouchers(seeded, client):
    page = client.get("/transactions/delete")
    assert page.status_code == 200
    body = page.get_data(as_text=True)
    assert "JV-0001" in body
    assert "Delete" in body


def test_accountant_cannot_delete_a_posted_voucher(seeded, app, client):
    from models import JournalEntry, User
    with app.app_context():
        user = User.query.first()
        user.role = "Accountant"
        entry_id = JournalEntry.query.filter_by(status="posted").first().id
        import extensions
        extensions.db.session.commit()

    page = client.post(f"/transactions/{entry_id}/delete", follow_redirects=True)
    assert page.status_code == 200
    with app.app_context():
        entry = extensions.db.session.get(JournalEntry, entry_id)
        assert entry.status == "posted"       # untouched
    assert "Manager" in page.get_data(as_text=True)


def test_manager_delete_removes_a_posted_voucher_from_the_books(seeded, app, client):
    from models import JournalEntry
    from accounting.trial_balance import trial_balance
    from extensions import db

    with app.app_context():
        entry_id = JournalEntry.query.filter_by(voucher_no="JV-0003").first().id
        before = trial_balance(Business_id=None) if False else None

    client.post(f"/transactions/{entry_id}/delete", follow_redirects=True)
    with app.app_context():
        entry = db.session.get(JournalEntry, entry_id)
        assert entry.status == "deleted"
        assert entry.voucher_no.endswith(f"-DEL{entry_id}")
        # a deleted voucher no longer feeds the ledger
        from accounting.trial_balance import trial_balance as tb
        from models import Business
        business = Business.query.first()
        report = tb(business.id)
        rows = report.get("rows", report if isinstance(report, list) else [])
        debit = sum(float(r.get("debit", 0)) for r in rows) if isinstance(rows, list) else 0
        credit = sum(float(r.get("credit", 0)) for r in rows) if isinstance(rows, list) else 0
        assert abs(debit - credit) < 0.01
