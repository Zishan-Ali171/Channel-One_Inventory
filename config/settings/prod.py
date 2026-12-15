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
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

# Static files get a content hash in their name (app.3f2a….js), so browsers pick up a new
# version right after an update instead of running a cached old script. Needs
# `manage.py collectstatic` on every deployment (see the install guide).
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"},
}
