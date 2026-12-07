"""Role based access control.

Three roles ship with the product:

    Manager    - the owner / partner. Everything, including deleting posted
                 vouchers, closing the books and managing the team.
    Accountant - does the day-to-day bookkeeping: creates, edits and posts
                 vouchers, keeps the chart of accounts and stock up to date.
                 Cannot delete posted vouchers, close periods or change roles.
    Viewer     - read only. Good for an auditor or a branch manager who only
                 needs the reports.

The matrix below is the single source of truth: routes use ``require`` and
templates use ``can()`` (exposed to Jinja as ``can_do``), so hiding a button
and blocking the route can never drift apart.
"""
from functools import wraps

ROLE_MANAGER = "Manager"
ROLE_ACCOUNTANT = "Accountant"
ROLE_VIEWER = "Viewer"

ROLES = (ROLE_MANAGER, ROLE_ACCOUNTANT, ROLE_VIEWER)

#: permission -> (label, description, roles allowed)
PERMISSIONS = {
    "create_voucher": (
        "Create & edit vouchers",
        "Open the New Transaction form and save drafts",
        {ROLE_MANAGER, ROLE_ACCOUNTANT}),
    "post_voucher": (
        "Post vouchers",
        "Turn a draft into a posted entry that hits the ledger",
        {ROLE_MANAGER, ROLE_ACCOUNTANT}),
    "delete_draft": (
        "Delete drafts",
        "Remove a voucher that was never posted",
        {ROLE_MANAGER, ROLE_ACCOUNTANT}),
    "delete_posted": (
        "Delete posted vouchers",
        "Take a posted voucher out of the books (fully audit-logged)",
        {ROLE_MANAGER}),
    "reverse_voucher": (
        "Reverse / correct posted vouchers",
        "Post a reversal or a corrected voucher",
        {ROLE_MANAGER}),
    "manage_accounts": (
        "Chart of accounts",
        "Add or edit ledger accounts",
        {ROLE_MANAGER, ROLE_ACCOUNTANT}),
    "manage_stock": (
        "Stock management",
        "Products, opening stock and stock movements",
        {ROLE_MANAGER, ROLE_ACCOUNTANT}),
    "manage_periods": (
        "Accounting periods",
        "Create and activate financial periods",
        {ROLE_MANAGER}),
    "close_books": (
        "Close the books",
        "Post closing entries and lock a period",
        {ROLE_MANAGER}),
    "manage_businesses": (
        "Open a new business",
        "Add another set of books under the same login (own chart, periods, branches)",
        {ROLE_MANAGER}),
    "manage_branches": (
        "Branches",
        "Add or edit branches, including overseas ones",
        {ROLE_MANAGER}),
    "manage_team": (
        "Team & access",
        "Invite logins and choose their role",
        {ROLE_MANAGER}),
    "view_audit": (
        "Audit log",
        "See who changed what, and when",
        {ROLE_MANAGER}),
    "manage_settings": (
        "Settings & backup",
        "Business settings, import / export, backups",
        {ROLE_MANAGER}),
}

#: permission -> which roles are allowed (fast lookup)
_MATRIX = {key: value[2] for key, value in PERMISSIONS.items()}


def role_of(user):
    role = getattr(user, "role", None) or ROLE_MANAGER
    return role if role in ROLES else ROLE_ACCOUNTANT


def can(user, permission):
    """True when *user* may perform *permission*."""
    if user is None:
        return False
    allowed = _MATRIX.get(permission)
    if allowed is None:                       # unknown permission = deny
        return False
    return role_of(user) in allowed


def require(permission):
    """Route decorator: 403 page + flash when the role is not allowed."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            from flask import flash, redirect, request, url_for, abort

            from app import current_user
            user = current_user()
            if can(user, permission):
                return view(*args, **kwargs)
            label = PERMISSIONS.get(permission, (permission,))[0]
            if request.method == "GET":
                abort(403)
            flash(f"Your role ({role_of(user)}) cannot {label.lower()}. "
                  "Ask the business owner for Manager access.", "danger")
            return redirect(request.referrer or url_for("dashboard"))
        return wrapped
    return decorator


def matrix_rows():
    """Data for the access-matrix table shown on the Team & access card."""
    rows = []
    for permission, (label, description, allowed) in PERMISSIONS.items():
        rows.append({
            "key": permission,
            "label": label,
            "description": description,
            "manager": ROLE_MANAGER in allowed,
            "accountant": ROLE_ACCOUNTANT in allowed,
            "viewer": ROLE_VIEWER in allowed,
        })
    return rows
