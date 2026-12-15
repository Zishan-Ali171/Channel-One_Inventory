"""Production (and UAT) settings. Served over HTTPS behind a reverse proxy."""

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401,F403
from .base import SECRET_KEY, env

DEBUG = False  # never configurable in production

INSECURE_KEYS = {"", "change-me", "django-insecure-change-me"}
if SECRET_KEY in INSECURE_KEYS or len(SECRET_KEY) < 40:
    raise ImproperlyConfigured("SECRET_KEY is missing or is the example value.")

SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=31536000)
SECURE_HSTS_INCLUDE_SUBDOMAINS = False  # other company sites may share the internal domain
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

# Static files get a content hash in their name (app.3f2a….js), so browsers pick up a new
# version right after an update instead of running a cached old script. Needs
# `manage.py collectstatic` on every deployment (see the install guide).
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"},
}

# Deliberately not set for an office-network system, so `check --deploy` should not warn:
#   W005  HSTS for subdomains - would force HTTPS on other internal sites under the same domain.
#   W021  HSTS preload list   - only for public internet sites.
SILENCED_SYSTEM_CHECKS = [*SILENCED_SYSTEM_CHECKS, "security.W005", "security.W021"]  # noqa: F405

if "*" in ALLOWED_HOSTS:  # noqa: F405
    raise ImproperlyConfigured("ALLOWED_HOSTS must list the server's name, not '*'.")
