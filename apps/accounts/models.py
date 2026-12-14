from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models
from django.db.models.functions import Lower


class Role(models.TextChoices):
    SUPER_ADMIN = "SUPER_ADMIN", "Super Administrator"
    STORE_MANAGER = "STORE_MANAGER", "Store Manager"
    MANAGEMENT = "MANAGEMENT", "Management / Auditor"


class CaseInsensitiveUserManager(UserManager):
    def get_by_natural_key(self, username):
        return self.get(username__iexact=username)

    def create_user(self, username, email=None, password=None, **extra_fields):
        return super().create_user(username.strip().lower(), email, password, **extra_fields)


class User(AbstractUser):
    """A person who signs in. Store recipients (correspondents etc.) are not users."""

    full_name = models.CharField(max_length=120)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.STORE_MANAGER)

    # Extra permissions that can be granted on top of the role (see permissions.py).
    perm_approver = models.BooleanField("Approver (AGM)", default=False)
    perm_view_costs = models.BooleanField("Can view costs", default=False)
    perm_import = models.BooleanField("Can import data", default=False)
    perm_request_reversal = models.BooleanField("Can request reversals", default=False)

    must_change_password = models.BooleanField(default=True)
    password_changed_at = models.DateTimeField(null=True, blank=True)

    objects = CaseInsensitiveUserManager()

    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        ordering = ["full_name"]
        constraints = [
            models.UniqueConstraint(Lower("username"), name="accounts_user_username_ci_unique"),
        ]

    def __str__(self):
        return f"{self.full_name} ({self.username})"

    def save(self, *args, **kwargs):
        self.username = (self.username or "").strip().lower()
        # Access is governed only by `role`; Django's staff/superuser flags are
        # never used (there is no Django admin site in this project).
        self.is_staff = False
        self.is_superuser = False
        super().save(*args, **kwargs)

    # Fields recorded in the audit log when a user is changed (never the password).
    AUDIT_FIELDS = (
        "username",
        "full_name",
        "email",
        "role",
        "is_active",
        "perm_approver",
        "perm_view_costs",
        "perm_import",
        "perm_request_reversal",
        "must_change_password",
    )

    def audit_snapshot(self) -> dict:
        return {f: getattr(self, f) for f in self.AUDIT_FIELDS}
