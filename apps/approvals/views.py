"""Approval switches (BR-13, FR-SYS-01): which document types need AGM approval.

Only the Super Admin can change them; every change needs a reason and is audited.
Turning a switch off does not post anything already waiting: those documents stay
in the Approvals inbox until an approver decides.
"""

from django.contrib import messages
from django.db import transaction
from django.db.models import Count
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.permissions import require_cap
from apps.audit.services import record
from apps.inventory.constants import DocStatus, DocType
from apps.inventory.models import StockDocument

from .models import ApprovalSwitch


@require_cap("manage_settings")
def switches(request):
    current = {s.doc_type: s for s in ApprovalSwitch.objects.select_related("updated_by")}
    waiting = dict(
        StockDocument.objects.filter(status=DocStatus.SUBMITTED)
        .order_by()
        .values_list("doc_type")
        .annotate(n=Count("id"))
    )
    rows = []
    for code, label in DocType.choices:
        switch = current.get(code)
        rows.append(
            {
                "code": code,
                "label": label,
                "switch": switch,
                "on": bool(switch and switch.requires_approval),
                "waiting": waiting.get(code, 0),
            }
        )
    return render(request, "approvals/switches.html", {"rows": rows})


@require_cap("manage_settings")
@require_POST
def switch_set(request):
    code = request.POST.get("doc_type", "")
    turn_on = request.POST.get("requires_approval") == "1"
    reason = request.POST.get("reason", "").strip()
    if code not in DocType.values:
        messages.error(request, "Unknown document type.")
        return redirect("approvals:switches")
    if not reason:
        messages.error(request, "Give a reason for changing an approval rule.")
        return redirect("approvals:switches")
    with transaction.atomic():
        switch, _ = ApprovalSwitch.objects.select_for_update().get_or_create(doc_type=code)
        before = switch.requires_approval
        if before == turn_on:
            messages.info(request, "Nothing changed.")
            return redirect("approvals:switches")
        switch.requires_approval = turn_on
        switch.updated_by = request.user
        switch.save()
        record(
            action="APPROVAL_SWITCH",
            module="approvals",
            user=request.user,
            object_type="approval_switch",
            object_id=code,
            object_repr=DocType(code).label,
            before={"requires_approval": before},
            after={"requires_approval": turn_on},
            reason=reason,
        )
    messages.success(
        request,
        f"{DocType(code).label}: "
        + ("now needs AGM approval before posting." if turn_on else "can now be posted directly."),
    )
    return redirect("approvals:switches")
