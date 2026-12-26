import re

from django import forms
from django.db.models import Max

from .models import AssetUnit, Category, Department, Item, Location, Person, Vendor, normalise_serial
from .services import next_category_code


class ItemForm(forms.ModelForm):
    item_code = forms.CharField(required=False, max_length=20, help_text="Leave empty to generate one (e.g. CAM-0007).")

    class Meta:
        model = Item
        fields = (
            "item_code",
            "name",
            "category",
            "brand",
            "model",
            "uom",
            "tracking",
            "min_stock",
            "max_stock",
            "default_warranty_months",
            "summary_row_order",
            "remarks",
        )
        widgets = {"remarks": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.filter(is_active=True)
        if self.instance.pk:
            self.fields["item_code"].disabled = True
            if self.instance.positions.exclude(qty=0).exists() or self.instance.units.exists():
                self.fields["tracking"].disabled = True
                self.fields["tracking"].help_text = "Cannot change once the item has stock."

    def clean_item_code(self):
        code = (self.cleaned_data.get("item_code") or "").strip().upper()
        if code and Item.objects.filter(item_code__iexact=code).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This item code is already used.")
        return code

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if Item.objects.filter(name__iexact=name, is_active=True).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("An active item with this name already exists.")
        return name

    def clean(self):
        c = super().clean()
        mn, mx = c.get("min_stock"), c.get("max_stock")
        if mx is not None and mn is not None and mx < mn:
            self.add_error("max_stock", "Maximum must be at least the minimum.")
        return c


class UnitForm(forms.ModelForm):
    """Descriptive details only: status, holder and location come from documents."""

    class Meta:
        model = AssetUnit
        fields = ("serial_no", "unit_label", "asset_tag", "warranty_until", "remarks")
        widgets = {
            "warranty_until": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "remarks": forms.Textarea(attrs={"rows": 2}),
        }

    def clean_serial_no(self):
        serial = normalise_serial(self.cleaned_data["serial_no"])
        if AssetUnit.objects.filter(item=self.instance.item, serial_no=serial).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This serial already exists for this item (BR-07).")
        return serial

    def clean_asset_tag(self):
        tag = normalise_serial(self.cleaned_data.get("asset_tag") or "") or None
        if tag and AssetUnit.objects.filter(asset_tag=tag).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This asset tag is already used.")
        return tag


class PersonForm(forms.ModelForm):
    class Meta:
        model = Person
        fields = ("name", "employee_id", "designation", "department", "phone", "type", "district", "remarks")
        widgets = {"remarks": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["department"].queryset = Department.objects.filter(is_active=True)
        self.fields["district"].queryset = Location.objects.filter(type="DISTRICT", is_active=True)

    def clean_name(self):
        return " ".join(self.cleaned_data["name"].split())

    def clean_employee_id(self):
        return (self.cleaned_data.get("employee_id") or "").strip() or None

    def clean(self):
        c = super().clean()
        if c.get("type") == Person.Type.CORRESPONDENT and not c.get("district"):
            self.add_error("district", "Correspondents need their district (bureau).")
        return c


class VendorForm(forms.ModelForm):
    class Meta:
        model = Vendor
        fields = ("name", "phone", "address")

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if Vendor.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("A vendor with this name already exists.")
        return name


class DepartmentForm(forms.ModelForm):
    class Meta:
        model = Department
        fields = ("name",)

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if Department.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This department already exists.")
        return name


class LocationForm(forms.ModelForm):
    class Meta:
        model = Location
        fields = ("name", "type", "parent")

    def clean(self):
        c = super().clean()
        if (
            c.get("name")
            and Location.objects.filter(name__iexact=c["name"].strip(), type=c.get("type"))
            .exclude(pk=self.instance.pk)
            .exists()
        ):
            self.add_error("name", "This location already exists.")
        return c


class CategoryForm(forms.ModelForm):
    code = forms.CharField(
        label="Letter",
        required=False,
        max_length=2,
        help_text="Shown before the name in the Daily Summary. Leave empty to use the next free letter.",
    )
    sort_order = forms.IntegerField(
        label="Order",
        required=False,
        min_value=0,
        max_value=999,
        help_text="Position in the Daily Summary. Leave empty to put it last.",
    )

    class Meta:
        model = Category
        fields = ("name", "code", "item_code_prefix", "sort_order")
        labels = {"item_code_prefix": "Item code prefix"}
        help_texts = {"item_code_prefix": "2–6 letters or digits that start its item codes, e.g. SAT gives SAT-0001."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["code"].disabled = True  # imports and the Memory Card board refer to the letter
            self.fields["code"].help_text = "The letter cannot be changed."

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if Category.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("A category with this name already exists.")
        return name

    def clean_code(self):
        if self.instance.pk:
            return self.instance.code
        code = (self.cleaned_data.get("code") or "").strip().upper()
        if not code:
            code = next_category_code()
            if code is None:
                raise forms.ValidationError("No free letters are left.")
        if not re.fullmatch(r"[A-Z]{1,2}", code):
            raise forms.ValidationError("Use one or two letters, e.g. J.")
        if Category.objects.filter(code__iexact=code).exists():
            raise forms.ValidationError("This letter is already used by another category.")
        return code

    def clean_item_code_prefix(self):
        prefix = self.cleaned_data["item_code_prefix"].strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{2,6}", prefix):
            raise forms.ValidationError("Use 2–6 letters or digits, e.g. SAT.")
        if Category.objects.filter(item_code_prefix__iexact=prefix).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This prefix is already used by another category.")
        return prefix

    def clean_sort_order(self):
        order = self.cleaned_data.get("sort_order")
        if order is None:
            if self.instance.pk:
                return Category.objects.get(pk=self.instance.pk).sort_order
            order = (Category.objects.aggregate(m=Max("sort_order"))["m"] or 0) + 1
        return order
