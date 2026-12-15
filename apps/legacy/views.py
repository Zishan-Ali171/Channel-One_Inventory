from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from apps.accounts.permissions import has_cap, require_cap
from apps.audit.services import record
from apps.core.exports import xlsx_response

from .models import LegacyRecord, LegacySnapshot

COLUMNS = [
    ("Date", "record_date"),
    ("Kind", "get_kind_display"),
    ("Item", "item_text"),
    ("Model", "model_text"),
    ("Serial", "serial_text"),
    ("Qty", "qty"),
    ("Person", "person_text"),
    ("Designation", "designation_text"),
    ("Department", "department_text"),
    ("Location", "location_text"),
    ("Vendor", "vendor_text"),
    ("Invoice / challan", "reference_text"),
    ("Returned by", "returned_by_text"),
    ("Returned date", "returned_date"),
    ("Remarks", "remarks"),
    ("Source", "source_ref"),
]


def _value(obj, attr):
    v = getattr(obj, attr)
    return v() if callable(v) else v


def _search(params):
    qs = LegacyRecord.objects.all()
    if q := params.get("q", "").strip():
        qs = qs.filter(
            Q(item_text__icontains=q)
            | Q(model_text__icontains=q)
            | Q(serial_text__icontains=q)
            | Q(person_text__icontains=q)
            | Q(remarks__icontains=q)
            | Q(reference_text__icontains=q)
            | Q(location_text__icontains=q)
        )
    if (kind := params.get("kind")) in LegacyRecord.Kind.values:
        qs = qs.filter(kind=kind)
    if d := params.get("date_from"):
        qs = qs.filter(record_date__gte=d)
    if d := params.get("date_to"):
        qs = qs.filter(record_date__lte=d)
    if params.get("problems"):
        qs = qs.exclude(issues=[])
    return qs


@require_cap("view_inventory")
def history(request):
    qs = _search(request.GET)
    if request.GET.get("format") == "xlsx":
        if not has_cap(request.user, "export"):
            raise PermissionDenied("export")
        rows = [[_value(r, a) for _h, a in COLUMNS] for r in qs.iterator()]
        resp = xlsx_response(
            f"old-excel-history-{timezone.localtime():%Y%m%d-%H%M}.xlsx",
            "Old Excel history",
            [h for h, _a in COLUMNS],
            rows,
            meta=["Old Excel history (read-only copy)", "Search: " + (request.GET.urlencode() or "none")],
        )
        record(
            action="EXPORT",
            module="legacy",
            user=request.user,
            object_type="legacy_record",
            object_repr="Old Excel history",
            after={"rows": resp.row_count, "filters": dict(request.GET.items())},
        )
        return resp
    page = Paginator(qs, 100).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return render(
        request,
        "legacy/history.html",
        {
            "page": page,
            "kinds": LegacyRecord.Kind.choices,
            "f": request.GET,
            "qs": params.urlencode(),
            "total": LegacyRecord.objects.count(),
            "snapshots": LegacySnapshot.objects.count(),
        },
    )


@require_cap("view_inventory")
def history_record(request, pk):
    rec = get_object_or_404(LegacyRecord, pk=pk)
    return render(request, "legacy/record.html", {"r": rec, "fields": [(h, _value(rec, a)) for h, a in COLUMNS]})


@require_cap("view_inventory")
def snapshot(request, pk):
    snap = get_object_or_404(LegacySnapshot, pk=pk)
    return render(request, "legacy/snapshot.html", {"s": snap})


@require_cap("view_inventory")
def snapshots(request):
    qs = LegacySnapshot.objects.all()
    if (kind := request.GET.get("kind")) in LegacySnapshot.Kind.values:
        qs = qs.filter(kind=kind)
    if d := request.GET.get("date"):
        qs = qs.filter(snapshot_date=d)
    page = Paginator(qs, 60).get_page(request.GET.get("page"))
    return render(
        request, "legacy/snapshots.html", {"page": page, "f": request.GET, "kinds": LegacySnapshot.Kind.choices}
    )
