"""Tests for multi-business support: many businesses under one login."""
import pytest

from conftest import load_accounts, post_entry, register, setup_business


def create_business(client, name="Second Traders", owner="Second Owner"):
    return client.post("/business/new", data={
        "name": name, "owner_name": owner, "business_type": "Retail",
        "currency": "PKR", "country": "Pakistan", "city": "Peshawar",
        "accounting_method": "Accrual", "phone": "0300-1112223",
        "email": "second@example.com", "address": "Ring Road",
        "fy_start": "2026-01-01", "fy_end": "2026-12-31",
        "description": "Second set of books",
    }, follow_redirects=True)


def test_login_can_own_several_businesses(app, client):
    from models import Business
    register(client)
    setup_business(client)
    create_business(client)
    with app.app_context():
        assert Business.query.count() == 2
        names = [b.name for b in Business.query.order_by(Business.id)]
        assert names == ["Test Traders", "Second Traders"]
        # the first business keeps its own name / owner untouched
        assert Business.query.first().owner_name == "Test Owner"


def test_new_business_gets_its_own_books(app, client):
    from models import Account, AccountingPeriod, Branch, Business
    register(client)
    setup_business(client)
    create_business(client)
    with app.app_context():
        second = Business.query.filter_by(name="Second Traders").one()
        assert Account.query.filter_by(business_id=second.id).count() == 36
        assert AccountingPeriod.query.filter_by(business_id=second.id).count() == 1
        branches = Branch.query.filter_by(business_id=second.id).all()
        assert len(branches) == 1 and branches[0].is_hq and branches[0].code == "HO"


def test_books_are_isolated_between_businesses(app, client):
    from models import Business
    register(client)
    setup_business(client)
    accounts = load_accounts(app)
    with app.app_context():
        user_id = 1
        biz1 = Business.query.first().id
        post_entry(app, biz1, user_id, "JV-1001",
                   [(accounts["1000"], "1000", "0", "cash"),
                    (accounts["3000"], "0", "1000", "capital")])
    create_business(client)
    with app.app_context():
        from models import JournalEntry
        second = Business.query.filter_by(name="Second Traders").one()
        assert JournalEntry.query.filter_by(business_id=biz1).count() == 1
        assert JournalEntry.query.filter_by(business_id=second.id).count() == 0
    # the new business shows an empty ledger, the first one still has its voucher
    body = client.get("/transactions/delete").get_data(as_text=True)
    assert "No vouchers match" in body
    client.post("/business/switch", data={"business_id": str(biz1)})
    body = client.get("/transactions/delete").get_data(as_text=True)
    assert "No vouchers match" not in body


def test_duplicate_business_name_is_refused(app, client):
    from models import Business
    register(client)
    setup_business(client)
    response = create_business(client, name="test traders")
    assert "already keep the books of a business" in response.get_data(as_text=True)
    with app.app_context():
        assert Business.query.count() == 1


def test_business_name_is_required(app, client):
    from models import Business
    register(client)
    setup_business(client)
    response = client.post("/business/new", data={"name": "   "},
                           follow_redirects=True)
    assert "Every business needs a name." in response.get_data(as_text=True)
    with app.app_context():
        assert Business.query.count() == 1


def test_switcher_lists_every_business_of_the_login(app, client):
    register(client)
    setup_business(client)
    create_business(client)
    homepage = client.get("/dashboard").get_data(as_text=True)
    assert "Your businesses" in homepage
    assert "Test Traders" in homepage and "Second Traders" in homepage
    profile = client.get("/business").get_data(as_text=True)
    assert 'id="my-businesses"' in profile
    assert "Add another business" in profile


def test_switching_business_changes_the_open_books(app, client):
    from models import Business
    register(client)
    setup_business(client)
    create_business(client)
    with app.app_context():
        first = Business.query.filter_by(name="Test Traders").one()
        second = Business.query.filter_by(name="Second Traders").one()
        first_id, second_id = first.id, second.id
    client.post("/business/switch", data={"business_id": str(first_id)})
    assert "Test Traders" in client.get("/business").get_data(as_text=True)
    client.post("/business/switch", data={"business_id": str(second_id)})
    body = client.get("/business").get_data(as_text=True)
    assert "Second Traders" in body
    # the switch clears the branch selection of the previous business
    with client.session_transaction() as session:
        assert session.get("branch_id") in (None, "")


def test_you_cannot_switch_into_someone_elses_business(app, client):
    from models import Business, User
    register(client)
    setup_business(client)
    with app.app_context():
        other = User(name="Other", email="other@example.com", role="Manager")
        other.set_password("Password123")
        from extensions import db
        db.session.add(other)
        db.session.flush()
        foreign = Business(user_id=other.id, name="Not Mine")
        db.session.add(foreign)
        db.session.commit()
        foreign_id = foreign.id
    client.post("/business/switch", data={"business_id": str(foreign_id)})
    body = client.get("/business").get_data(as_text=True)
    assert "Not Mine" not in body


def test_only_a_manager_can_open_a_new_business(app, client):
    from extensions import db
    from models import Business, User
    register(client)
    setup_business(client)
    # the fixtures already hold an application context, so this session is the
    # one the test client will use - the role change has to be visible there.
    user = db.session.get(User, 1)
    user.role = "Accountant"
    db.session.commit()
    response = client.get("/business/new")
    assert response.status_code == 403
    response = client.post("/business/new", data={"name": "Sneaky Books"},
                           follow_redirects=False)
    assert response.status_code in (302, 403)
    db.session.expire_all()
    assert Business.query.count() == 1


def test_accountant_can_still_switch_between_businesses(app, client):
    from extensions import db
    from models import Business, User
    register(client)
    setup_business(client)
    create_business(client)
    user = db.session.get(User, 1)
    user.role = "Accountant"
    first_id = Business.query.filter_by(name="Test Traders").one().id
    db.session.commit()
    page = client.get("/business").get_data(as_text=True)
    assert "Add another business" not in page          # managers only
    assert "Second Traders" in page                     # but both books are listed
    client.post("/business/switch", data={"business_id": str(first_id)})
    assert "Test Traders" in client.get("/business").get_data(as_text=True)


# ---------------------------------------------------------------------------
# sign-in details handed to whoever gets a new login
# ---------------------------------------------------------------------------
def test_register_shows_sign_in_details(app, client):
    page = register(client)          # the fixture follows the redirect to the slip
    assert page.status_code == 200
    body = page.get_data(as_text=True)
    assert "test@example.com" in body and "Password123" in body
    assert "Sign in at" in body
    # the slip is shown once and never stored on the user row
    again = client.get("/login-details", follow_redirects=True).get_data(as_text=True)
    assert "already shown" in again
    from models import User
    assert "Password123" not in (User.query.first().password_hash or "")


def test_slip_is_written_to_the_outbox(app, client):
    import config as cfg
    import os
    register(client)
    outbox = os.path.join(cfg.DATA_DIR, "outbox")
    files = [f for f in os.listdir(outbox) if f.endswith(".txt")]
    assert files, "a slip must be kept in the outbox"
    newest = max((os.path.getmtime(os.path.join(outbox, f)), f) for f in files)[1]
    text = open(os.path.join(outbox, newest), encoding="utf-8").read()
    assert "test@example.com" in text and "Password123" in text


def test_team_member_gets_sign_in_details(app, client):
    register(client)
    setup_business(client)
    response = client.post("/team/add", data={
        "name": "Sana Iqbal", "email": "sana2@example.com", "password": "Passw0rd!23",
        "role": "Accountant"}, follow_redirects=True)
    body = response.get_data(as_text=True)
    assert "sana2@example.com" in body and "Passw0rd!23" in body
    assert "Accountant" in body
    from models import User
    member = User.query.filter_by(email="sana2@example.com").one()
    assert member.role == "Accountant" and member.check_password("Passw0rd!23")


def test_new_business_can_come_with_its_own_login(app, client):
    from models import Business, User
    register(client)
    setup_business(client)
    response = client.post("/business/new", data={
        "name": "Khyber Motors", "owner_name": "Muhammad Ahmed",
        "currency": "PKR", "fy_start": "2026-01-01", "fy_end": "2026-12-31",
        "login_email": "khyber@example.com", "login_password": "Khyber12345",
    }, follow_redirects=True)
    body = response.get_data(as_text=True)
    assert "khyber@example.com" in body and "Khyber12345" in body
    assert "Khyber Motors" in body
    login = User.query.filter_by(email="khyber@example.com").one()
    second = Business.query.filter_by(name="Khyber Motors").one()
    assert login.business_id == second.id and login.role == "Manager"
    assert login.check_password("Khyber12345")


def test_new_business_login_is_validated_before_it_is_created(app, client):
    from models import Business, User
    register(client)
    setup_business(client)
    response = client.post("/business/new", data={
        "name": "Short Pass Co", "owner_name": "Owner", "currency": "PKR",
        "login_email": "short@example.com", "login_password": "abc",
    }, follow_redirects=True)
    body = response.get_data(as_text=True)
    assert "at least 8 characters" in body
    assert Business.query.filter_by(name="Short Pass Co").count() == 1   # books created
    assert User.query.filter_by(email="short@example.com").count() == 0   # login not


def test_sign_in_slips_are_manager_only(app, client):
    from extensions import db
    from models import User
    register(client)
    setup_business(client)
    assert client.get("/login-details/outbox").status_code == 200
    user = db.session.get(User, 1)
    user.role = "Accountant"
    db.session.commit()
    assert client.get("/login-details/outbox").status_code == 403
