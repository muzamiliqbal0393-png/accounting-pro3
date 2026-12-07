"""
SHOWCASE demo company — a ready-to-present business with real ledger entries.

    login    : ahmed@accountingpro.local
    password : Demo12345

Creates ONE user ("Muhammad Ahmed") and ONE business ("Al-Noor Traders") with:
  • the standard chart of accounts,
  • a full-year period (1 Jan 2026 – 31 Dec 2026),
  • exactly 24 posted vouchers (Jan → Aug 2026), so every report, chart and
    the dashboard are filled with figures that come from real double entries,
  • 6 products with stock movements for the Top Products panel,
  • a quarterly budget.

Nothing here is hard-coded into the UI: the dashboard reads these vouchers
through the same analytics layer as any user's own books.

Run:  python seed_showcase.py          (safe to re-run — it skips if the user exists)
Undo: delete the user from the database, or run `python reset_db.py`.
"""
from datetime import date

from app import create_app, DEFAULT_CHART
from extensions import db
from models import (Account, AccountingPeriod, Branch, Budget, Business, NORMAL_BALANCE,
                    Product, User, UserSettings, money)
from accounting.journal import create_entry
from accounting.inventory import record_sale

DEMO_EMAIL = "ahmed@accountingpro.local"
DEMO_PASSWORD = "Demo12345"
BUSINESS_NAME = "Al-Noor Traders"


def build(app=None):
    app = app or create_app()
    with app.app_context():
        if User.query.filter_by(email=DEMO_EMAIL).first():
            print("Showcase user already exists — nothing to do.")
            print(f"Login: {DEMO_EMAIL} / {DEMO_PASSWORD}")
            return

        # ---------------------------------------------------------------- user
        user = User(name="Muhammad Ahmed", email=DEMO_EMAIL, role="Manager")
        user.set_password(DEMO_PASSWORD)
        db.session.add(user)
        db.session.flush()
        db.session.add(UserSettings(user_id=user.id, currency="PKR"))

        # ------------------------------------------------------------ business
        business = Business(
            user_id=user.id,
            name=BUSINESS_NAME,
            logo="images/demo/logo-alnoor.png",
            owner_name="Muhammad Ahmed",
            address="Office 14, 2nd Floor, Gulberg Business Centre, Main Boulevard, Lahore",
            phone="+92 42 3577 8890",
            email="accounts@alnoortraders.pk",
            business_type="Trading & Distribution",
            currency="PKR",
            fy_start=date(2026, 1, 1),
            fy_end=date(2026, 12, 31),
            accounting_method="Accrual",
            description="Distribution of computer accessories and office equipment "
                        "across Punjab. Demo company created by seed_showcase.py.",
        )
        db.session.add(business)
        db.session.flush()

        db.session.add(AccountingPeriod(business_id=business.id,
                                        label="1 Jan 2026 - 31 Dec 2026",
                                        kind="Yearly",
                                        start_date=date(2026, 1, 1),
                                        end_date=date(2026, 12, 31),
                                        is_active=True))

        # ------------------------------------------------------------ branches
        hq = Branch(business_id=business.id, code="LHR", name="Lahore Head Office",
                    country="Pakistan", city="Lahore", currency="PKR", is_hq=True,
                    manager_name="Muhammad Ahmed", phone="+92 42 3577 8890",
                    notes="Head office, warehouse and counter sales.")
        dubai = Branch(business_id=business.id, code="DXB", name="Dubai Branch",
                       country="United Arab Emirates", city="Dubai", currency="AED",
                       manager_name="Bilal Ahmed", phone="+971 4 555 1212",
                       notes="Overseas branch - books stay in PKR, the branch keeps its "
                             "own currency for local reporting.")
        db.session.add_all([hq, dubai])
        db.session.flush()
        db.session.commit()

        # --------------------------------------------------- chart of accounts
        acc = {}
        for code, name, category, sub in DEFAULT_CHART:
            account = Account(business_id=business.id, code=code, name=name,
                              category=category, subcategory=sub,
                              normal_balance=NORMAL_BALANCE[category])
            db.session.add(account)
            db.session.flush()
            acc[code] = account.id
        db.session.commit()

        # ------------------------------------------------------------ vouchers
        def post(no, day, etype, desc, lines):
            return create_entry(
                business.id, user.id,
                {"voucher_no": no, "entry_date": day, "entry_type": etype,
                 "description": desc, "narration": desc},
                [{"account_id": str(aid), "debit": dr, "credit": cr, "description": desc}
                 for aid, dr, cr in lines],
                status="posted",
            )

        #                                                code, debit, credit
        vouchers = [
            # ---- January -----------------------------------------------------
            ("JV-0001", "2026-01-02", "Capital", "Owner introduced capital",
             [(acc["1000"], "1500000", "0"), (acc["3000"], "0", "1500000")]),
            ("JV-0002", "2026-01-04", "Cash Payment", "Office furniture purchased",
             [(acc["1050"], "180000", "0"), (acc["1000"], "0", "180000")]),
            ("JV-0003", "2026-01-11", "Cash Purchase", "Opening stock - accessories lot",
             [(acc["5000"], "520000", "0"), (acc["1000"], "0", "520000")]),
            ("JV-0004", "2026-01-24", "Cash Sale", "Counter sales - January",
             [(acc["1000"], "640000", "0"), (acc["4000"], "0", "640000")]),

            # ---- February ----------------------------------------------------
            ("JV-0005", "2026-02-03", "Credit Purchase", "Stock on credit - TechLink (Pvt) Ltd",
             [(acc["5000"], "380000", "0"), (acc["2000"], "0", "380000")]),
            ("JV-0006", "2026-02-12", "Cash Sale", "Counter sales - February",
             [(acc["1000"], "720000", "0"), (acc["4000"], "0", "720000")]),
            ("JV-0007", "2026-02-28", "Expense", "Salaries for February",
             [(acc["5040"], "145000", "0"), (acc["1000"], "0", "145000")]),
            ("JV-0008", "2026-02-28", "Expense", "Showroom rent - February",
             [(acc["5050"], "90000", "0"), (acc["1000"], "0", "90000")]),

            # ---- March -------------------------------------------------------
            ("JV-0009", "2026-03-06", "Credit Sale", "Sales to Al-Karam Computers",
             [(acc["1020"], "460000", "0"), (acc["4000"], "0", "460000")]),
            ("JV-0010", "2026-03-20", "Cash Receipt", "Recovery from Al-Karam Computers",
             [(acc["1000"], "300000", "0"), (acc["1020"], "0", "300000")]),
            ("JV-0011", "2026-03-25", "Expense", "Electricity & internet - March",
             [(acc["5060"], "38500", "0"), (acc["1000"], "0", "38500")]),
            ("JV-0012", "2026-03-27", "Expense", "Ramzan marketing campaign",
             [(acc["5070"], "65000", "0"), (acc["1000"], "0", "65000")]),

            # ---- April -------------------------------------------------------
            ("JV-0013", "2026-04-05", "Cash Purchase", "Stock replenishment - April",
             [(acc["5000"], "410000", "0"), (acc["1000"], "0", "410000")]),
            ("JV-0014", "2026-04-18", "Cash Sale", "Counter sales - April",
             [(acc["1000"], "810000", "0"), (acc["4000"], "0", "810000")]),
            ("JV-0015", "2026-04-29", "Bank Deposit", "Cash deposited into bank",
             [(acc["1010"], "250000", "0"), (acc["1000"], "0", "250000")]),

            # ---- May ---------------------------------------------------------
            ("JV-0016", "2026-05-08", "Credit Sale", "Sales to Metro Stationery Mart",
             [(acc["1020"], "520000", "0"), (acc["4000"], "0", "520000")]),
            ("JV-0017", "2026-05-19", "Cash Payment", "Payment to TechLink (Pvt) Ltd",
             [(acc["2000"], "300000", "0"), (acc["1000"], "0", "300000")]),
            ("JV-0018", "2026-05-30", "Expense", "Salaries for May",
             [(acc["5040"], "150000", "0"), (acc["1000"], "0", "150000")]),

            # ---- June --------------------------------------------------------
            ("JV-0019", "2026-06-15", "Cash Sale", "Counter sales - June",
             [(acc["1000"], "930000", "0"), (acc["4000"], "0", "930000")]),
            ("JV-0020", "2026-06-30", "Expense", "Showroom rent - June",
             [(acc["5050"], "90000", "0"), (acc["1000"], "0", "90000")]),

            # ---- July --------------------------------------------------------
            ("JV-0021", "2026-07-07", "Credit Purchase", "Stock on credit - Digital World",
             [(acc["5000"], "440000", "0"), (acc["2000"], "0", "440000")]),
            ("JV-0022", "2026-07-22", "Cash Sale", "Counter sales - July",
             [(acc["1000"], "1020000", "0"), (acc["4000"], "0", "1020000")]),

            # ---- August ------------------------------------------------------
            ("JV-0023", "2026-08-12", "Cash Sale", "Counter sales - August",
             [(acc["1000"], "1150000", "0"), (acc["4000"], "0", "1150000")]),
            ("JV-0024", "2026-08-26", "Expense", "Back-to-school advertising",
             [(acc["5070"], "80000", "0"), (acc["1000"], "0", "80000")]),
        ]
        # vouchers from July onwards are booked at the Dubai branch, everything
        # before that belongs to the Lahore head office
        overseas = {"JV-0021", "JV-0023", "JV-0024"}
        for no, day, etype, desc, lines in vouchers:
            entry = post(no, day, etype, desc, lines)
            entry.branch_id = dubai.id if no in overseas else hq.id
        db.session.commit()
        assert len(vouchers) == 24, "the showcase must contain exactly 24 vouchers"

        # ------------------------------------------------------------ products
        products = [
            Product(business_id=business.id, code="SKU-1001", name="Laptop Pro 15\"",
                    category="Computing", purchase_cost=money("118000"),
                    selling_price=money("139000"), opening_qty=24, reorder_level=6),
            Product(business_id=business.id, code="SKU-1002", name="LED Monitor 24\"",
                    category="Displays", purchase_cost=money("28500"),
                    selling_price=money("36500"), opening_qty=40, reorder_level=10),
            Product(business_id=business.id, code="SKU-1003", name="Office Chair Executive",
                    category="Furniture", purchase_cost=money("21500"),
                    selling_price=money("29800"), opening_qty=32, reorder_level=8),
            Product(business_id=business.id, code="SKU-1004", name="Wireless Mouse",
                    category="Accessories", purchase_cost=money("2100"),
                    selling_price=money("3450"), opening_qty=120, reorder_level=30),
            Product(business_id=business.id, code="SKU-1005", name="Bluetooth Headset",
                    category="Audio", purchase_cost=money("5400"),
                    selling_price=money("8200"), opening_qty=75, reorder_level=20),
            Product(business_id=business.id, code="SKU-1006", name="Gaming Keyboard",
                    category="Accessories", purchase_cost=money("6900"),
                    selling_price=money("9950"), opening_qty=64, reorder_level=15),
        ]
        for product in products:
            db.session.add(product)
        db.session.commit()

        # stock-out movements (quantity / margin reporting)
        for product, qty, day in ((products[0], 9, "2026-08-05"),
                                  (products[1], 26, "2026-07-18"),
                                  (products[2], 18, "2026-06-22"),
                                  (products[3], 64, "2026-08-14"),
                                  (products[4], 31, "2026-05-21"),
                                  (products[5], 22, "2026-04-09")):
            record_sale(business.id, user.id, product, qty, product.selling_price,
                        day, customer="Walk-in counter", post_journal=False)

        # -------------------------------------------------------------- budget
        db.session.add(Budget(business_id=business.id, name="2026 Operating Budget",
                              kind="Yearly", start_date=date(2026, 1, 1),
                              end_date=date(2026, 12, 31),
                              planned_income=money("7000000"),
                              planned_expenses=money("2400000"),
                              notes="Board-approved budget for the 2026 financial year."))
        db.session.commit()

        # a second login with accountant access, so the Manager / Accountant
        # split can be demonstrated on the same books
        accountant = User(name="Sana Iqbal", email="sana@accountingpro.local",
                          role="Accountant", business_id=business.id)
        accountant.set_password("Demo12345")
        db.session.add(accountant)
        db.session.flush()
        db.session.add(UserSettings(user_id=accountant.id, currency="PKR"))
        db.session.commit()

        print("Showcase company created.")
        print(f"  Business : {business.name}")
        print(f"  Vouchers : {len(vouchers)} posted")
        print(f"  Login    : {DEMO_EMAIL}")
        print(f"  Password : {DEMO_PASSWORD}")


if __name__ == "__main__":
    build()
