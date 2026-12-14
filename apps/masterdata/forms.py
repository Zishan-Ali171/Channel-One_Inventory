from django import forms

from .models import AssetUnit, Category, Department, Item, Location, Person, Vendor, normalise_serial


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
    class Meta:
        model = Category
        fields = ("name", "sort_order", "item_code_prefix")
