"""Pre-flight checks for a voucher, written for a non-accountant.

`accounting.journal` raises on the *first* problem it meets. That is correct
for the books, but a poor experience: the user fixes one line, presses Post,
and gets told about the next one. This module looks at the whole voucher and
returns every problem at once, each with a plain-language explanation, so the
New Transaction page can show a professional error report.

    result = validate_voucher(business, data, rows)
    if result["errors"]:
        render_template(..., issues=result)

Errors block posting. Warnings are shown but never block - they are the things
an accountant would raise an eyebrow at (a future date, a duplicate reference,
the same account on both sides).
"""
from datetime import date
from decimal import Decimal, InvalidOperation

from models import AccountingPeriod, JournalEntry, money, ZERO


def _amount(raw):
    if raw is None:
        return ZERO
    if isinstance(raw, Decimal):
        return money(raw)
    text = str(raw).strip().replace(",", "").replace("Rs.", "").replace("₨", "")
    if text in ("", "-"):
        return ZERO
    try:
        return money(Decimal(text))
    except InvalidOperation:
        raise ValueError(text)


def _parse_date(raw):
    if isinstance(raw, date):
        return raw
    if not raw:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y"):
        try:
            from datetime import datetime
            return datetime.strptime(str(raw).strip()[:10], fmt).date()
        except ValueError:
            continue
    return None


def _issue(level, title, message, field=None, hint=None):
    return {"level": level, "title": title, "message": message,
            "field": field, "hint": hint}


def validate_voucher(business, data, rows, entry=None, today=None):
    """Check a whole voucher and return ``{errors, warnings, ok}``."""
    errors, warnings = [], []
    today = today or date.today()

    # -- amounts and accounts ------------------------------------------------
    debit_total, credit_total = ZERO, ZERO
    used_accounts = {}
    filled = 0
    for idx, raw in enumerate(rows, start=1):
        account_id = str(raw.get("account_id") or "").strip()
        try:
            debit = _amount(raw.get("debit"))
            credit = _amount(raw.get("credit"))
        except ValueError as exc:
            errors.append(_issue(
                "error", f"Line {idx}: amount is not a number",
                f"'{exc.args[0]}' cannot be read as an amount.",
                field=f"debit_{idx}",
                hint="Type digits only, e.g. 12500 or 12,500."))
            continue

        if not account_id and debit == 0 and credit == 0:
            continue                                   # empty row, skip
        filled += 1

        if not account_id:
            errors.append(_issue(
                "error", f"Line {idx}: no account chosen",
                "This line has an amount but no account, so the entry cannot "
                "be posted.",
                field=f"account_id_{idx}",
                hint="Pick the account this amount belongs to."))
            continue
        if debit > 0 and credit > 0:
            errors.append(_issue(
                "error", f"Line {idx}: debit and credit on the same line",
                "An amount is either a debit or a credit, never both.",
                field=f"debit_{idx}",
                hint="Clear one of the two amounts."))
        if debit == 0 and credit == 0:
            warnings.append(_issue(
                "warning", f"Line {idx}: account with no amount",
                "This line will be ignored because no amount is entered.",
                field=f"debit_{idx}"))

        used_accounts.setdefault(account_id, {"debit": ZERO, "credit": ZERO, "line": idx})
        used_accounts[account_id]["debit"] += debit
        used_accounts[account_id]["credit"] += credit
        debit_total += debit
        credit_total += credit

    if filled == 0:
        errors.append(_issue(
            "error", "Nothing to post",
            "No amounts have been entered on any line.",
            hint="Pick a template at the top of the page, or type a debit and "
                 "a credit."))
    elif filled == 1:
        errors.append(_issue(
            "error", "Double entry needs two lines",
            "A voucher must touch at least two accounts - one debit and one "
            "credit.",
            hint="Add the opposite side, e.g. Cash against Sales."))

    # -- balance -------------------------------------------------------------
    difference = money(debit_total - credit_total)
    if filled and difference != 0:
        errors.append(_issue(
            "error", "Debit and credit do not match",
            f"Total debit is {money(debit_total):,.2f} and total credit is "
            f"{money(credit_total):,.2f} - a difference of "
            f"{money(abs(difference)):,.2f}.",
            hint="Press Auto-balance on the totals strip to fill the missing "
                 "amount, or correct the figures."))

    if filled and debit_total == 0 and credit_total == 0:
        errors.append(_issue(
            "error", "Amounts are zero",
            "Every line is zero, so there is nothing to post."))

    # -- same account on both sides -----------------------------------------
    for account_id, sums in used_accounts.items():
        if sums["debit"] > 0 and sums["credit"] > 0:
            warnings.append(_issue(
                "warning", f"Account used twice on opposite sides (line {sums['line']})",
                "The same account carries both a debit and a credit. It is "
                "allowed, but usually the two can be netted into one line."))

    # -- header --------------------------------------------------------------
    entry_date = _parse_date(data.get("entry_date"))
    if entry_date is None:
        errors.append(_issue(
            "error", "Date is missing or invalid",
            "Every voucher needs a transaction date in yyyy-mm-dd form.",
            field="entry_date",
            hint="Pick the date the transaction actually happened."))
    else:
        if entry_date > today:
            warnings.append(_issue(
                "warning", "Date is in the future",
                f"{entry_date:%d %b %Y} has not happened yet. Post it only for "
                "a genuine future-dated transaction.",
                field="entry_date"))
        periods = (AccountingPeriod.query
                   .filter_by(business_id=business.id)
                   .order_by(AccountingPeriod.start_date).all())
        if periods:
            inside = [p for p in periods if p.start_date <= entry_date <= p.end_date]
            if not inside:
                warnings.append(_issue(
                    "warning", "Date is outside every accounting period",
                    f"{entry_date:%d %b %Y} does not fall inside any period of "
                    f"this business ({periods[0].label} is the earliest).",
                    field="entry_date",
                    hint="Add a period on the Business Profile page, or change "
                         "the date."))
            closed = [p for p in inside if p.is_closed]
            if closed and not (entry and entry.status != "posted"):
                errors.append(_issue(
                    "error", "Period is closed",
                    f"{closed[0].label} is closed. Nothing can be posted into a "
                    "closed period.",
                    field="entry_date",
                    hint="Pick an open period or ask the owner to reopen it."))

    voucher_no = (data.get("voucher_no") or "").strip()
    if voucher_no:
        query = JournalEntry.query.filter_by(business_id=business.id,
                                             voucher_no=voucher_no)
        if entry is not None:
            query = query.filter(JournalEntry.id != entry.id)
        if query.first():
            errors.append(_issue(
                "error", "Voucher number already used",
                f"'{voucher_no}' exists already. Voucher numbers must be unique.",
                field="voucher_no",
                hint="Use the suggested next number, or change it."))

    reference = (data.get("reference") or "").strip()
    if reference:
        query = JournalEntry.query.filter_by(business_id=business.id,
                                             reference=reference)
        if entry is not None:
            query = query.filter(JournalEntry.id != entry.id)
        if query.first():
            warnings.append(_issue(
                "warning", "Reference appears twice",
                f"'{reference}' is already used on another voucher. Two vouchers "
                "with the same invoice number are easy to double-count.",
                field="reference"))

    if not (data.get("description") or "").strip():
        warnings.append(_issue(
            "warning", "Description is empty",
            "A short description makes the journal readable months later.",
            field="description"))

    balance_ok = difference == 0 and filled >= 2
    return {"errors": errors, "warnings": warnings,
            "ok": not errors,
            "debit_total": debit_total, "credit_total": credit_total,
            "difference": difference, "balanced": balance_ok}
