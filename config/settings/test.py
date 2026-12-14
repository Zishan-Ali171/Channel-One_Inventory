"""Automated tests (pytest). Uses the owner role, which may create the test DB."""

from .base import *  # noqa: F401,F403
from .base import env

DATABASES = {"default": env.db_url("DATABASE_OWNER_URL")}
DATABASES["default"]["TEST"] = {"NAME": "test_cstore"}

# Argon2 is deliberately slow; a fast hasher keeps the suite quick. The real
# hasher order (Argon2 first) is checked in tests/test_security_settings.py.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
