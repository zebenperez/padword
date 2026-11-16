from django import forms

from .models import (
    Catalog, DailyCash, OrderPayment, PaymentMethod, Product, ProductCategory,
    ReceiptProfile, SalesPoint, ServiceTable,
)


class CatalogForm(forms.ModelForm):
    class Meta:
        model = Catalog
        fields = ("project_uuid", "name", "currency", "active")
        widgets = {
            "project_uuid": forms.TextInput(attrs={"class": "form-control"}),
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "currency": forms.TextInput(attrs={"class": "form-control", "maxlength": 3}),
            "active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


class ProductCategoryForm(forms.ModelForm):
    class Meta:
        model = ProductCategory
        fields = ("parent", "name", "position", "active")
        widgets = {
            "parent": forms.Select(attrs={"class": "form-select"}),
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "position": forms.NumberInput(attrs={"class": "form-control"}),
            "active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, catalog, **kwargs):
        super().__init__(*args, **kwargs)
        parents = ProductCategory.objects.filter(catalog=catalog)
        if self.instance.pk:
            parents = parents.exclude(pk=self.instance.pk)
        self.fields["parent"].queryset = parents


class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = (
            "category", "sku", "external_code", "name", "description", "price",
            "tax_rate", "position", "favorite", "active",
        )
        widgets = {
            "category": forms.Select(attrs={"class": "form-select"}),
            "sku": forms.TextInput(attrs={"class": "form-control"}),
            "external_code": forms.TextInput(attrs={"class": "form-control"}),
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "price": forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
            "tax_rate": forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
            "position": forms.NumberInput(attrs={"class": "form-control"}),
            "favorite": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, catalog, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = ProductCategory.objects.filter(catalog=catalog)


class SalesPointForm(forms.ModelForm):
    receipt_header = forms.CharField(
        label="Cabecera del ticket", required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}),
    )
    receipt_footer = forms.CharField(
        label="Pie del ticket", required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}),
    )

    class Meta:
        model = SalesPoint
        fields = (
            "catalog", "name", "code", "position", "active", "allow_partial_sends",
            "allow_free_items", "allow_room_charge", "uses_tables",
        )
        widgets = {
            "catalog": forms.Select(attrs={"class": "form-select"}),
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "code": forms.TextInput(attrs={"class": "form-control"}),
            "position": forms.NumberInput(attrs={"class": "form-control"}),
            "active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "allow_partial_sends": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "allow_free_items": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "allow_room_charge": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "uses_tables": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, project_uuid, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["catalog"].queryset = Catalog.objects.filter(project_uuid=project_uuid, active=True)
        if self.instance.pk:
            try:
                self.fields["receipt_header"].initial = self.instance.receipt_profile.header
                self.fields["receipt_footer"].initial = self.instance.receipt_profile.footer
            except ReceiptProfile.DoesNotExist:
                pass


class ServiceTableForm(forms.ModelForm):
    class Meta:
        model = ServiceTable
        fields = ("name", "code", "position", "capacity", "active")
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "code": forms.TextInput(attrs={"class": "form-control"}),
            "position": forms.NumberInput(attrs={"class": "form-control"}),
            "capacity": forms.NumberInput(attrs={"class": "form-control"}),
            "active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


class ServiceTableRangeForm(forms.Form):
    prefix = forms.CharField(label="Prefijo", max_length=150, initial="Mesa", widget=forms.TextInput(attrs={"class": "form-control"}))
    start = forms.IntegerField(label="Desde", min_value=1, initial=1, widget=forms.NumberInput(attrs={"class": "form-control"}))
    end = forms.IntegerField(label="Hasta", min_value=1, initial=10, widget=forms.NumberInput(attrs={"class": "form-control"}))
    capacity = forms.IntegerField(label="Capacidad", min_value=1, required=False, widget=forms.NumberInput(attrs={"class": "form-control"}))
    active = forms.BooleanField(label="Activa", required=False, initial=True, widget=forms.CheckboxInput(attrs={"class": "form-check-input"}))

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("start"), cleaned.get("end")
        if start and end and end < start:
            self.add_error("end", "El final debe ser igual o superior al inicio.")
        if start and end and end - start > 199:
            self.add_error("end", "Puedes crear un máximo de 200 mesas por operación.")
        return cleaned


class DailyCashOpeningForm(forms.ModelForm):
    class Meta:
        model = DailyCash
        fields = ("opening_amount",)
        widgets = {
            "opening_amount": forms.NumberInput(attrs={
                "class": "form-control", "step": "0.01", "min": "0", "inputmode": "decimal",
                "placeholder": "0,00",
            }),
        }

    def clean_opening_amount(self):
        amount = self.cleaned_data["opening_amount"]
        if amount is None or amount < 0:
            raise forms.ValidationError("El fondo de caja debe ser cero o un importe positivo.")
        return amount


class OrderPaymentForm(forms.ModelForm):
    class Meta:
        model = OrderPayment
        fields = ("payment_method", "amount")
        widgets = {
            "payment_method": forms.Select(attrs={"class": "form-select"}),
            "amount": forms.NumberInput(attrs={
                "class": "form-control", "step": "0.01", "min": "0.01", "inputmode": "decimal",
            }),
        }

    def __init__(self, *args, sales_point, balance=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.balance = balance
        self.fields["payment_method"].queryset = PaymentMethod.objects.filter(
            sales_point=sales_point, active=True
        )
        if balance is not None:
            self.fields["amount"].initial = balance

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount is None or amount <= 0:
            raise forms.ValidationError("El importe debe ser superior a cero.")
        if self.balance is not None and amount > self.balance:
            raise forms.ValidationError("El importe no puede superar el saldo pendiente.")
        return amount
