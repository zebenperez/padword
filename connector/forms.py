from django import forms
from django.utils.translation import gettext_lazy as _

from .models import ProjectMewsUser


class MewsImportWindowForm(forms.ModelForm):
    import_start_time = forms.TimeField(input_formats=["%H:%M", "%H:%M:%S"])
    import_end_time = forms.TimeField(input_formats=["%H:%M", "%H:%M:%S"])

    class Meta:
        model = ProjectMewsUser
        fields = ("import_start_time", "import_end_time", "import_end_day_offset")

    def clean(self):
        cleaned_data = super().clean()
        start_time = cleaned_data.get("import_start_time")
        end_time = cleaned_data.get("import_end_time")
        end_day_offset = cleaned_data.get("import_end_day_offset")
        if (
            end_day_offset == 0
            and start_time is not None
            and end_time is not None
            and end_time <= start_time
        ):
            self.add_error("import_end_time", _("Si el fin es hoy, su hora debe ser posterior a la de inicio."))
        return cleaned_data
