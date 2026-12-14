"""BR-13 initial setting: approval ON for Write-off and Adjustment, OFF for the rest."""

from django.db import migrations

DOC_TYPES = ["OPN", "GRN", "ISS", "RET", "MOV", "MNO", "MNI", "INC", "RCV", "WOF", "ADJ", "REV"]
ON = {"WOF", "ADJ"}


def seed(apps, schema_editor):
    ApprovalSwitch = apps.get_model("approvals", "ApprovalSwitch")
    for t in DOC_TYPES:
        ApprovalSwitch.objects.get_or_create(doc_type=t, defaults={"requires_approval": t in ON})


class Migration(migrations.Migration):
    dependencies = [("approvals", "0002_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
