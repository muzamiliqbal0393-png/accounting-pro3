"""
Application configuration for MIZAN.

Works in two shapes:

* local / VPS / container  - data lives next to the code (``accounting_pro.db``)
* serverless (Vercel etc.) - the code bundle is read-only, so the database and the
  upload folders are redirected to the writable temp directory and the bundled
  demo database is copied there on the first request of each instance.
"""
import os
import shutil
import tempfile
from decimal import Decimal

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

# Vercel sets VERCEL=1; AWS Lambda (and therefore Vercel's Python runtime) sets
# AWS_LAMBDA_FUNCTION_NAME.  Either one means "read-only bundle, writable /tmp".
IS_SERVERLESS = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))

# Where the SQLite file and the upload folders live.
DATA_DIR = os.path.abspath(
    os.environ.get("ACCOUNTING_PRO_DATA_DIR")
    or (os.path.join(tempfile.gettempdir(), "accounting-pro-data")
        if IS_SERVERLESS else BASE_DIR)
)

# Copy the demo database shipped with the repo into DATA_DIR on a cold start.
SEED_FROM_BUNDLE = os.environ.get("ACCOUNTING_PRO_SEED_FROM_BUNDLE", "1") != "0"

DB_FILENAME = "accounting_pro.db"


def _user_count(path):
    """Number of user rows in a SQLite file (0 when unreadable / not a DB)."""
    import sqlite3
    try:
        con = sqlite3.connect(path)
        try:
            return int(con.execute("SELECT COUNT(*) FROM users").fetchone()[0])
        finally:
            con.close()
    except Exception:
        return 0


def prepare_data_dir():
    """Make sure the writable data directory exists and holds the demo database.

    On a normal install this is a no-op: the database already sits next to the
    code.  In a serverless deployment the bundle is read-only, so the bundled
    demo database is copied into the temp directory once per instance.

    A previously created *empty* shell (a /tmp volume that survived from an
    earlier boot) is refreshed from the bundle, so the seeded demo accounts
    (mayo@ / demo@ / ahmed@) are always present after a deploy.
    """
    os.makedirs(DATA_DIR, exist_ok=True)
    target = os.path.join(DATA_DIR, DB_FILENAME)
    bundled = os.path.join(BASE_DIR, DB_FILENAME)

    if not (SEED_FROM_BUNDLE and os.path.exists(bundled)):
        return target

    if not os.path.exists(target):
        shutil.copyfile(bundled, target)
        return target

    # The target already exists: refresh it.
    #   • serverless  → every boot (each instance has its own /tmp and the
    #     bundle is the only trustworthy copy of the seeded demo data)
    #   • local       → only when it holds no accounts at all
    if IS_SERVERLESS:
        try:
            if os.path.getsize(bundled) > 0:
                shutil.copyfile(bundled, target)
        except Exception:
            pass
    else:
        try:
            if _user_count(target) == 0 and _user_count(bundled) > 0:
                shutil.copyfile(bundled, target)
        except Exception:
            pass
    return target


# ---------------------------------------------------------------------------
# Hosted libSQL / Turso support (optional, env-driven)
# ---------------------------------------------------------------------------
# When DATABASE_URL points at a hosted libSQL database (Turso) the driver is
# ``sqlalchemy-libsql``; SQLAlchemy needs the URL rewritten to
# ``sqlite+libsql://...`` and the auth token passed as a connect argument.
# Nothing changes for the normal local/VM SQLite install.
RAW_DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "sqlite:///" + os.path.join(DATA_DIR, DB_FILENAME),
).strip()

TURSO_AUTH_TOKEN = (os.environ.get("TURSO_AUTH_TOKEN")
                    or os.environ.get("DATABASE_AUTH_TOKEN")
                    or "")


def local_file_from_libsql(url):
    """Return a plain ``sqlite:///`` URL when a libSQL URL is really a local file.

    The libsql driver is meant for hosted endpoints.  When the URL carries an
    absolute file path (``libsql:///tmp/app.db`` or ``sqlite+libsql:///tmp/app.db``)
    the stdlib ``sqlite3`` driver reads the very same file and is dramatically
    faster, because every libsql call otherwise goes through a driver round-trip.
    Hosted endpoints (a real host in the URL) are left alone.
    """
    for scheme in ("sqlite+libsql://", "libsql://"):
        if url.startswith(scheme):
            rest = url[len(scheme):]
            break
    else:
        return None
    rest = rest.split("?", 1)[0].split("#", 1)[0]
    if rest.startswith("file:"):
        rest = rest[len("file:"):]
    if rest.startswith("/"):
        return "sqlite:///" + rest          # -> sqlite:////abs/path
    return None


def normalize_postgres_url(url):
    """Accept the URLs hosted providers hand out for PostgreSQL.

    Neon / Supabase / Railway all print ``postgres://`` or ``postgresql://``;
    SQLAlchemy 2 then looks for psycopg (v3).  The app ships psycopg2, so the
    driver is pinned explicitly and ``sslmode`` stays as the provider wrote it.
    """
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


def normalize_db_url(url):
    """Map hosted libSQL URLs onto the SQLAlchemy libsql dialect.

    Turso endpoints answer plain ``libsql://`` connections with a 308 redirect to
    HTTPS, so ``secure=true`` is added for any remote (hosted) endpoint.  Local
    file paths (``libsql:///path/to.db``) are left untouched.
    """
    url = url.strip()
    if url.startswith(("postgres://", "postgresql://")):
        return normalize_postgres_url(url)
    local = local_file_from_libsql(url)
    if local:
        return local
    if url.startswith("libsql://"):
        rest = url[len("libsql://"):]
        if rest.startswith("/") or rest.startswith("file:"):
            return "sqlite+libsql://" + rest
        url = "sqlite+libsql://" + rest
    elif url.startswith(("https://", "http://")) and ".turso." in url:
        url = "sqlite+libsql://" + url.split("://", 1)[1]
    else:
        return url
    if "secure=" not in url:
        url += ("&" if "?" in url else "?") + "secure=true"
    return url


DATABASE_URI = normalize_db_url(RAW_DATABASE_URL)
IS_REMOTE_DB = DATABASE_URI.startswith("sqlite+libsql://")
ENGINE_OPTIONS = ({"connect_args": {"auth_token": TURSO_AUTH_TOKEN}}
                  if IS_REMOTE_DB and TURSO_AUTH_TOKEN else {})


class Config:
    """Base configuration shared by every environment."""

    # --- Administrator area --------------------------------------------
    # The admin area does not live at /admin any more: it sits on its own
    # secret URL, with its own sign-in. Nothing inside the app links to it.
    # Change the path (or the credentials) with environment variables.
    ADMIN_PATH = os.environ.get("ACCOUNTING_PRO_ADMIN_PATH", "/admin-portal-7h2k").rstrip("/")
    ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@accountingpro.local")
    ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "Admin@12345")
    ADMIN_NAME = os.environ.get("ADMIN_NAME", "System Administrator")

    # --- Security -------------------------------------------------------
    SECRET_KEY = os.environ.get("SECRET_KEY", "accounting-pro-dev-secret-change-me")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 8  # 8 hours

    # --- Database -------------------------------------------------------
    SQLALCHEMY_DATABASE_URI = DATABASE_URI
    SQLALCHEMY_ENGINE_OPTIONS = ENGINE_OPTIONS
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # --- Uploads --------------------------------------------------------
    UPLOAD_FOLDER = os.environ.get("ACCOUNTING_PRO_UPLOAD_DIR",
                                   os.path.join(DATA_DIR, "uploads"))
    MAX_CONTENT_LENGTH = 8 * 1024 * 1024  # 8 MB per request
    ALLOWED_UPLOAD_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp", "pdf",
                                 "doc", "docx", "xls", "xlsx", "csv"}
    ALLOWED_DATA_EXTENSIONS = {"xlsx", "xls", "csv"}

    # --- Business defaults ---------------------------------------------
    DEFAULT_CURRENCY = "PKR"
    CURRENCY_SYMBOL = "Rs."
    # Default accounting period requested for this project
    DEFAULT_PERIOD_START = "2026-01-01"
    DEFAULT_PERIOD_END = "2026-03-31"
    DECIMAL_PLACES = Decimal("0.01")

    # --- Reports --------------------------------------------------------
    REPORT_FOOTER = "Generated by MIZAN - Computerized Accounting System"


class TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_ENGINE_OPTIONS = {}
    SERVER_NAME = "localhost"


def ensure_dirs():
    """Create runtime directories if they do not exist."""
    for path in (Config.UPLOAD_FOLDER,
                 os.path.join(Config.UPLOAD_FOLDER, "logos"),
                 os.path.join(Config.UPLOAD_FOLDER, "attachments"),
                 os.path.join(Config.UPLOAD_FOLDER, "imports"),
                 os.path.join(Config.UPLOAD_FOLDER, "backups")):
        os.makedirs(path, exist_ok=True)
