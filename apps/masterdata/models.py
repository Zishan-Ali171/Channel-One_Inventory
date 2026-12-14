"""Reference data: what the store holds and who can hold it.

Records with history are never deleted, only deactivated (FR-MD-06). The
current status, holder and location of a serialized unit are written only by
the posting service (apps.inventory.posting); forms never expose them.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower


class Store(models.Model):
    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=100)

    def __str__(self):
        return self.name

    @classmethod
    def default(cls):
        return cls.objects.order_by("pk").first()


class Category(models.Model):
    code = models.CharField(max_length=2, unique=True, help_text="A–I, as in the Daily Summary")
    name = models.CharField(max_length=80)
    sort_order = models.PositiveSmallIntegerField(default=0)
    item_code_prefix = models.CharField(max_length=6, unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "code"]
        verbose_name_plural = "categories"

    def __str__(self):
        return f"{self.code}. {self.name}"


class UnitOfMeasure(models.Model):
    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=40)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return self.code


class Department(models.Model):
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="department_name_ci_unique")]

    def __str__(self):
        return self.name


class Vendor(models.Model):
    name = models.CharField(max_length=150)
    phone = models.CharField(max_length=40, blank=True)
    address = models.CharField(max_length=250, blank=True)
    is_active = models.BooleanField(default=True)
    proposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="vendor_name_ci_unique")]

    def __str__(self):
        return self.name


class Location(models.Model):
    class Type(models.TextChoices):
        DISTRICT = "DISTRICT", "District"
        ROOM = "ROOM", "Room"
        SHELF = "SHELF", "Shelf"
        EXTERNAL = "EXTERNAL", "External place"

    name = models.CharField(max_length=100)
    type = models.CharField(max_length=10, choices=Type.choices, default=Type.DISTRICT)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="children")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["type", "name"]
        constraints = [models.UniqueConstraint(Lower("name"), "type", name="location_name_type_ci_unique")]

    def __str__(self):
        return self.name


class Person(models.Model):
    """Anyone who can hold equipment: staff, district correspondents, outsiders."""

    class Type(models.TextChoices):
        STAFF = "STAFF", "Staff"
        CORRESPONDENT = "CORRESPONDENT", "Correspondent"
        EXTERNAL = "EXTERNAL", "External"

    class Employment(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        LEFT = "LEFT", "Left"

    name = models.CharField(max_length=120)
    employee_id = models.CharField(max_length=30, null=True, blank=True, unique=True)
    designation = models.CharField(max_length=100, blank=True)
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT)
    phone = models.CharField(max_length=40, blank=True)
    type = models.CharField(max_length=15, choices=Type.choices, default=Type.STAFF)
    district = models.ForeignKey(
        Location,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        limit_choices_to={"type": "DISTRICT"},
        help_text="Bureau, for correspondents",
    )
    employment_status = models.CharField(max_length=10, choices=Employment.choices, default=Employment.ACTIVE)
    left_on = models.DateField(null=True, blank=True)
    remarks = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, help_text="Inactive = proposed by a Store Manager, not yet approved")
    proposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "people"
        indexes = [models.Index(Lower("name"), name="person_name_lower_idx")]

    def __str__(self):
        extra = self.district.name if self.type == self.Type.CORRESPONDENT and self.district_id else self.designation
        return f"{self.name} ({extra})" if extra else self.name

    @property
    def can_receive_items(self):
        return self.is_active and self.employment_status == self.Employment.ACTIVE

    AUDIT_FIELDS = (
        "name",
        "employee_id",
        "designation",
        "department_id",
        "phone",
        "type",
        "district_id",
        "employment_status",
        "left_on",
        "remarks",
        "is_active",
    )


class Item(models.Model):
    class Tracking(models.TextChoices):
        SERIAL = "SERIAL", "Serialized (each unit has a serial)"
        QTY = "QTY", "Quantity only"

    item_code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=200)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="items")
    brand = models.CharField(max_length=100, blank=True)
    model = models.CharField(max_length=100, blank=True)
    uom = models.ForeignKey(UnitOfMeasure, on_delete=models.PROTECT, verbose_name="unit of measure")
    tracking = models.CharField(max_length=6, choices=Tracking.choices, default=Tracking.QTY)
    min_stock = models.PositiveIntegerField(default=0)
    max_stock = models.PositiveIntegerField(null=True, blank=True)
    default_warranty_months = models.PositiveSmallIntegerField(null=True, blank=True)
    summary_row_order = models.PositiveIntegerField(default=0, help_text="Row position within its category")
    is_active = models.BooleanField(default=True)
    proposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    remarks = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["category__sort_order", "summary_row_order", "name"]
        constraints = [
            models.UniqueConstraint(Lower("name"), condition=Q(is_active=True), name="item_active_name_ci_unique"),
            models.CheckConstraint(
                condition=Q(max_stock__isnull=True) | Q(max_stock__gte=models.F("min_stock")), name="item_max_ge_min"
            ),
        ]

    def __str__(self):
        return f"{self.item_code} · {self.name}"

    @property
    def is_serial(self):
        return self.tracking == self.Tracking.SERIAL

    AUDIT_FIELDS = (
        "item_code",
        "name",
        "category_id",
        "brand",
        "model",
        "uom_id",
        "tracking",
        "min_stock",
        "max_stock",
        "default_warranty_months",
        "summary_row_order",
        "is_active",
        "remarks",
    )


def normalise_serial(value: str) -> str:
    return " ".join((value or "").split()).upper()


class AssetUnit(models.Model):
    """One physical unit of a serialized item. Created when it is received."""

    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="units")
    serial_no = models.CharField(max_length=100)
    unit_label = models.CharField(max_length=30, blank=True, help_text='e.g. "Unit-7", "Card 13"')
    asset_tag = models.CharField(max_length=30, null=True, blank=True, unique=True)
    receipt_line = models.ForeignKey(
        "inventory.DocumentLine", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    warranty_until = models.DateField(null=True, blank=True)
    # --- written only by apps.inventory.posting -------------------------------
    # status NULL = not on the books (e.g. a reversed receipt).
    status = models.CharField(max_length=20, null=True, blank=True)  # noqa: DJ001 NULL = not on the books
    holder = models.ForeignKey(Person, null=True, blank=True, on_delete=models.PROTECT, related_name="units_held")
    location = models.ForeignKey(Location, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    status_since = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=0)
    # ---------------------------------------------------------------------------
    remarks = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["item", "unit_label", "serial_no"]
        constraints = [
            models.UniqueConstraint(fields=["item", "serial_no"], name="unit_serial_per_item_unique"),
            models.UniqueConstraint(
                fields=["item", "unit_label"], condition=~Q(unit_label=""), name="unit_label_per_item_unique"
            ),
        ]

    def __str__(self):
        label = f"{self.unit_label} · " if self.unit_label else ""
        return f"{self.item.name} · {label}S/N {self.serial_no}"

    def save(self, *args, **kwargs):
        self.serial_no = normalise_serial(self.serial_no)
        self.asset_tag = normalise_serial(self.asset_tag) or None
        self.unit_label = (self.unit_label or "").strip()
        super().save(*args, **kwargs)

    AUDIT_FIELDS = ("serial_no", "unit_label", "asset_tag", "warranty_until", "remarks")
