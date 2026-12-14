"""Inventory screens. Views never change stock themselves: they call the
document, posting, approval and count services, which enforce every rule."""

import uuid
from datetime import datetime

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.permissions import has_cap, require_cap
from apps.approvals import services as approvals
from apps.audit.services import record
from apps.masterdata.models import AssetUnit, Category, Item, Person

from . import attachments, counts, documents, posting, queries, quick
from .constants import HELD, STATUS_PILL, DocStatus, DocType, Status, status_label
from .forms import AttachmentForm, HeaderForm, LineForm, PasteForm, ReasonForm
from .models import Attachment, StockCount, StockDocument
from .rules import RuleError

CREATABLE = [
    DocType.GRN,
    DocType.ISS,
    DocType.RET,
    DocType.MOV,
    DocType.MNO,
    DocType.MNI,
    DocType.INC,
    DocType.RCV,
    DocType.WOF,
    DocType.ADJ,
    DocType.OPN,
]


def _can_create(user, doc_type):
    return has_cap(user, posting.capability_for(doc_type))


def _fail(request, exc):
    messages.error(request, str(exc))


# --- Daily Summary / stock grid ------------------------------------------------


@require_cap("view_inventory")
def daily_summary(request):
    at = None
    at_text = request.GET.get("at", "").strip()
    if at_text:
        try:
            at = timezone.make_aware(datetime.strptime(at_text, "%Y-%m-%dT%H:%M"))
        except ValueError:
            messages.error(request, "Use a valid date and time.")
    category = None
    if request.GET.get("category"):
        category = Category.objects.filter(code=request.GET["category"]).first()
    groups = queries.daily_summary(at=at, category=category)
    return render(
        request,
        "inventory/daily_summary.html",
        {
            "groups": groups,
            "at": at,
            "at_text": at_text,
            "categories": Category.objects.all(),
            "category": category,
            "columns": [status_label(s) for s in queries.SUMMARY_COLUMNS],
            "now": timezone.localtime(),
        },
    )


# --- documents ----------------------------------------------------------------


@require_cap("view_inventory")
def document_list(request):
    qs = StockDocument.objects.select_related("holder", "created_by").exclude(is_legacy=True)
    t, st, q = request.GET.get("type", ""), request.GET.get("status", ""), request.GET.get("q", "").strip()
    if t:
        qs = qs.filter(doc_type=t)
    if st:
        qs = qs.filter(status=st)
    if q:
        qs = qs.filter(
            Q(doc_no__icontains=q)
            | Q(holder__name__icontains=q)
            | Q(purpose__icontains=q)
            | Q(reference_no__icontains=q)
        )
    page = Paginator(qs.order_by("-id"), 50).get_page(request.GET.get("page"))
    return render(
        request,
        "inventory/document_list.html",
        {
            "page": page,
            "types": DocType.choices,
            "statuses": DocStatus.choices,
            "f": {"type": t, "status": st, "q": q},
            "creatable": [(d, DocType(d).label) for d in CREATABLE if _can_create(request.user, d)],
        },
    )


@require_cap("view_inventory")
def document_create(request, doc_type):
    if doc_type not in CREATABLE:
        raise Http404
    if not _can_create(request.user, doc_type):
        raise PermissionDenied
    can_costs = has_cap(request.user, "view_costs")
    form = HeaderForm(doc_type, request.POST or None, can_view_costs=can_costs)
    if request.method == "GET":
        form.initial.setdefault("doc_date", timezone.localdate())
        form.initial.update({k: v for k, v in request.GET.items() if k in form.fields})
    key = request.POST.get("idempotency_key") or str(uuid.uuid4())
    if request.method == "POST" and form.is_valid():
        try:
            doc = documents.create_draft(doc_type, request.user, idempotency_key=uuid.UUID(key), **form.header_values())
        except (RuleError, ValueError) as exc:
            _fail(request, exc)
        else:
            return redirect("inventory:document", pk=doc.pk)
    return render(
        request, "inventory/document_create.html", {"form": form, "doc_type": DocType(doc_type), "idempotency_key": key}
    )


def _doc_context(request, doc):
    user = request.user
    editable = (
        doc.is_editable
        and _can_create(user, doc.doc_type)
        and (doc.created_by_id == user.pk or has_cap(user, "manage_masterdata"))
    )
    ctx = {
        "doc": doc,
        "editable": editable,
        "lines": doc.lines.select_related(
            "item", "unit", "from_holder", "to_holder", "from_location", "to_location"
        ).order_by("line_no"),
        "attachments": doc.attachments.all(),
        "show_costs": has_cap(user, "view_costs"),
        "next_step": documents.next_step(doc) if doc.is_editable else None,
        "pill": STATUS_PILL,
        "decisions": doc.decisions.select_related("decided_by"),
        "can_decide": doc.status == DocStatus.SUBMITTED and has_cap(user, "approve") and doc.created_by_id != user.pk,
        "can_reverse": (
            doc.status == DocStatus.POSTED
            and doc.doc_type != DocType.REV
            and has_cap(user, "request_reversal")
            and not StockDocument.objects.filter(reverses=doc).exclude(status=DocStatus.CANCELLED).exists()
        ),
        "reversal": StockDocument.objects.filter(reverses=doc).exclude(status=DocStatus.CANCELLED).first(),
        "can_attach": doc.status != DocStatus.CANCELLED and has_cap(user, "operate_inventory"),
        "attach_form": AttachmentForm(),
        "reason_form": ReasonForm(),
    }
    if editable:
        ctx["header_form"] = HeaderForm(
            doc.doc_type,
            initial={f: getattr(doc, f) for f in HeaderForm(doc.doc_type, can_view_costs=ctx["show_costs"]).fields},
            can_view_costs=ctx["show_costs"],
        )
        ctx["line_form"] = LineForm()
        ctx["paste_form"] = PasteForm()
        ctx["targets"] = [(s, status_label(s) if s else "Remove from the books") for s in documents.target_choices(doc)]
        if doc.doc_type == DocType.RET and doc.holder_id:
            ctx["holdings"] = [r for r in documents.holder_holdings(doc.holder) if r["status"] in HELD]
            ctx["return_targets"] = [(s, status_label(s)) for s in documents.RULES[DocType.RET][1]]
    return ctx


@require_cap("view_inventory")
def document_detail(request, pk):
    doc = get_object_or_404(
        StockDocument.objects.select_related(
            "holder", "vendor", "destination", "department", "created_by", "posted_by", "reverses"
        ),
        pk=pk,
    )
    return render(request, "inventory/document_detail.html", _doc_context(request, doc))


def _editable_doc(request, pk):
    doc = get_object_or_404(StockDocument, pk=pk)
    if not _can_create(request.user, doc.doc_type):
        raise PermissionDenied
    if doc.created_by_id != request.user.pk and not has_cap(request.user, "manage_masterdata"):
        raise PermissionDenied
    return doc


@require_POST
@require_cap("view_inventory")
def document_header(request, pk):
    doc = _editable_doc(request, pk)
    form = HeaderForm(doc.doc_type, request.POST, can_view_costs=has_cap(request.user, "view_costs"))
    if form.is_valid():
        try:
            documents.update_header(doc, request.user, **form.header_values())
            messages.success(request, "Header saved.")
        except RuleError as exc:
            _fail(request, exc)
    else:
        messages.error(
            request,
            "Please correct the header: "
            + "; ".join(f"{form.fields[f].label or f}: {' '.join(e)}" for f, e in form.errors.items()),
        )
    return redirect("inventory:document", pk=pk)


def _resolve_line_ref(ref):
    kind, _, raw = (ref or "").partition(":")
    if not raw.isdigit():
        return None, None
    if kind == "unit":
        unit = AssetUnit.objects.select_related("item", "holder", "location").filter(pk=int(raw)).first()
        return (unit.item, unit) if unit else (None, None)
    if kind == "item":
        return Item.objects.filter(pk=int(raw)).first(), None
    return None, None


@require_POST
@require_cap("view_inventory")
def line_add(request, pk):
    doc = _editable_doc(request, pk)
    form = LineForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Choose an item and a valid quantity.")
        return redirect("inventory:document", pk=pk)
    item, unit = _resolve_line_ref(form.cleaned_data["ref"])
    if item is None:
        messages.error(request, "Item not found.")
        return redirect("inventory:document", pk=pk)
    data = form.cleaned_data
    try:
        documents.add_line(
            doc,
            request.user,
            item=item,
            unit=unit,
            source=data["source"],
            to_status=data["to_status"],
            qty=data["qty"],
            new_serial=data["new_serial"],
            new_label=data["new_label"],
            new_asset_tag=data["new_asset_tag"],
            unit_cost=data["unit_cost"] if has_cap(request.user, "view_costs") else None,
            remarks=data["remarks"],
        )
    except RuleError as exc:
        _fail(request, exc)
    return redirect(reverse("inventory:document", args=[pk]) + "#lines")


@require_POST
@require_cap("view_inventory")
def line_paste(request, pk):
    doc = _editable_doc(request, pk)
    form = PasteForm(request.POST)
    if form.is_valid():
        added, errors = documents.add_pasted(doc, request.user, form.cleaned_data["rows"])
        if added:
            messages.success(request, f"{added} line(s) added.")
        for e in errors[:20]:
            messages.error(request, e)
    return redirect(reverse("inventory:document", args=[pk]) + "#lines")


@require_POST
@require_cap("view_inventory")
def line_returns(request, pk):
    doc = _editable_doc(request, pk)
    picks = []
    for value in request.POST.getlist("pick"):
        kind, _, raw = value.partition(":")
        if kind not in ("unit", "pos") or not raw.isdigit():
            continue
        try:
            q = int(request.POST.get(f"qty_{value}", "1") or 1)
        except ValueError:
            q = 0
        picks.append((kind, int(raw), q, request.POST.get(f"to_{value}") or Status.IN_HAND))
    if not picks:
        messages.error(request, "Tick at least one item that came back.")
    else:
        try:
            n = documents.add_returns(doc, request.user, picks)
            messages.success(request, f"{n} line(s) added.")
        except (RuleError, ValueError) as exc:
            _fail(request, exc)
    return redirect(reverse("inventory:document", args=[pk]) + "#lines")


@require_POST
@require_cap("view_inventory")
def line_remove(request, pk, line_id):
    doc = _editable_doc(request, pk)
    try:
        documents.remove_line(doc, request.user, line_id)
    except RuleError as exc:
        _fail(request, exc)
    return redirect(reverse("inventory:document", args=[pk]) + "#lines")


@require_cap("view_inventory")
def document_review(request, pk):
    doc = _editable_doc(request, pk)
    problem = None
    try:
        documents.precheck(doc, request.user)
    except RuleError as exc:
        problem = str(exc)
    ctx = _doc_context(request, doc)
    ctx["problem"] = problem
    return render(request, "inventory/document_review.html", ctx)


@require_POST
@require_cap("view_inventory")
def document_post(request, pk):
    doc = _editable_doc(request, pk)
    try:
        doc = posting.post(doc.pk, request.user)
        messages.success(request, f"Posted as {doc.doc_no}.")
    except posting.AlreadyPosted as exc:
        messages.info(request, str(exc))  # double click / refresh: harmless
    except RuleError as exc:
        record(
            action="DOC_POST",
            module="inventory",
            user=request.user,
            object_type="stock_document",
            object_id=doc.pk,
            object_repr=str(doc),
            reason=str(exc),
            success=False,
        )
        _fail(request, exc)
        return redirect("inventory:review", pk=pk)
    return redirect("inventory:document", pk=pk)


@require_POST
@require_cap("view_inventory")
def document_submit(request, pk):
    doc = _editable_doc(request, pk)
    try:
        approvals.submit(doc, request.user)
        messages.success(request, "Sent for approval.")
    except RuleError as exc:
        _fail(request, exc)
        return redirect("inventory:review", pk=pk)
    return redirect("inventory:document", pk=pk)


@require_POST
@require_cap("view_inventory")
def document_cancel(request, pk):
    doc = _editable_doc(request, pk)
    try:
        documents.cancel_draft(doc, request.user, request.POST.get("reason", ""))
        messages.success(request, "Draft cancelled. It stays on record.")
    except RuleError as exc:
        _fail(request, exc)
    return redirect("inventory:document", pk=pk)


@require_POST
@require_cap("request_reversal")
def document_reverse(request, pk):
    doc = get_object_or_404(StockDocument, pk=pk)
    form = ReasonForm(request.POST)
    if not form.is_valid():
        messages.error(request, "A reason is required for a reversal.")
        return redirect("inventory:document", pk=pk)
    try:
        rev = documents.create_reversal(doc, request.user, form.cleaned_data["reason"])
    except RuleError as exc:
        _fail(request, exc)
        return redirect("inventory:document", pk=pk)
    messages.success(request, "Reversal created. Review it and post (or submit) to undo the original.")
    return redirect("inventory:document", pk=rev.pk)


@require_POST
@require_cap("approve")
def document_approve(request, pk):
    doc = get_object_or_404(StockDocument, pk=pk)
    try:
        doc = approvals.approve(doc, request.user, request.POST.get("comment", "").strip())
        messages.success(request, f"Approved and posted as {doc.doc_no}.")
    except RuleError as exc:
        _fail(request, exc)
    return redirect("inventory:document", pk=pk)


@require_POST
@require_cap("approve")
def document_reject(request, pk):
    doc = get_object_or_404(StockDocument, pk=pk)
    try:
        approvals.reject(doc, request.user, request.POST.get("comment", ""))
        messages.success(request, "Rejected.")
    except RuleError as exc:
        _fail(request, exc)
    return redirect("inventory:document", pk=pk)


@require_cap("view_inventory")
def document_print(request, pk):
    doc = get_object_or_404(
        StockDocument.objects.select_related(
            "holder", "vendor", "destination", "department", "created_by", "posted_by"
        ),
        pk=pk,
    )
    ctx = _doc_context(request, doc)
    ctx["printed_at"] = timezone.localtime()
    return render(request, "inventory/document_print.html", ctx)


@require_POST
@require_cap("operate_inventory")
def attachment_add(request, pk):
    doc = get_object_or_404(StockDocument, pk=pk)
    form = AttachmentForm(request.POST, request.FILES)
    if form.is_valid():
        try:
            attachments.save_upload(doc, form.cleaned_data["file"], request.user)
            messages.success(request, "File attached.")
        except attachments.AttachmentError as exc:
            _fail(request, exc)
    else:
        messages.error(request, "Choose a file to attach.")
    return redirect(reverse("inventory:document", args=[pk]) + "#attachments")


@require_cap("view_inventory")
def attachment_download(request, att_id):
    att = get_object_or_404(Attachment, pk=att_id)
    path = attachments.file_path(att)
    if not path.exists():
        raise Http404
    return FileResponse(path.open("rb"), as_attachment=True, filename=att.original_name, content_type=att.content_type)


# --- JSON for the line entry box -------------------------------------------------


@require_GET
@require_cap("view_inventory")
def api_search(request):
    q = request.GET.get("q", "").strip()
    results = []
    if len(q) >= 2:
        norm = q.upper()
        for u in (
            AssetUnit.objects.select_related("item", "holder")
            .filter(Q(serial_no__icontains=norm) | Q(asset_tag__icontains=norm) | Q(unit_label__icontains=q))
            .order_by("serial_no")[:10]
        ):
            results.append(
                {
                    "ref": f"unit:{u.pk}",
                    "label": f"{u.item.name} · {u.unit_label + ' · ' if u.unit_label else ''}S/N {u.serial_no}",
                    "hint": status_label(u.status) if u.status else "not on books",
                }
            )
        for it in Item.objects.filter(
            Q(item_code__icontains=q) | Q(name__icontains=q) | Q(brand__icontains=q) | Q(model__icontains=q),
            is_active=True,
        ).order_by("name")[:15]:
            results.append(
                {
                    "ref": f"item:{it.pk}",
                    "label": f"{it.item_code} · {it.name}",
                    "hint": "serialized" if it.is_serial else it.uom.code,
                }
            )
    return JsonResponse({"results": results})


@require_GET
@require_cap("view_inventory")
def api_options(request):
    doc = get_object_or_404(StockDocument, pk=request.GET.get("doc") or 0)
    item, unit = _resolve_line_ref(request.GET.get("ref"))
    if item is None:
        raise Http404
    return JsonResponse(documents.line_options(doc, item, unit))


# --- item / unit / holder pages ------------------------------------------------


@require_cap("view_inventory")
def item_detail(request, pk):
    item = get_object_or_404(Item.objects.select_related("category", "uom"), pk=pk)
    positions = item.positions.filter(qty__gt=0).select_related("holder", "location").order_by("status")
    return render(
        request,
        "inventory/item_detail.html",
        {
            "item": item,
            "positions": positions,
            "units": item.units.select_related("holder", "location"),
            "history": queries.item_history(item),
            "pill": STATUS_PILL,
        },
    )


@require_cap("view_inventory")
def unit_detail(request, pk):
    unit = get_object_or_404(AssetUnit.objects.select_related("item", "holder", "location"), pk=pk)
    return render(
        request,
        "inventory/unit_detail.html",
        {"unit": unit, "history": queries.unit_history(unit), "pill": STATUS_PILL},
    )


@require_cap("view_inventory")
def person_detail(request, pk):
    person = get_object_or_404(Person.objects.select_related("department", "district"), pk=pk)
    holdings = documents.holder_holdings(person)
    return render(
        request,
        "inventory/person_detail.html",
        {
            "person": person,
            "holdings": holdings,
            "history": queries.person_history(person),
            "pill": STATUS_PILL,
            "cleared": not holdings,
            "printed_at": timezone.localtime(),
        },
    )


@require_cap("view_inventory")
def overdue(request):
    return render(request, "inventory/overdue.html", {"rows": queries.overdue_issues()})


# --- memory card board -----------------------------------------------------------


@require_cap("view_inventory")
def card_board(request):
    cards = queries.memory_cards(settings.MEMORY_CARD_CATEGORY)
    default_return = timezone.localtime().replace(hour=23, minute=0, second=0, microsecond=0)
    return render(
        request,
        "inventory/card_board.html",
        {
            "cards": cards,
            "people": Person.objects.filter(is_active=True, employment_status="ACTIVE"),
            "default_return": default_return.strftime("%Y-%m-%dT%H:%M"),
            "pill": STATUS_PILL,
            "can_operate": has_cap(request.user, "operate_inventory"),
        },
    )


@require_POST
@require_cap("operate_inventory")
def card_issue(request, unit_id):
    unit = get_object_or_404(AssetUnit.objects.select_related("item"), pk=unit_id)
    person = Person.objects.filter(pk=request.POST.get("holder") or 0).first()
    try:
        ret = timezone.make_aware(datetime.strptime(request.POST.get("expected_return_at", ""), "%Y-%m-%dT%H:%M"))
    except ValueError:
        ret = None
    if person is None or ret is None:
        messages.error(request, "Choose who takes the card and when it comes back.")
        return redirect("inventory:cards")
    try:
        doc = quick.issue_unit(unit, person, request.user, ret, request.POST.get("purpose", ""))
        messages.success(request, f"{unit.unit_label or unit.serial_no} issued to {person.name} ({doc.doc_no}).")
    except RuleError as exc:
        _fail(request, exc)
    return redirect("inventory:cards")


@require_POST
@require_cap("operate_inventory")
def card_return(request, unit_id):
    unit = get_object_or_404(AssetUnit.objects.select_related("item", "holder"), pk=unit_id)
    to_status = request.POST.get("to_status") or Status.IN_HAND
    try:
        doc = quick.return_unit(unit, request.user, to_status)
        messages.success(request, f"{unit.unit_label or unit.serial_no} returned ({doc.doc_no}).")
    except RuleError as exc:
        _fail(request, exc)
    return redirect("inventory:cards")


# --- stock counts ------------------------------------------------------------------


@require_cap("view_inventory")
def count_list(request):
    return render(
        request,
        "inventory/count_list.html",
        {
            "counts": StockCount.objects.select_related("category", "created_by", "adjustment", "incident")[:100],
            "categories": Category.objects.filter(is_active=True),
            "can_operate": has_cap(request.user, "operate_inventory"),
        },
    )


@require_POST
@require_cap("operate_inventory")
def count_open(request):
    category = get_object_or_404(Category, pk=request.POST.get("category") or 0)
    count = counts.open_count(category, request.user)
    return redirect("inventory:count", pk=count.pk)


@require_cap("view_inventory")
def count_detail(request, pk):
    count = get_object_or_404(StockCount.objects.select_related("category"), pk=pk)
    lines = list(count.lines.select_related("item", "unit"))
    can_edit = count.state == StockCount.State.OPEN and has_cap(request.user, "operate_inventory")
    if request.method == "POST":
        if not can_edit:
            raise PermissionDenied
        for ln in lines:
            raw = request.POST.get(f"c_{ln.pk}", "").strip()
            if raw == "":
                continue
            try:
                value = int(raw)
            except ValueError:
                messages.error(request, f"{ln.item.name}: “{raw}” is not a whole number.")
                continue
            if value < 0 or (ln.unit_id and value not in (0, 1)):
                messages.error(request, f"{ln.item.name}: invalid count {value}.")
                continue
            ln.counted = value
            ln.save(update_fields=["counted"])
        if "close" in request.POST:
            try:
                count = counts.close_count(count, request.user)
                messages.success(request, "Count closed. Review and post the generated documents.")
            except RuleError as exc:
                _fail(request, exc)
        else:
            messages.success(request, "Counts saved.")
        return redirect("inventory:count", pk=pk)
    return render(
        request,
        "inventory/count_detail.html",
        {"count": count, "lines": lines, "can_edit": can_edit, "printed_at": timezone.localtime()},
    )


@require_cap("approve")
def approvals_inbox(request):
    docs = (
        StockDocument.objects.filter(status=DocStatus.SUBMITTED)
        .select_related("created_by", "holder")
        .order_by("submitted_at")
    )
    return render(request, "inventory/approvals.html", {"docs": docs})
