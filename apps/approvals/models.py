from django.conf import settings
from django.db import models

from apps.inventory.constants import DocType


class ApprovalSwitch(models.Model):
    """BR-13: whether a document type needs AGM approval before it is posted."""

    doc_type = models.CharField(max_length=3, choices=DocType.choices, unique=True)
    requires_approval = models.BooleanField(default=False)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["doc_type"]

    def __str__(self):
        return f"{self.doc_type}: {'approval' if self.requires_approval else 'direct'}"

    @classmethod
    def required(cls, doc_type) -> bool:
        return cls.objects.filter(doc_type=doc_type, requires_approval=True).exists()


class ApprovalDecision(models.Model):
    class Decision(models.TextChoices):
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    document = models.ForeignKey("inventory.StockDocument", on_delete=models.PROTECT, related_name="decisions")
    decision = models.CharField(max_length=8, choices=Decision.choices)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(auto_now_add=True)
    comment = models.TextField(blank=True)

    class Meta:
        ordering = ["-decided_at"]
