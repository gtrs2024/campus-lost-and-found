from django import forms
from django.db import transaction

from items.forms import PhotosForm, not_in_the_future

from .models import LostItem, LostPhoto


class LostItemForm(PhotosForm):
    """Used both to post a lost item and to edit it."""

    photo_model, photo_owner = LostPhoto, "lost_item"

    field_order = ["title", "category", "location", "lost_on", "caption", "remove_photos", "photos"]

    class Meta:
        model = LostItem
        fields = ["title", "category", "location", "lost_on", "caption"]
        labels = {"title": "What did you lose?"}
        help_texts = {
            "title": "A few words, like “Casio calculator”.",
            "caption": (
                "Anyone with an account can read this. Describe how it looks, but leave out one "
                "detail, such as a name inside it. Then whoever finds it can ask you about that, "
                "and be sure it's yours."
            ),
        }
        widgets = {
            "caption": forms.Textarea(attrs={"rows": 4}),
            "lost_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["photos"].help_text += "Check that they don't show the detail you left out."

    def clean_lost_on(self):
        return not_in_the_future(self.cleaned_data["lost_on"])

    @transaction.atomic
    def save(self, owner=None):
        post = super().save(commit=False)
        if owner is not None:
            post.owner = owner
        post.save()
        self.save_photos(post)
        return post


class DirectMessageForm(forms.Form):
    text = forms.CharField(
        label="Message",
        max_length=1000,
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "Type a message"}),
    )


class ReportForm(forms.Form):
    reason = forms.CharField(
        label="What went wrong?",
        max_length=300,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text="Staff will read this and the whole chat.",
    )
