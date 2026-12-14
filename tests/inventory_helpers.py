"""Shared helpers for inventory tests."""

import itertools
from datetime import timedelta

from django.utils import timezone

from apps.inventory import documents, posting
from apps.inventory.constants import DocType, Status
from apps.inventory.models import StockPosition
from apps.masterdata.models import Category, Item, Location, Person, UnitOfMeasure
from apps.masterdata.services import generate_item_code

_n = itertools.count(1)


def make_item(serial=False, category="A", **kw):
    cat = Category.objects.get(code=category)
    return Item.objects.create(
        item_code=generate_item_code(cat),
        name=kw.pop("name", f"Test item {next(_n)}"),
        category=cat,
        uom=UnitOfMeasure.objects.get(code="PCS"),
        tracking="SERIAL" if serial else "QTY",
        **kw,
    )


def make_person(kind="STAFF", **kw):
    district = Location.objects.get(name="Rajshahi") if kind == "CORRESPONDENT" else None
    return Person.objects.create(name=kw.pop("name", f"Person {next(_n)}"), type=kind, district=district, **kw)


def qty(item, status, holder=None, location=None):
    p = StockPosition.objects.filter(item=item, status=status, holder=holder, location=location).first()
    return p.qty if p else 0


def receive(user, item, n=1, to=Status.IN_HAND, serials=None):
    doc = documents.create_draft(DocType.GRN, user)
    if item.is_serial:
        for s in serials or [f"SN{next(_n)}" for _ in range(n)]:
            documents.add_line(doc, user, item=item, source="", to_status=to, qty=1, new_serial=s)
    else:
        documents.add_line(doc, user, item=item, source="", to_status=to, qty=n)
    return posting.post(doc.pk, user)


def issue(user, item, holder, n=1, kind="PERMANENT", unit=None, source=f"{Status.IN_HAND}||", **header):
    if kind in ("TEMPORARY", "OUT_STATION"):
        header.setdefault("expected_return_at", timezone.now() + timedelta(days=1))
    if kind == "OUT_STATION":
        header.setdefault("destination", Location.objects.get(name="Bogura"))
    doc = documents.create_draft(DocType.ISS, user, issue_kind=kind, holder=holder, **header)
    documents.add_line(
        doc,
        user,
        item=item,
        unit=unit,
        source="" if unit else source,
        qty=n,
        to_status=documents.target_choices(doc)[0],
    )
    return doc
