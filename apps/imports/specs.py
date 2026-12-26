"""Import templates (FR-IMP-01): columns, row validation and saving.

Validation runs twice: at preview and again at confirm (data may have changed in
between). Each `validate` returns a list of plain-language problems for one row;
`save` writes one valid row. Opening balances are special: they become Opening
balance *drafts* that the Super Admin reviews and posts like any other document.
"""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q

from apps.inventory.constants import HELD, Status
from apps.masterdata.models import (
    AssetUnit,
    Category,
    Department,
    Item,
    Location,
    Person,
    UnitOfMeasure,
    Vendor,
    normalise_serial,
)
from apps.masterdata.services import generate_item_code


@dataclass
class Column:
    header: str
    key: str
    required: bool = False
    help: str = ""


def text(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def as_int(v, *, minimum=0):
    t = text(v)
    if t == "":
        return None
    try:
        n = int(Decimal(t))
    except (InvalidOperation, ValueError):
        raise ValueError(f"'{t}' is not a whole number") from None
    if n < minimum:
        raise ValueError(f"must be {minimum} or more")
    return n


def as_date(v):
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    t = text(v)
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            d = datetime.strptime(t, fmt).date()
        except ValueError:
            continue
        if not 1990 <= d.year <= 2100:
            raise ValueError(f"'{t}' has an implausible year")
        return d
    raise ValueError(f"'{t}' is not a date (use DD-MM-YYYY)")


def as_money(v):
    t = text(v).replace(",", "")
    if not t:
        return None
    try:
        d = Decimal(t)
    except InvalidOperation:
        raise ValueError(f"'{t}' is not an amount") from None
    if d < 0:
        raise ValueError("cannot be negative")
    return d


STATUS_WORDS = {
    "in hand": Status.IN_HAND,
    "inhand": Status.IN_HAND,
    "stock": Status.STOCK,
    "issue": Status.ISSUED,
    "issued": Status.ISSUED,
    "correspondent": Status.WITH_CORRESPONDENT,
    "out station": Status.OUT_STATION,
    "outstation": Status.OUT_STATION,
    "mnt": Status.IN_MAINTENANCE,
    "mnt/servicing": Status.IN_MAINTENANCE,
    "maintenance": Status.IN_MAINTENANCE,
    "servicing": Status.IN_MAINTENANCE,
    "missing": Status.MISSING,
    "lost": Status.MISSING,
    "damage": Status.DAMAGED,
    "damaged": Status.DAMAGED,
}


def find_person(value):
    t = text(value)
    if not t:
        return None
    matches = list(Person.objects.filter(Q(employee_id__iexact=t) | Q(name__iexact=t), is_active=True)[:2])
    if len(matches) > 1:
        raise ValueError(f"'{t}' matches more than one person; use the employee ID")
    if not matches:
        raise ValueError(f"no active person '{t}' (add them under Holders first)")
    return matches[0]


def find_district(value):
    t = text(value)
    if not t:
        return None
    loc = Location.objects.filter(name__iexact=t, type=Location.Type.DISTRICT).first()
    if loc is None:
        raise ValueError(f"'{t}' is not one of the 64 districts")
    return loc


# --- per-kind specs -------------------------------------------------------------------


class Spec:
    kind = ""
    columns: list = []
    super_only = False
    instructions = ""

    def clean(self, values, seen):
        """Return (cleaned dict, errors). `seen` collects keys to catch duplicates inside the file."""
        raise NotImplementedError

    def save(self, cleaned, user, proposing):
        raise NotImplementedError


class ItemSpec(Spec):
    kind = "ITEMS"
    columns = [
        Column("Item code", "item_code", help="Leave empty to generate one (e.g. CAM-0012)"),
        Column("Name", "name", True),
        Column("Category", "category", True, "Category letter as in the Daily Summary (A, B, C…)"),
        Column("Brand", "brand"),
        Column("Model", "model"),
        Column("Unit", "uom", True, "PCS, SET, M, KG or ROLL"),
        Column("Tracking", "tracking", True, "Serial (each unit has a serial) or Quantity"),
        Column("Min stock", "min_stock"),
        Column("Max stock", "max_stock"),
        Column("Warranty months", "warranty"),
        Column("Row order", "row_order", help="Position in the Daily Summary"),
        Column("Remarks", "remarks"),
    ]

    def clean(self, v, seen):
        errors, c = [], {}
        c["name"] = text(v.get("name"))
        if not c["name"]:
            errors.append("Name is required")
        elif c["name"].lower() in seen:
            errors.append("Same name appears earlier in this file")
        elif Item.objects.filter(name__iexact=c["name"], is_active=True).exists():
            errors.append("An active item with this name already exists")
        seen.add(c["name"].lower())
        if len(c["name"]) > 200:
            errors.append("Name is longer than 200 characters")
        c["item_code"] = text(v.get("item_code")).upper()
        if c["item_code"] and Item.objects.filter(item_code=c["item_code"]).exists():
            errors.append(f"Item code {c['item_code']} is already used")
        c["category"] = Category.objects.filter(code=text(v.get("category")).upper()).first()
        if c["category"] is None:
            errors.append("Category must be the letter of an existing category (A, B, C…)")
        c["uom"] = UnitOfMeasure.objects.filter(code=text(v.get("uom")).upper()).first()
        if c["uom"] is None:
            errors.append("Unit must be PCS, SET, M, KG or ROLL")
        tr = text(v.get("tracking")).lower()
        c["tracking"] = "SERIAL" if tr.startswith("serial") else "QTY" if tr.startswith(("qty", "quant")) else None
        if c["tracking"] is None:
            errors.append("Tracking must be Serial or Quantity")
        for key, label in (
            ("min_stock", "Min stock"),
            ("max_stock", "Max stock"),
            ("warranty", "Warranty months"),
            ("row_order", "Row order"),
        ):
            try:
                c[key] = as_int(v.get(key))
            except ValueError as exc:
                errors.append(f"{label}: {exc}")
        if c.get("max_stock") is not None and (c.get("min_stock") or 0) > c["max_stock"]:
            errors.append("Max stock is below min stock")
        c["brand"], c["model"], c["remarks"] = text(v.get("brand")), text(v.get("model")), text(v.get("remarks"))
        return c, errors

    def save(self, c, user, proposing):
        return Item.objects.create(
            item_code=c["item_code"] or generate_item_code(c["category"]),
            name=c["name"],
            category=c["category"],
            brand=c["brand"],
            model=c["model"],
            uom=c["uom"],
            tracking=c["tracking"],
            min_stock=c["min_stock"] or 0,
            max_stock=c["max_stock"],
            default_warranty_months=c["warranty"],
            summary_row_order=c["row_order"] or 0,
            remarks=c["remarks"],
            is_active=not proposing,
            proposed_by=user if proposing else None,
        ), None


class PersonSpec(Spec):
    kind = "PEOPLE"
    columns = [
        Column("Name", "name", True),
        Column("Type", "type", True, "Staff, Correspondent or External"),
        Column("Employee ID", "employee_id"),
        Column("Designation", "designation"),
        Column("Department", "department", help="Must already exist under Departments"),
        Column("District", "district", help="Required for correspondents"),
        Column("Phone", "phone"),
        Column("Remarks", "remarks"),
    ]

    def clean(self, v, seen):
        errors, c = [], {}
        c["name"] = text(v.get("name"))
        if not c["name"]:
            errors.append("Name is required")
        t = text(v.get("type")).lower()
        c["type"] = {"staff": "STAFF", "correspondent": "CORRESPONDENT", "external": "EXTERNAL"}.get(t)
        if c["type"] is None:
            errors.append("Type must be Staff, Correspondent or External")
        c["employee_id"] = text(v.get("employee_id")) or None
        if c["employee_id"]:
            if c["employee_id"].lower() in seen:
                errors.append("Same employee ID appears earlier in this file")
            elif Person.objects.filter(employee_id__iexact=c["employee_id"]).exists():
                errors.append("Employee ID already exists")
            seen.add(c["employee_id"].lower())
        dep = text(v.get("department"))
        c["department"] = Department.objects.filter(name__iexact=dep).first() if dep else None
        if dep and c["department"] is None:
            errors.append(f"Department '{dep}' does not exist")
        try:
            c["district"] = find_district(v.get("district"))
        except ValueError as exc:
            errors.append(f"District: {exc}")
            c["district"] = None
        if c["type"] == "CORRESPONDENT" and not c.get("district"):
            errors.append("A correspondent needs a district")
        c["designation"], c["phone"], c["remarks"] = (
            text(v.get("designation")),
            text(v.get("phone")),
            text(v.get("remarks")),
        )
        return c, errors

    def save(self, c, user, proposing):
        return Person.objects.create(
            name=c["name"],
            type=c["type"],
            employee_id=c["employee_id"],
            designation=c["designation"],
            department=c["department"],
            district=c["district"],
            phone=c["phone"],
            remarks=c["remarks"],
            is_active=not proposing,
            proposed_by=user if proposing else None,
        ), None


class VendorSpec(Spec):
    kind = "VENDORS"
    columns = [Column("Name", "name", True), Column("Phone", "phone"), Column("Address", "address")]

    def clean(self, v, seen):
        errors, c = [], {"name": text(v.get("name")), "phone": text(v.get("phone")), "address": text(v.get("address"))}
        if not c["name"]:
            errors.append("Name is required")
        elif c["name"].lower() in seen:
            errors.append("Same vendor appears earlier in this file")
        elif Vendor.objects.filter(name__iexact=c["name"]).exists():
            errors.append("This vendor already exists")
        seen.add(c["name"].lower())
        return c, errors

    def save(self, c, user, proposing):
        return Vendor.objects.create(
            name=c["name"],
            phone=c["phone"],
            address=c["address"],
            is_active=not proposing,
            proposed_by=user if proposing else None,
        ), None


class UnitSpec(Spec):
    """Updates details of units already on the books (they are created by receipts or opening balances)."""

    kind = "UNITS"
    super_only = True
    columns = [
        Column("Item code", "item_code", True),
        Column("Serial", "serial", True),
        Column("Unit label", "label", help='e.g. "Unit-7" or "Card 13"'),
        Column("Asset tag", "asset_tag"),
        Column("Warranty until", "warranty_until", help="DD-MM-YYYY"),
        Column("Remarks", "remarks"),
    ]

    def clean(self, v, seen):
        errors, c = [], {}
        item = Item.objects.filter(item_code__iexact=text(v.get("item_code"))).first()
        serial = normalise_serial(text(v.get("serial")))
        c["unit"] = AssetUnit.objects.filter(item=item, serial_no=serial).first() if item and serial else None
        if c["unit"] is None:
            errors.append("No unit with this item code and serial (receive it or add it to the opening balance first)")
        elif c["unit"].pk in seen:
            errors.append("Same unit appears earlier in this file")
        else:
            seen.add(c["unit"].pk)
        c["label"], c["remarks"] = text(v.get("label")), text(v.get("remarks"))
        if len(c["label"]) > 30:
            errors.append("Unit label is longer than 30 characters")
        c["asset_tag"] = normalise_serial(text(v.get("asset_tag"))) or None
        if c["asset_tag"] and len(c["asset_tag"]) > 30:
            errors.append("Asset tag is longer than 30 characters")
        if c["asset_tag"]:
            other = AssetUnit.objects.filter(asset_tag=c["asset_tag"]).exclude(pk=getattr(c["unit"], "pk", None))
            if other.exists():
                errors.append(f"Asset tag {c['asset_tag']} is already on another unit")
        try:
            c["warranty_until"] = as_date(v.get("warranty_until"))
        except ValueError as exc:
            errors.append(f"Warranty until: {exc}")
        return c, errors

    def save(self, c, user, proposing):
        u = c["unit"]
        changes = {}
        for f in ("label", "asset_tag", "warranty_until", "remarks"):
            new = c.get(f)
            attr = "unit_label" if f == "label" else f
            if new not in (None, "") and getattr(u, attr) != new:
                changes[attr] = (getattr(u, attr), new)
                setattr(u, attr, new)
        if changes:
            u.save(update_fields=list(changes))
        return u, changes


class OpeningSpec(Spec):
    kind = "OPENING"
    super_only = True
    columns = [
        Column("Item code", "item_code", True),
        Column("Status", "status", True, "In Hand, Stock, Issue, Correspondent, Out Station, MNT, Missing or Damage"),
        Column("Qty", "qty", True, "1 for each serialized unit"),
        Column("Serial", "serial", help="Required for serialized items: one row per unit"),
        Column("Unit label", "label"),
        Column("Asset tag", "asset_tag"),
        Column("Holder", "holder", help="Employee ID or exact name. Required for Issue, Correspondent, Out Station"),
        Column("District", "district", help="Required for Out Station"),
        Column("Unit cost", "unit_cost"),
        Column("Remarks", "remarks"),
    ]

    def clean(self, v, seen):
        errors, c = [], {}
        c["item"] = Item.objects.filter(item_code__iexact=text(v.get("item_code")), is_active=True).first()
        if c["item"] is None:
            errors.append("Unknown or inactive item code")
        c["status"] = STATUS_WORDS.get(text(v.get("status")).lower())
        if c["status"] is None:
            errors.append("Status must be In Hand, Stock, Issue, Correspondent, Out Station, MNT, Missing or Damage")
        try:
            c["qty"] = as_int(v.get("qty"), minimum=1)
            if c["qty"] is None:
                errors.append("Qty is required")
        except ValueError as exc:
            errors.append(f"Qty: {exc}")
            c["qty"] = None
        c["serial"] = normalise_serial(text(v.get("serial")))
        if c["item"] is not None and c["item"].is_serial:
            if not c["serial"]:
                errors.append("This item is serialized: give the serial (one row per unit)")
            elif c["qty"] not in (None, 1):
                errors.append("A serialized unit row must have Qty 1")
            elif (c["item"].pk, c["serial"]) in seen:
                errors.append("Same serial appears earlier in this file")
            seen.add((c["item"].pk, c["serial"]))
        elif c["serial"]:
            errors.append("This item is counted by quantity; leave Serial empty")
        try:
            c["holder"] = find_person(v.get("holder"))
        except ValueError as exc:
            errors.append(f"Holder: {exc}")
            c["holder"] = None
        try:
            c["district"] = find_district(v.get("district"))
        except ValueError as exc:
            errors.append(f"District: {exc}")
            c["district"] = None
        if c["status"] in HELD and c.get("holder") is None and not any(e.startswith("Holder") for e in errors):
            errors.append("This status needs a holder")
        if c["status"] not in HELD and c.get("holder"):
            errors.append("Only Issue, Correspondent and Out Station rows have a holder; leave it empty")
        if c["status"] == Status.OUT_STATION and c.get("district") is None:
            errors.append("Out Station needs a district")
        try:
            c["unit_cost"] = as_money(v.get("unit_cost"))
        except ValueError as exc:
            errors.append(f"Unit cost: {exc}")
        c["label"], c["remarks"] = text(v.get("label")), text(v.get("remarks"))
        c["asset_tag"] = normalise_serial(text(v.get("asset_tag")))
        if len(c["label"]) > 30 or len(c["asset_tag"]) > 30:
            errors.append("Unit label and asset tag can be at most 30 characters")
        if len(c["serial"]) > 100:
            errors.append("Serial is longer than 100 characters")
        return c, errors


def group_key(c):
    """Opening balances: one draft per holder (and district for Out Station)."""
    holder = c["holder"] if c["status"] in HELD else None
    district = c["district"] if c["status"] == Status.OUT_STATION else None
    return (holder.pk if holder else None, district.pk if district else None)


def build_opening_drafts(cleaned_rows, user):
    """Create Opening balance drafts. Returns ({row_no: error}, [documents]). Call inside a transaction."""
    from apps.inventory import documents
    from apps.inventory.constants import DocType
    from apps.inventory.rules import RuleError

    groups = {}
    for row_no, c in cleaned_rows:
        groups.setdefault(group_key(c), []).append((row_no, c))
    errors, docs = {}, []
    for (_holder_id, _district_id), rows in groups.items():
        first = rows[0][1]
        header = {"purpose": "Opening balance imported from Excel"}
        if first["status"] in HELD:
            header["holder"] = first["holder"]
        if first["status"] == Status.OUT_STATION:
            header["destination"] = first["district"]
        doc = documents.create_draft(DocType.OPN, user, **header)
        docs.append(doc)
        for row_no, c in rows:
            try:
                with transaction.atomic():
                    documents.add_line(
                        doc,
                        user,
                        item=c["item"],
                        source="",
                        to_status=c["status"],
                        qty=c["qty"],
                        new_serial=c["serial"],
                        new_label=c["label"],
                        new_asset_tag=c["asset_tag"],
                        unit_cost=c["unit_cost"],
                        remarks=c["remarks"][:250],
                    )
            except RuleError as exc:
                errors[row_no] = str(exc)
    return errors, docs


SPECS = {s.kind: s for s in (ItemSpec(), PersonSpec(), VendorSpec(), UnitSpec(), OpeningSpec())}
