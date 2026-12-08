"""Deliver sign-in details to a person whose login we just created.

Three places in the product create a login:

* the public ``/register`` page            -> the account owner
* ``/business/new`` (optional login)       -> the owner of a second set of books
* ``/team/add`` (Team & access)            -> an accountant / viewer working
                                             inside an existing business

Every one of them ends here, so the person always receives the same professional
slip: e-mail, password, role, which business the login opens, and the sign-in
address. The password is never stored - it lives only in the slip that is
handed over once (and in the outbox copy).

Delivery:

* if ``SMTP_HOST`` (and friends) is configured the slip is e-mailed for real;
* otherwise it is written to ``<data dir>/outbox/<timestamp>-<email>.txt`` so
  nothing is lost and the Manager can print / forward it from the server.

The screen result is returned as a dict the route stores in the session and
``templates/login_details.html`` renders once.
"""
from __future__ import annotations

import os
import smtplib
from datetime import datetime
from email.message import EmailMessage

import config as cfg

OUTBOX_DIRNAME = "outbox"


def outbox_dir() -> str:
    path = os.path.join(cfg.DATA_DIR, OUTBOX_DIRNAME)
    os.makedirs(path, exist_ok=True)
    return path


def sign_in_url(base_url: str) -> str:
    return (base_url or "").rstrip("/") + "/login"


def slip_text(details: dict) -> str:
    """The plain-text credential slip (also used as the e-mail body)."""
    lines = [
        "ACCOUNTING PRO - sign-in details",
        "=" * 44,
        "",
        f"Name              : {details.get('name') or '-'}",
        f"Login e-mail      : {details.get('email')}",
        f"Password          : {details.get('password')}",
        f"Role              : {details.get('role')}",
        f"Business          : {details.get('business') or 'Set up after first sign-in'}",
        f"Sign in           : {details.get('sign_in_url')}",
        "",
        "Keep this slip safe and change the password after the first sign-in.",
        f"Issued {details.get('issued_at')}",
    ]
    return "\n".join(lines) + "\n"


def _write_outbox(details: dict) -> str:
    stamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    safe = "".join(c if c.isalnum() or c in "-._@" else "_" for c in details["email"])
    path = os.path.join(outbox_dir(), f"{stamp}-{safe}.txt")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(slip_text(details))
    return path


def _send_mail(details: dict) -> tuple[bool, str]:
    host = os.environ.get("SMTP_HOST")
    if not host:
        return False, ""
    port = int(os.environ.get("SMTP_PORT") or 587)
    user = os.environ.get("SMTP_USER") or ""
    password = os.environ.get("SMTP_PASS") or ""
    sender = os.environ.get("MAIL_FROM") or user or "no-reply@accountingpro.local"
    message = EmailMessage()
    message["Subject"] = "Your ACCOUNTING PRO sign-in details"
    message["From"] = sender
    message["To"] = details["email"]
    message.set_content(slip_text(details))
    try:
        with smtplib.SMTP(host, port, timeout=12) as smtp:
            smtp.ehlo()
            if smtp.has_extn("starttls"):
                smtp.starttls()
            if user and password:
                smtp.login(user, password)
            smtp.send_message(message)
        return True, f"emailed to {details['email']}"
    except Exception as exc:                      # noqa: BLE001 - never block a signup
        return False, f"e-mail failed ({exc.__class__.__name__})"


def deliver_login(*, name: str, email: str, password: str, role: str,
                  business: str | None, base_url: str) -> dict:
    """Hand the new login over: outbox copy + optional e-mail + screen card."""
    details = {
        "name": name,
        "email": email,
        "password": password,
        "role": role,
        "business": business,
        "sign_in_url": sign_in_url(base_url),
        "issued_at": datetime.utcnow().strftime("%d %b %Y %H:%M UTC"),
    }
    outbox_path = _write_outbox(details)
    mailed, mail_note = _send_mail(details)
    details["outbox_path"] = outbox_path
    details["mailed"] = mailed
    details["delivery"] = mail_note or f"saved to {os.path.relpath(outbox_path, cfg.DATA_DIR)}"
    details["slip"] = slip_text(details)
    return details
