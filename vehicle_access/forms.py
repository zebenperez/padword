from django import forms

from .models import PlateType, VehiclePlate, normalize_plate


class VehiclePlateForm(forms.ModelForm):
    def __init__(self, *args, project=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.project = project
        if project:
            self.fields["plate_type"].queryset = (
                PlateType.objects.available_for_project(project)
            )

    def clean_plate(self):
        plate = self.cleaned_data["plate"].upper()
        plate_normalized = normalize_plate(plate)
        if not plate_normalized:
            raise forms.ValidationError("Introduce una matrícula válida.")
        if self.project and VehiclePlate.objects.filter(
            project=self.project, plate_normalized=plate_normalized
        ).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Esta matrícula ya está registrada en el proyecto.")
        return plate

    class Meta:
        model = VehiclePlate
        fields = ("plate", "plate_type")
        widgets = {
            "plate": forms.TextInput(
                attrs={
                    "class": "mat-field mat-plate-input",
                    "placeholder": "Ej. 1234 ABC",
                    "autocomplete": "off",
                    "aria-describedby": "mat-plate-error",
                }
            ),
        }


class PlateTypeForm(forms.ModelForm):
    def __init__(self, *args, project=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.project = project
        if project:
            self.instance.project = project

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("code") == "":
            cleaned_data["code"] = None
        if not self.project:
            return cleaned_data

        for field in ("name", "code"):
            value = cleaned_data.get(field)
            if value in (None, ""):
                continue
            queryset = PlateType.objects.filter(project=self.project, **{field: value})
            if self.instance.pk:
                queryset = queryset.exclude(pk=self.instance.pk)
            if queryset.exists():
                self.add_error(field, "Ya existe un tipo con este valor en el proyecto.")
        return cleaned_data

    class Meta:
        model = PlateType
        fields = ("name", "code", "ini_hour", "end_hour")
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "code": forms.TextInput(attrs={"class": "form-control"}),
            "ini_hour": forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
            "end_hour": forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
        }
