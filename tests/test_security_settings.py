"""Security configuration checks (NFR-SEC)."""

import importlib

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import Client
from django.urls import reverse

from config.settings import base


def test_argon2_is_the_production_password_hasher():
    assert base.PASSWORD_HASHERS[0].endswith("Argon2PasswordHasher")


def test_debug_is_off_outside_dev():
    assert base.DEBUG is False


def test_prod_settings_refuse_example_secret_key(monkeypatch):
    monkeypatch.setattr(base, "SECRET_KEY", "change-me")
    with pytest.raises(ImproperlyConfigured):
        import config.settings.prod as prod

        importlib.reload(prod)


def test_security_headers_on_login_page(client, db):
    resp = client.get(reverse("accounts:login"))
    assert resp["X-Frame-Options"] == "DENY"
    assert resp["X-Content-Type-Options"] == "nosniff"
    csp = resp["Content-Security-Policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "'unsafe-inline'" not in csp


def test_csrf_is_enforced_on_login(db, manager):
    strict = Client(enforce_csrf_checks=True)
    resp = strict.post(reverse("accounts:login"), {"username": "manager1", "password": "x"})
    assert resp.status_code == 403


def test_session_cookie_is_httponly(client, manager):
    resp = client.post(reverse("accounts:login"), {"username": "manager1", "password": "Correct-Horse-42!"})
    cookie = resp.cookies["cstore_session"]
    assert cookie["httponly"] and cookie["samesite"] == "Lax"
