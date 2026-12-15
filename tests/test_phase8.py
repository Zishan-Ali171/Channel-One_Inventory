"""Phase 8: production configuration."""

import os
import secrets
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from apps.audit.context import client_ip

BASE_DIR = Path(__file__).resolve().parent.parent


def _req(remote, forwarded=None):
    meta = {"REMOTE_ADDR": remote}
    if forwarded is not None:
        meta["HTTP_X_FORWARDED_FOR"] = forwarded
    return SimpleNamespace(META=meta)


def test_client_address_ignores_forwarded_header_by_default(settings):
    settings.TRUST_X_FORWARDED_FOR = False
    assert client_ip(_req("10.0.0.9", "1.2.3.4")) == "10.0.0.9"


def test_forwarded_header_only_believed_from_a_trusted_proxy(settings):
    settings.TRUST_X_FORWARDED_FOR = True
    settings.TRUSTED_PROXIES = ["127.0.0.1"]
    # A PC on the network cannot claim another address.
    assert client_ip(_req("10.0.0.9", "1.2.3.4")) == "10.0.0.9"
    # Through the proxy, the address the proxy added (right-most) is used, not one the browser sent.
    assert client_ip(_req("127.0.0.1", "6.6.6.6, 10.0.0.9")) == "10.0.0.9"
    assert client_ip(_req("127.0.0.1", "")) == "127.0.0.1"


def _prod_check(**env):
    base = {
        "DJANGO_SETTINGS_MODULE": "config.settings.prod",
        "SECRET_KEY": secrets.token_urlsafe(50),
        "ALLOWED_HOSTS": "store.channelone.local,127.0.0.1",
        "CSRF_TRUSTED_ORIGINS": "https://store.channelone.local",
    }
    full = {**os.environ, **base, **env}
    full.pop("USE_OWNER_DB", None)
    return subprocess.run(
        [sys.executable, "manage.py", "check", "--deploy", "--fail-level", "WARNING"],
        cwd=str(BASE_DIR),
        env=full,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_production_settings_pass_django_deploy_checks():
    r = _prod_check()
    assert r.returncode == 0, r.stderr + r.stdout


@pytest.mark.parametrize(
    "env, message",
    [
        ({"SECRET_KEY": "change-me"}, "SECRET_KEY"),  # pragma: allowlist secret (the example value, must be refused)
        ({"ALLOWED_HOSTS": "*"}, "ALLOWED_HOSTS"),
    ],
)
def test_production_refuses_unsafe_settings(env, message):
    r = _prod_check(**env)
    assert r.returncode != 0 and message in r.stderr


def test_manage_py_takes_settings_module_from_env_file(tmp_path, monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location("manage_under_test", BASE_DIR / "manage.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    fake = tmp_path / "manage.py"
    fake.write_text("")
    (tmp_path / ".env").write_text("SECRET_KEY=abc\nDJANGO_SETTINGS_MODULE=config.settings.prod\n", encoding="utf-8")
    monkeypatch.setattr(mod, "__file__", str(fake))
    assert mod._settings_module_from_env_file() == "config.settings.prod"
