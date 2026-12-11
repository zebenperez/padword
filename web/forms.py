from django import forms

from .models import ProjectGeneralOpening


class ProjectGeneralOpeningForm(forms.ModelForm):
    class Meta:
        model = ProjectGeneralOpening
        fields = ('show_open_all_button', 'unlock_interval_seconds', 'unlock_repetitions')
        widgets = {
            'show_open_all_button': forms.CheckboxInput(
                attrs={'class': 'form-check-input flex-shrink-0 mt-0', 'role': 'switch'},
            ),
            'unlock_interval_seconds': forms.TextInput(attrs={'class': 'form-control', 'inputmode': 'numeric'}),
            'unlock_repetitions': forms.TextInput(attrs={'class': 'form-control', 'inputmode': 'numeric'}),
        }
