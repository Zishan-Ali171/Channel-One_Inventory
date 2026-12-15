from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.permissions import has_cap
from apps.core.exports import XLSX

from . import services
from .models import ImportBatch
from .specs import SPECS


def _require_kind(request, kind):
    if not request.user.is_authenticated:
        from django.contrib.auth.views import redirect_to_login

        return redirect_to_login(request.get_full_path())
    if kind not in SPECS:
        raise Http404
    if not services.can_import(request.user, kind):
        raise PermissionDenied("import")
    return None


def _any_import(request):
    if not request.user.is_authenticated:
        from django.contrib.auth.views import redirect_to_login

        return redirect_to_login(request.get_full_path())
    if not any(services.can_import(request.user, k) for k in SPECS):
        raise PermissionDenied("import")
    return None


def index(request):
    if (resp := _any_import(request)) is not None:
        return resp
    kinds = [(k, ImportBatch.Kind(k).label, SPECS[k]) for k in SPECS if services.can_import(request.user, k)]
    batches = ImportBatch.objects.select_related("created_by")
    if not has_cap(request.user, "manage_masterdata"):
        batches = batches.filter(created_by=request.user)
    return render(request, "imports/index.html", {"kinds": kinds, "batches": batches[:30]})


def template(request, kind):
    if (resp := _require_kind(request, kind)) is not None:
        return resp
    response = HttpResponse(services.template_workbook(kind), content_type=XLSX)
    response["Content-Disposition"] = f'attachment; filename="import-template-{kind.lower()}.xlsx"'
    return response


@require_POST
def upload(request, kind):
    if (resp := _require_kind(request, kind)) is not None:
        return resp
    f = request.FILES.get("file")
    if not f:
        messages.error(request, "Choose an Excel file first.")
        return redirect("imports:index")
    try:
        batch = services.create_batch(kind, f, request.user)
    except services.ImportProblem as exc:
        messages.error(request, str(exc))
        return redirect("imports:index")
    return redirect("imports:batch", pk=batch.pk)


def _batch(request, pk):
    batch = get_object_or_404(ImportBatch, pk=pk)
    if (resp := _require_kind(request, batch.kind)) is not None:
        return None, resp
    if batch.created_by_id != request.user.pk and not has_cap(request.user, "manage_masterdata"):
        raise PermissionDenied("import")
    return batch, None


def batch_detail(request, pk):
    batch, resp = _batch(request, pk)
    if resp is not None:
        return resp
    spec = SPECS[batch.kind]
    return render(request, "imports/batch.html", {"b": batch, "cols": spec.columns})


@require_POST
def batch_confirm(request, pk):
    batch, resp = _batch(request, pk)
    if resp is not None:
        return resp
    try:
        result = services.confirm(batch, request.user, valid_only=request.POST.get("mode") == "valid")
    except services.ImportProblem as exc:
        messages.error(request, str(exc))
        return redirect("imports:batch", pk=pk)
    if not result["ok"]:
        messages.error(request, result["message"])
    else:
        msg = f"{result['imported']} row(s) imported"
        if result["skipped"]:
            msg += f", {result['skipped']} skipped"
        if result.get("proposed"):
            msg += ". They are saved as proposals for the Super Administrator to activate"
        if batch.kind == "OPENING":
            msg += ". Opening balance draft(s) created: review and post them under Documents"
        messages.success(request, msg + ".")
    return redirect("imports:batch", pk=pk)


@require_POST
def batch_discard(request, pk):
    batch, resp = _batch(request, pk)
    if resp is not None:
        return resp
    try:
        services.discard(batch, request.user)
    except services.ImportProblem as exc:
        messages.error(request, str(exc))
    return redirect("imports:index")
