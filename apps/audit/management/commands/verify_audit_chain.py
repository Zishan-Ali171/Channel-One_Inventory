from django.core.management.base import BaseCommand, CommandError

from apps.audit.services import record, verify_chain


class Command(BaseCommand):
    help = "Re-computes the audit log hash chain and reports the first broken entry, if any."

    def handle(self, *args, **options):
        ok, checked, bad_id, message = verify_chain()
        record(
            action="AUDIT_CHAIN_CHECK",
            module="audit",
            username="system",
            after={"ok": ok, "checked": checked, "first_bad_id": bad_id},
            success=ok,
        )
        if not ok:
            raise CommandError(f"FAILED at entry #{bad_id} after {checked} good entries: {message}")
        self.stdout.write(self.style.SUCCESS(f"OK – {checked} entries verified. {message}"))
