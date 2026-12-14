import itertools

import pytest

from apps.accounts.models import Role, User

PASSWORD = "Correct-Horse-42!"
_seq = itertools.count(1)


@pytest.fixture
def make_user(db):
    def _make(role=Role.STORE_MANAGER, *, username=None, must_change_password=False, is_active=True, **flags):
        n = next(_seq)
        return User.objects.create_user(
            username=username or f"user{n}",
            password=PASSWORD,
            full_name=f"Test User {n}",
            role=role,
            must_change_password=must_change_password,
            is_active=is_active,
            **flags,
        )

    return _make


@pytest.fixture
def superadmin(make_user):
    return make_user(Role.SUPER_ADMIN, username="admin1")


@pytest.fixture
def manager(make_user):
    return make_user(Role.STORE_MANAGER, username="manager1")


@pytest.fixture
def auditor(make_user):
    return make_user(Role.MANAGEMENT, username="auditor1")


@pytest.fixture
def client_for(client):
    def _login(user):
        client.force_login(user)
        return client

    return _login
