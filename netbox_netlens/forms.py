"""Display-options form (IMPLEMENTATION.md §4.1/§9.2)."""
from django import forms

from netbox_netlens.graph import OPTION_PARAMS


class OptionsForm(forms.Form):
    """BooleanFields named as in §4.1 + `ignore_types` MultipleChoiceField."""

    ignore_types = forms.MultipleChoiceField(
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for key in OPTION_PARAMS:
            if key == 'ignore_types':
                continue
            self.fields[key] = forms.BooleanField(required=False)
