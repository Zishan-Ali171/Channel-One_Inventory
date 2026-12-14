"""Create the first Super Administrator interactively.

    python manage.py create_superadmin

The password is typed (hidden) by the person running the command; it is
never passed on the command line, so it does not end up in shell history.
"""

import getpass

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import Role, User
from apps.audit.services import record


class Command(BaseCommand):
    help = "Create a Super Administrator account (interactive)."

    def handle(self, *args, **options):
        username = input("Username: ").strip().lower()
        if not username:
            raise CommandError("Username is required.")
        if User.objects.filter(username__iexact=username).exists():
            raise CommandError("That username already exists.")
        full_name = input("Full name: ").strip()
        if not full_name:
            raise CommandError("Full name is required.")
        email = input("Email (optional): ").strip()

        candidate = User(username=username, full_name=full_name, email=email)
        while True:
            pw1 = getpass.getpass("Password: ")
            pw2 = getpass.getpass("Password (again): ")
            if pw1 != pw2:
                self.stderr.write("Passwords do not match.")
                continue
            try:
                password_validation.validate_password(pw1, candidate)
            except ValidationError as exc:
                self.stderr.write(" ".join(exc.messages))
                continue
            break

        with transaction.atomic():
            user = User.objects.create_user(
                username=username,
                email=email,
                password=pw1,
                full_name=full_name,
                role=Role.SUPER_ADMIN,
                must_change_password=False,
            )
            record(
                action="USER_CREATE",
                module="accounts",
                username="system",
                object_type="user",
                object_id=user.pk,
                object_repr=user.username,
                after=user.audit_snapshot(),
                reason="create_superadmin command",
            )
        self.stdout.write(self.style.SUCCESS(f"Super Administrator “{user.username}” created."))
