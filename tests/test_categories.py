"""Adding categories: Super Admin and Store Manager may add; only the Super Admin edits."""

import pytest
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.inventory.queries import daily_summary
from apps.masterdata.models import Category, Item, UnitOfMeasure

pytestmark = pytest.mark.django_db
CREATE = ("masterdata:create", ["categories"])
LIST = ("masterdata:list", ["categories"])


def url(name_args):
    return reverse(name_args[0], args=name_args[1])


@pytest.mark.parametrize("who", ["superadmin", "manager"])
def test_admin_and_store_manager_add_a_category(client_for, request, who):
    user = request.getfixturevalue(who)
    c = client_for(user)
    page = c.get(url(LIST)).content.decode()
    assert "+ New" in page
    assert "You are proposing" not in c.get(url(CREATE)).content.decode()
    r = c.post(url(CREATE), {"name": "  Satellite   Equipment ", "item_code_prefix": "sat"}, follow=True)
    assert "saved" in r.content.decode()
    cat = Category.objects.get(name="Satellite Equipment")
    assert (cat.code, cat.item_code_prefix, cat.is_active) == ("J", "SAT", True)
    assert Category.objects.last() == cat  # goes to the end of the Daily Summary
    log = AuditLog.objects.get(action="CATEGORY_CREATE")
    assert log.user == user and log.after["code"] == "J"


def test_management_cannot_add(client_for, auditor):
    c = client_for(auditor)
    assert "+ New" not in c.get(url(LIST)).content.decode()
    assert c.post(url(CREATE), {"name": "X", "item_code_prefix": "XX"}).status_code == 403
    assert Category.objects.count() == 9


def test_store_manager_cannot_edit_or_deactivate(client_for, manager):
    c = client_for(manager)
    cat = Category.objects.get(code="A")
    r = c.post(reverse("masterdata:edit", args=["categories", cat.pk]), {"name": "Z", "item_code_prefix": "ZZ"})
    assert r.status_code == 403
    assert c.post(reverse("masterdata:toggle", args=["categories", cat.pk])).status_code == 403
    page = c.get(url(LIST)).content.decode()
    assert "Deactivate" not in page and ">Edit<" not in page


@pytest.mark.parametrize("field", ["name", "code", "item_code_prefix"])
def test_duplicates_are_refused(client_for, manager, field):
    existing = Category.objects.get(code="A")
    data = {"name": "New one", "code": "K", "item_code_prefix": "NEW"}
    data[field] = getattr(existing, field).lower()
    r = client_for(manager).post(url(CREATE), data)
    assert r.status_code == 200 and field in r.context["form"].errors
    assert Category.objects.count() == 9


@pytest.mark.parametrize("bad", [{"code": "1"}, {"item_code_prefix": "S-T"}, {"item_code_prefix": ""}, {"name": ""}])
def test_bad_values_are_refused(client_for, manager, bad):
    r = client_for(manager).post(url(CREATE), {"name": "New one", "item_code_prefix": "NEW", **bad})
    assert r.status_code == 200 and next(iter(bad)) in r.context["form"].errors


def test_letter_is_fixed_when_editing(client_for, superadmin):
    cat = Category.objects.get(code="A")
    order = cat.sort_order
    client_for(superadmin).post(
        reverse("masterdata:edit", args=["categories", cat.pk]),
        {"name": "Cameras", "code": "Q", "item_code_prefix": cat.item_code_prefix, "sort_order": ""},
    )
    cat.refresh_from_db()
    assert (cat.code, cat.name, cat.sort_order) == ("A", "Cameras", order)


def test_new_category_is_used_by_items_and_daily_summary(client_for, superadmin):
    c = client_for(superadmin)
    c.post(url(CREATE), {"name": "Satellite Equipment", "item_code_prefix": "SAT"})
    cat = Category.objects.get(code="J")
    r = c.post(
        reverse("masterdata:create", args=["items"]),
        {
            "name": "Satellite phone",
            "category": cat.pk,
            "uom": UnitOfMeasure.objects.first().pk,
            "tracking": "SERIAL",
            "min_stock": 0,
            "summary_row_order": 0,
        },
    )
    assert r.status_code == 302, r.context["form"].errors
    assert Item.objects.get(name="Satellite phone").item_code == "SAT-0001"
    assert daily_summary()[-1]["category"] == cat
    assert "J. Satellite Equipment" in c.get(reverse("inventory:summary")).content.decode()
