"""The stock ledger is permanent: no UPDATE or DELETE, for anyone (BR-04)."""

from django.db import migrations

from apps.core.dbutils import append_only_operations


class Migration(migrations.Migration):
    dependencies = [("inventory", "0002_initial")]
    operations = append_only_operations("inventory_ledgerentry")
