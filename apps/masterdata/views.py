"""Master data screens (FR-MD-01 … 07).

Super Admin creates and edits. Store Managers may *propose* items, people and
vendors: their records are saved inactive until a Super Admin activates them.
Store Managers may also add categories, which are usable at once (owner's decision,
Dec 2026); editing and deactivating them stays with the Super Admin.
Nothing is ever deleted; every change is audited with before/after values.
"""

from dataclasses import dataclass

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.accounts.permissions import has_cap, require_cap
from apps.audit.services import model_diff, record
from apps.inventory.documents import holder_holdings

from . import forms
from .models import AssetUnit, Category, Department, Item, Location, Person, Vendor
from .services import generate_item_code


@dataclass
class Kind:
    key: str
    model: type
    form: type
    title: str
    columns: tuple  # (header, attribute)
    search: tuple
    proposable: bool = False
    audit_fields: tuple = ()
    staff_can_add: bool = False  # Store Managers create it active, without a proposal

    def snapshot(self, obj):
        fields = self.audit_fields or (*self.form._meta.fields, "is_active")
        return {f: getattr(obj, f) for f in fields if hasattr(obj, f)}


KINDS = {
    "items": Kind(
        "items",
        Item,
        forms.ItemForm,
        "Items",
        (
            ("Code", "item_code"),
            ("Name", "name"),
            ("Category", "category"),
            ("Tracking", "get_tracking_display"),
            ("Min", "min_stock"),
        ),
        ("item_code", "name", "brand", "model"),
        True,
        Item.AUDIT_FIELDS,
    ),
    "people": Kind(
        "people",
        Person,
        forms.PersonForm,
        "People (holders)",
        (
            ("Name", "name"),
            ("Type", "get_type_display"),
            ("Designation", "designation"),
            ("Department", "department"),
            ("District", "district"),
            ("Status", "get_employment_status_display"),
        ),
        ("name", "employee_id", "designation", "phone"),
        True,
        Person.AUDIT_FIELDS,
    ),
    "vendors": Kind(
        "vendors", Vendor, forms.VendorForm, "Vendors", (("Name", "name"), ("Phone", "phone")), ("name",), True
    ),
    "departments": Kind("departments", Department, forms.DepartmentForm, "Departments", (("Name", "name"),), ("name",)),
    "locations": Kind(
        "locations",
        Location,
        forms.LocationForm,
        "Districts & locations",
        (("Name", "name"), ("Type", "get_type_display"), ("Inside", "parent")),
        ("name",),
    ),
    "categories": Kind(
        "categories",
        Category,
        forms.CategoryForm,
        "Categories",
        (("Code", "code"), ("Name", "name"), ("Code prefix", "item_code_prefix"), ("Order", "sort_order")),
        ("name",),
        staff_can_add=True,
    ),
}


def _kind(key):
    if key not in KINDS:
        from django.http import Http404

        raise Http404
    return KINDS[key]


def _can_edit(user, kind):
    return has_cap(user, "manage_masterdata")


def _can_add_active(user, kind):
    return _can_edit(user, kind) or (kind.staff_can_add and has_cap(user, "operate_inventory"))


def _can_propose(user, kind):
    return kind.proposable and has_cap(user, "operate_inventory")


@require_cap("view_inventory")
def md_list(request, kind):
    k = _kind(kind)
    qs = k.model.objects.all()
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "active")
    if q:
        cond = Q()
        for f in k.search:
            cond |= Q(**{f"{f}__icontains": q})
        qs = qs.filter(cond)
    if hasattr(k.model, "is_active"):
        if status == "active":
            qs = qs.filter(is_active=True)
        elif status == "inactive":
            qs = qs.filter(is_active=False)
    page = Paginator(qs, 100).get_page(request.GET.get("page"))
    rows = []
    for obj in page:
        cells = []
        for _h, attr in k.columns:
            v = getattr(obj, attr)
            cells.append(v() if callable(v) else v)
        rows.append((obj, cells))
    return render(
        request,
        "masterdata/list.html",
        {
            "k": k,
            "page": page,
            "rows": rows,
            "q": q,
            "status": status,
            "can_add_active": _can_add_active(request.user, k),
            "can_propose": _can_propose(request.user, k),
            "can_edit": _can_edit(request.user, k),
            "has_active": hasattr(k.model, "is_active"),
        },
    )


@require_cap("view_inventory")
def md_form(request, kind, pk=None):
    k = _kind(kind)
    obj = get_object_or_404(k.model, pk=pk) if pk else None
    editing = obj is not None
    if editing and not _can_edit(request.user, k):
        raise PermissionDenied
    if not editing and not (_can_add_active(request.user, k) or _can_propose(request.user, k)):
        raise PermissionDenied
    proposing = not editing and not _can_add_active(request.user, k)
    # Snapshot BEFORE binding: validating a ModelForm writes the new values onto the instance.
    before = k.snapshot(obj) if editing else None
    form = k.form(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            new = form.save(commit=False)
            if proposing:
                new.is_active = False
                new.proposed_by = request.user
            if kind == "items" and not new.item_code:
                new.item_code = generate_item_code(new.category)
            new.save()
            after = k.snapshot(new)
            if editing:
                b, a = model_diff(before, after)
                if a:
                    record(
                        action=f"{k.model.__name__.upper()}_UPDATE",
                        module="masterdata",
                        user=request.user,
                        object_type=k.model.__name__.lower(),
                        object_id=new.pk,
                        object_repr=str(new)[:200],
                        before=b,
                        after=a,
                    )
            else:
                record(
                    action=f"{k.model.__name__.upper()}_{'PROPOSE' if proposing else 'CREATE'}",
                    module="masterdata",
                    user=request.user,
                    object_type=k.model.__name__.lower(),
                    object_id=new.pk,
                    object_repr=str(new)[:200],
                    after=after,
                )
        if proposing:
            messages.success(request, f"“{new}” proposed. A Super Administrator must activate it before use.")
        else:
            messages.success(request, f"“{new}” saved.")
        return redirect("masterdata:list", kind=kind)
    return render(request, "masterdata/form.html", {"k": k, "form": form, "obj": obj, "proposing": proposing})


@require_POST
@require_cap("manage_masterdata")
def md_toggle(request, kind, pk):
    k = _kind(kind)
    if not hasattr(k.model, "is_active"):
        raise PermissionDenied
    obj = get_object_or_404(k.model, pk=pk)
    if kind == "people" and obj.is_active and holder_holdings(obj):
        messages.error(request, f"{obj.name} still holds items. Clear them first (Exit Clearance).")
        return redirect("masterdata:list", kind=kind)
    obj.is_active = not obj.is_active
    obj.save(update_fields=["is_active"])
    record(
        action=f"{k.model.__name__.upper()}_{'ACTIVATE' if obj.is_active else 'DEACTIVATE'}",
        module="masterdata",
        user=request.user,
        object_type=k.model.__name__.lower(),
        object_id=obj.pk,
        object_repr=str(obj)[:200],
        before={"is_active": not obj.is_active},
        after={"is_active": obj.is_active},
    )
    messages.success(request, f"“{obj}” {'activated' if obj.is_active else 'deactivated'}.")
    nxt = request.POST.get("next", "")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        return redirect(nxt)
    return redirect("masterdata:list", kind=kind)


@require_POST
@require_cap("manage_masterdata")
def person_mark_left(request, pk):
    """BR-17: cannot mark someone Left while they hold items, unless overridden with a reason."""
    person = get_object_or_404(Person, pk=pk)
    reason = request.POST.get("reason", "").strip()
    holdings = holder_holdings(person)
    if holdings and not (request.POST.get("override") and reason):
        messages.error(
            request,
            f"{person.name} still holds {len(holdings)} item line(s). Clear them first, or "
            "tick override and give a reason.",
        )
        return redirect("inventory:person", pk=pk)
    before = {"employment_status": person.employment_status, "left_on": person.left_on}
    person.employment_status = Person.Employment.LEFT
    person.left_on = timezone.localdate()
    person.save(update_fields=["employment_status", "left_on"])
    record(
        action="PERSON_LEFT",
        module="masterdata",
        user=request.user,
        object_type="person",
        object_id=person.pk,
        object_repr=person.name,
        before=before,
        after={"employment_status": "LEFT", "left_on": person.left_on, "override": bool(holdings)},
        reason=reason,
    )
    messages.success(request, f"{person.name} marked as left.")
    return redirect("inventory:person", pk=pk)


@require_cap("manage_masterdata")
def unit_edit(request, pk):
    unit = get_object_or_404(AssetUnit.objects.select_related("item"), pk=pk)
    before = {f: getattr(unit, f) for f in AssetUnit.AUDIT_FIELDS}
    form = forms.UnitForm(request.POST or None, instance=unit)
    if request.method == "POST" and form.is_valid():
        unit = form.save()
        b, a = model_diff(before, {f: getattr(unit, f) for f in AssetUnit.AUDIT_FIELDS})
        if a:
            record(
                action="UNIT_UPDATE",
                module="masterdata",
                user=request.user,
                object_type="asset_unit",
                object_id=unit.pk,
                object_repr=str(unit)[:200],
                before=b,
                after=a,
            )
        messages.success(request, "Unit details saved.")
        return redirect("inventory:unit", pk=unit.pk)
    return render(
        request, "masterdata/form.html", {"k": None, "form": form, "obj": unit, "title": f"Edit unit · {unit}"}
    )
