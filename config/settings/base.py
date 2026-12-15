"""Base settings shared by every environment.

Environment-specific values come from environment variables or a local `.env`
file (never committed). See `.env.example` for the full list.
"""

from datetime import timedelta
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

# --- Core -----------------------------------------------------------------
SECRET_KEY = env("SECRET_KEY")
DEBUG = False
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "axes",
    "csp",
    "apps.core",
    "apps.audit",
    "apps.accounts",
    "apps.masterdata",
    "apps.inventory",
    "apps.approvals",
    "apps.legacy",
    "apps.reports",
    "apps.imports",
    "apps.backups",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "csp.middleware.CSPMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.audit.middleware.AuditContextMiddleware",
    "apps.core.middleware.SessionTimeoutMiddleware",
    "apps.core.middleware.ForcePasswordChangeMiddleware",
    "apps.core.middleware.SecurityHeadersMiddleware",
    # Must stay last: axes inspects the final response of login attempts.
    "axes.middleware.AxesMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.app_context",
            ],
        },
    },
]

# --- Database -------------------------------------------------------------
# The application normally connects as the limited "app" role. Schema
# migrations (and the test runner, which must create a test database) use the
# "owner" role. Set USE_OWNER_DB=1 for those commands (scripts do this).
_db_url_var = "DATABASE_OWNER_URL" if env.bool("USE_OWNER_DB", default=False) else "DATABASE_URL"
DATABASES = {"default": env.db_url(_db_url_var)}
DATABASES["default"]["ATOMIC_REQUESTS"] = False
DATABASES["default"]["CONN_MAX_AGE"] = 60
# Name of the limited application role; migrations revoke rights from it on
# append-only tables.
APP_DB_ROLE = env("APP_DB_ROLE", default="cstore_app")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Authentication -------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "core:dashboard"
LOGOUT_REDIRECT_URL = "accounts:login"

# Login attempt protection (django-axes). Lock by username so one person's
# mistakes do not lock out colleagues sharing the same office IP address.
AXES_FAILURE_LIMIT = env.int("LOGIN_MAX_FAILURES", default=5)
AXES_COOLOFF_TIME = timedelta(minutes=env.int("LOGIN_LOCKOUT_MINUTES", default=15))
# Lock by username only: all staff reach the server through the same office
# network address, so locking by IP would lock out everyone at once.
AXES_LOCKOUT_PARAMETERS = ["username"]
SILENCED_SYSTEM_CHECKS = ["axes.W006"]
AXES_RESET_ON_SUCCESS = True
AXES_LOCKOUT_TEMPLATE = "accounts/locked_out.html"
AXES_VERBOSE = False

# --- Sessions -------------------------------------------------------------
SESSION_IDLE_MINUTES = env.int("SESSION_IDLE_MINUTES", default=30)
SESSION_ABSOLUTE_HOURS = env.int("SESSION_ABSOLUTE_HOURS", default=12)
SESSION_COOKIE_AGE = SESSION_ABSOLUTE_HOURS * 3600
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_NAME = "cstore_session"
CSRF_COOKIE_NAME = "cstore_csrf"
# No page script reads the CSRF cookie (forms carry the token), so hide it from JavaScript.
CSRF_COOKIE_HTTPONLY = True

# --- Security headers -----------------------------------------------------
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
# Browser features this app never uses are switched off (added by SecurityHeadersMiddleware).
PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()"
CONTENT_SECURITY_POLICY = {
    "DIRECTIVES": {
        "default-src": ["'self'"],
        "img-src": ["'self'", "data:"],
        "style-src": ["'self'"],
        "script-src": ["'self'"],
        "frame-ancestors": ["'none'"],
        "form-action": ["'self'"],
        "base-uri": ["'self'"],
        "object-src": ["'none'"],
        "connect-src": ["'self'"],
    }
}

# --- Internationalisation / time ------------------------------------------
LANGUAGE_CODE = "en-gb"
TIME_ZONE = env("TIME_ZONE", default="Asia/Dhaka")
USE_I18N = False
USE_TZ = True
DATE_FORMAT = "d-m-Y"
DATETIME_FORMAT = "d-m-Y H:i"

# --- Static files ---------------------------------------------------------
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = Path(env("STATIC_ROOT", default=str(BASE_DIR / "staticfiles")))

# Client address for the audit log: see apps/audit/context.py. Off unless a reverse proxy
# on this server sets X-Forwarded-For (production .env).
TRUST_X_FORWARDED_FOR = env.bool("TRUST_X_FORWARDED_FOR", default=False)
TRUSTED_PROXIES = env.list("TRUSTED_PROXIES", default=["127.0.0.1", "::1"])

# --- Application ----------------------------------------------------------
ORG_NAME = env("ORG_NAME", default="ONE Entertainment Limited")
APP_TITLE = env("APP_TITLE", default="Channel One - Technical Store")
APP_VERSION = "0.8.0-dev"

# --- Backups (FR-BAK) --------------------------------------------------------------
# Folder outside the project and the attachments folder; ideally another disk or NAS.
BACKUP_DIR = env("BACKUP_DIR", default="")
# Role used by pg_dump / pg_restore (needs to read every table): the owner role by default.
BACKUP_DATABASE_URL = env("BACKUP_DATABASE_URL", default=env("DATABASE_OWNER_URL", default=env("DATABASE_URL")))
PG_BIN_DIR = env("PG_BIN_DIR", default="")
BACKUP_RETENTION_DAILY = env.int("BACKUP_RETENTION_DAILY", default=14)
BACKUP_RETENTION_WEEKLY = env.int("BACKUP_RETENTION_WEEKLY", default=8)
BACKUP_RETENTION_MONTHLY = env.int("BACKUP_RETENTION_MONTHLY", default=12)

# --- Audit -------------------------------------------------------------------
# The audit search's "after-hours" filter (FR-AUD-04). There is no shift system
# (staff may work late), so this only marks activity worth a second look; it
# never blocks anyone. Both bounds can be changed in the filter itself.
OFFICE_HOURS_START = env("OFFICE_HOURS_START", default="09:00")
OFFICE_HOURS_END = env("OFFICE_HOURS_END", default="18:00")
# Weekly days off counted as after-hours all day, e.g. "FRI,SAT". Empty = none.
OFFICE_DAYS_OFF = env.list("OFFICE_DAYS_OFF", default=[])

# --- Inventory ---------------------------------------------------------------
# BR-16: documents dated more than this many days back need a Super Admin.
BACKDATE_MAX_DAYS = env.int("BACKDATE_MAX_DAYS", default=7)
# Document attachments live outside static/media and are served only through a
# permission-checked view. Keep this folder out of the web server's reach.
PRIVATE_MEDIA_ROOT = Path(env("PRIVATE_MEDIA_ROOT", default=str(BASE_DIR / "private_media")))
ATTACHMENT_MAX_BYTES = env.int("ATTACHMENT_MAX_MB", default=10) * 1024 * 1024
# Category code whose units are shown on the Memory Card board.
MEMORY_CARD_CATEGORY = env("MEMORY_CARD_CATEGORY", default="G")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {"axes": {"level": "WARNING"}},
}
