"""Single source of truth for who may do what (SRS §7, permissions matrix).

Every view checks a capability with `require_cap` on the server. Templates use
the same capability set only to hide links the user cannot use.
"""

from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied

from .models import Role

SUPER = Role.SUPER_ADMIN
MANAGER = Role.STORE_MANAGER
MGMT = Role.MANAGEMENT


def _rules(user):
    role = user.role
    return {
        # Administration
        "manage_users": role == SUPER,
        "manage_settings": role == SUPER,
        "manage_backups": role == SUPER,
        "manage_masterdata": role == SUPER,
        # Inventory (Phase 4)
        "view_inventory": role in (SUPER, MANAGER, MGMT),
        "operate_inventory": role in (SUPER, MANAGER),
        "request_adjustment": role in (SUPER, MANAGER),
        "approve": role == SUPER or (role == MGMT and user.perm_approver),
        "request_reversal": role == SUPER or (role == MANAGER and user.perm_request_reversal),
        "import": role == SUPER or (role == MANAGER and user.perm_import),
        "view_costs": role == SUPER or (role in (MANAGER, MGMT) and user.perm_view_costs),
        "export": role in (SUPER, MANAGER, MGMT),
        # Audit
        "view_audit_all": role in (SUPER, MGMT),
        "view_audit_own": True,
    }


def capabilities_for(user) -> set[str]:
    if user is None or not user.is_authenticated or not user.is_active:
        return set()
    return {cap for cap, allowed in _rules(user).items() if allowed}


def has_cap(user, cap: str) -> bool:
    if cap not in _rules_keys():
        raise ValueError(f"Unknown capability: {cap}")
    return cap in capabilities_for(user)


def _rules_keys():
    class _Probe:
        role = None
        perm_approver = perm_view_costs = perm_import = perm_request_reversal = False

    return _rules(_Probe()).keys()


def require_cap(cap: str):
    """View decorator: sign-in required, then the capability, else 403 (audited)."""

    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if not has_cap(request.user, cap):
                raise PermissionDenied(cap)
            return view(request, *args, **kwargs)

        return wrapped

    return decorator


# Which optional permission flags make sense for which role (used by forms).
FLAGS_BY_ROLE = {
    SUPER: set(),
    MANAGER: {"perm_view_costs", "perm_import", "perm_request_reversal"},
    MGMT: {"perm_approver", "perm_view_costs"},
}
