from django import forms
from django.utils import timezone

from apps.masterdata.models import Department, Location, Person, Vendor

from .constants import AdjustmentReason, DocType, IssueKind, Status

# Which header fields each document type shows, in order.
HEADER_FIELDS = {
    DocType.OPN: ("doc_date", "holder", "destination", "purpose", "remarks"),
    DocType.GRN: ("doc_date", "vendor", "reference_no", "amount", "purpose", "remarks"),
    DocType.ISS: (
        "doc_date",
        "issue_kind",
        "holder",
        "department",
        "destination",
        "expected_return_at",
        "purpose",
        "remarks",
    ),
    DocType.RET: ("doc_date", "holder", "remarks"),
    DocType.MOV: ("doc_date", "purpose", "remarks"),
    DocType.MNO: ("doc_date", "technician", "purpose", "remarks"),
    DocType.MNI: ("doc_date", "technician", "purpose", "amount", "remarks"),
    DocType.INC: (
        "doc_date",
        "incident_kind",
        "occurred_on",
        "incident_place",
        "department",
        "reporter_name",
        "videographer_name",
        "purpose",
        "remarks",
    ),
    DocType.RCV: ("doc_date", "purpose", "remarks"),
    DocType.WOF: ("doc_date", "reason_text", "remarks"),
    DocType.ADJ: ("doc_date", "reason_code", "reason_text", "remarks"),
    DocType.REV: ("doc_date", "reason_text", "remarks"),
}
COST_FIELDS = ("amount",)
LABELS = {
    DocType.MNO: {"purpose": "Problem"},
    DocType.MNI: {"purpose": "Outcome", "amount": "Repair cost"},
    DocType.INC: {"purpose": "What happened", "department": "Department"},
    DocType.ISS: {"holder": "Issued to"},
    DocType.RET: {"holder": "Returned by"},
    DocType.OPN: {"holder": "Holder (for items already issued)", "destination": "Out Station location"},
    DocType.GRN: {"purpose": "Note"},
}


class HeaderForm(forms.Form):
    doc_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), label="Date")
    issue_kind = forms.ChoiceField(choices=[("", "—")] + IssueKind.choices, required=False, label="Kind of issue")
    holder = forms.ModelChoiceField(queryset=Person.objects.none(), required=False)
    department = forms.ModelChoiceField(queryset=Department.objects.none(), required=False)
    destination = forms.ModelChoiceField(
        queryset=Location.objects.none(), required=False, label="Destination (district)"
    )
    expected_return_at = forms.DateTimeField(
        required=False,
        label="Expected return",
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        input_formats=["%Y-%m-%dT%H:%M"],
    )
    vendor = forms.ModelChoiceField(queryset=Vendor.objects.none(), required=False)
    reference_no = forms.CharField(required=False, max_length=60, label="Challan / invoice no.")
    amount = forms.DecimalField(required=False, max_digits=12, decimal_places=2, min_value=0, label="Amount (BDT)")
    technician = forms.CharField(required=False, max_length=120, label="Technician / service centre")
    incident_kind = forms.ChoiceField(
        required=False,
        label="Missing or damaged",
        choices=[("", "—"), (Status.MISSING, "Missing / lost"), (Status.DAMAGED, "Damaged")],
    )
    occurred_on = forms.DateField(
        required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), label="Date it happened"
    )
    incident_place = forms.CharField(required=False, max_length=150, label="Place")
    reporter_name = forms.CharField(required=False, max_length=120, label="Reporter")
    videographer_name = forms.CharField(required=False, max_length=120, label="Videographer")
    reason_code = forms.ChoiceField(
        required=False, choices=[("", "—")] + AdjustmentReason.choices, label="Reason category"
    )
    reason_text = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}), label="Reason")
    purpose = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}), label="Purpose")
    remarks = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, doc_type, *args, can_view_costs=False, **kwargs):
        super().__init__(*args, **kwargs)
        wanted = [f for f in HEADER_FIELDS[doc_type] if can_view_costs or f not in COST_FIELDS]
        for name in list(self.fields):
            if name not in wanted:
                del self.fields[name]
        self.order_fields(wanted)
        for name, label in LABELS.get(doc_type, {}).items():
            if name in self.fields:
                self.fields[name].label = label
        if "holder" in self.fields:
            self.fields["holder"].queryset = Person.objects.filter(is_active=True).select_related("district")
        if "department" in self.fields:
            self.fields["department"].queryset = Department.objects.filter(is_active=True)
        if "destination" in self.fields:
            self.fields["destination"].queryset = Location.objects.filter(type="DISTRICT", is_active=True)
        if "vendor" in self.fields:
            self.fields["vendor"].queryset = Vendor.objects.filter(is_active=True)
        if doc_type in (DocType.ISS, DocType.RET):
            self.fields["holder"].required = True
        if doc_type == DocType.ISS:
            self.fields["issue_kind"].required = True
        if doc_type in (DocType.WOF, DocType.ADJ, DocType.REV):
            self.fields["reason_text"].required = True
        if not self.is_bound and "doc_date" in self.fields:
            self.initial.setdefault("doc_date", timezone.localdate())

    def clean(self):
        c = super().clean()
        # Fields that only apply to some kinds are cleared so they cannot confuse posting.
        kind = c.get("issue_kind")
        if "destination" in self.fields and "issue_kind" in self.fields and kind != IssueKind.OUT_STATION:
            c["destination"] = None
        if "expected_return_at" in self.fields and kind in (IssueKind.PERMANENT, IssueKind.CORRESPONDENT):
            c["expected_return_at"] = None
        return c

    def header_values(self):
        return {k: v for k, v in self.cleaned_data.items() if k in self.fields}


class LineForm(forms.Form):
    ref = forms.CharField(widget=forms.HiddenInput)
    source = forms.CharField(required=False)
    to_status = forms.CharField(required=False)
    qty = forms.IntegerField(min_value=1, initial=1)
    new_serial = forms.CharField(required=False, max_length=100)
    new_label = forms.CharField(required=False, max_length=30)
    new_asset_tag = forms.CharField(required=False, max_length=30)
    unit_cost = forms.DecimalField(required=False, max_digits=12, decimal_places=2, min_value=0)
    remarks = forms.CharField(required=False, max_length=250)


class PasteForm(forms.Form):
    rows = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 5, "placeholder": "CAM-0001\t2\nSN12345\t1"}),
        label="Paste rows from Excel (code or serial, quantity[, new serial])",
    )


class ReasonForm(forms.Form):
    reason = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), max_length=1000)


class AttachmentForm(forms.Form):
    file = forms.FileField()
