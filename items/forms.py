import re

from django import forms
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import Category, Item, Photo, PrivateDetails
from .photos import MAX_MEGABYTES, MAX_PHOTOS, clean_photo


class ManyFilesInput(forms.FileInput):
    allow_multiple_selected = True


class PhotosField(forms.FileField):
    """Lets someone choose several photos at once, and makes a clean copy of each."""

    widget = ManyFilesInput(attrs={"accept": "image/jpeg,image/png,image/webp"})

    def clean(self, files, initial=None):
        files = files or []
        if len(files) > MAX_PHOTOS:  # count first, before opening any of them
            raise forms.ValidationError(f"Choose up to {MAX_PHOTOS} photos.")
        return [clean_photo(super(PhotosField, self).clean(file, initial)) for file in files]


def simplify(text):
    """ "One bent rib!" and "one  bent RIB" both become "one bent rib"."""
    return re.sub(r"[\W_]+", " ", text.casefold()).strip()


def find_leak(private, public):
    """
    Return the first part of the private details that is repeated in public text.

    Checks the whole text, then each sentence or line of three or more words.
    It can't spot the same fact written in different words.
    """
    public = f" {simplify(public)} "
    # The (?<!\b\w) part means "not after a single letter", so the dots in
    # initials like "R.K." don't count as the end of a sentence.
    sentences = re.split(r"(?<!\b\w)[.!?;]\s+|\n+", private)
    for part in [private, *(s for s in sentences if len(simplify(s).split()) >= 3)]:
        if simplify(part) and f" {simplify(part)} " in public:
            return part.strip(" .!?;\n")
    return None


class PhotosForm(forms.ModelForm):
    """The photo part of a post. Found items and lost items both use it."""

    photo_model = None  # Photo or LostPhoto
    photo_owner = None  # the name of its link to the post

    photos = PhotosField(
        label="Photos (optional)",
        required=False,
        help_text=f"Up to {MAX_PHOTOS} photos, {MAX_MEGABYTES} MB each. JPEG, PNG or WebP. ",
    )
    remove_photos = forms.ModelMultipleChoiceField(
        label="Photos to delete",
        queryset=Photo.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            # Only this post's own photos are valid choices, so nobody can
            # delete someone else's photo by sending a different number.
            self.fields["remove_photos"].queryset = self.instance.photos.all()
            self.fields["photos"].label = "Add photos (optional)"
        if not self.instance.pk or not self.instance.photos.exists():
            del self.fields["remove_photos"]

    def clean(self):
        data = super().clean()
        if self.instance.pk and "photos" in data:
            kept = self.instance.photos.count() - len(data.get("remove_photos", []))
            if kept + len(data["photos"]) > MAX_PHOTOS:
                self.add_error(
                    "photos",
                    f"A post can have {MAX_PHOTOS} photos. Tick some to delete, or add fewer.",
                )
        return data

    def save_photos(self, post):
        for photo in self.cleaned_data.get("remove_photos", []):
            photo.delete()
        for upload in self.cleaned_data["photos"]:
            self.photo_model.objects.create(**{self.photo_owner: post}, image=upload)


def not_in_the_future(date):
    if date > timezone.localdate():
        raise forms.ValidationError("This date is in the future.")
    return date


class ItemForm(PhotosForm):
    """Used both to post a found item and to edit it."""

    photo_model, photo_owner = Photo, "item"

    private_details = forms.CharField(
        label="Private details",
        max_length=1000,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text=(
            "Only you and desk staff can see this. Write what only the real owner would know. "
            "Example: “A blue thread is sewn inside the strap. The zip sticks.” No special marks? "
            "Write the exact spot, the time, the brand or size, or anything found with it."
        ),
    )

    field_order = [
        "title", "category", "location", "found_on",
        "caption", "private_details", "remove_photos", "photos",
    ]

    class Meta:
        model = Item
        fields = ["title", "category", "location", "found_on", "caption"]
        labels = {"title": "What is it?"}
        help_texts = {
            "title": "A few words, like “Black umbrella”.",
            "caption": (
                "Anyone with an account can read this. Describe how it looks, but keep back one or "
                "two details only the owner would know. Example: “Black umbrella with a long "
                "stick. Looks old, with a curved wooden handle.”"
            ),
        }
        widgets = {
            "caption": forms.Textarea(attrs={"rows": 4}),
            "found_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["private_details"].initial = self.instance.private_details.text
        self.fields["photos"].help_text += "Check that they don't show your private details."

    def clean_found_on(self):
        return not_in_the_future(self.cleaned_data["found_on"])

    def clean(self):
        data = super().clean()

        public = "\n".join(data.get(name, "") for name in ("title", "location", "caption"))
        leak = find_leak(data.get("private_details", ""), public)
        if leak:
            self.add_error(
                "private_details",
                f"“{leak}” is also in the public part of your post, so everyone could read it. "
                "Take it out of there, or choose a different private detail.",
            )
        return data

    def save(self, finder=None):
        # "atomic" means all of this is saved or none of it is, so there can
        # never be a post without its private details.
        with transaction.atomic():
            item = super().save(commit=False)
            if finder is not None:
                item.finder = finder
            item.save()
            PrivateDetails.objects.update_or_create(
                item=item, defaults={"text": self.cleaned_data["private_details"]}
            )
            self.save_photos(item)
        return item


class SearchForm(forms.Form):
    q = forms.CharField(
        label="Keywords",
        required=False,
        max_length=100,
        widget=forms.TextInput(attrs={"placeholder": "Search posts"}),
    )
    category = forms.ChoiceField(
        required=False, choices=[("", "Any category"), *Category.choices]
    )
    place = forms.CharField(label="Where", required=False, max_length=100)
    since = forms.DateField(
        label="On or after",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )

    def results(self):
        return self.matches(Item.objects.visible(), "found_on").prefetch_related("photos")

    def matches(self, posts, date):
        """
        Find matching posts using PUBLIC parts only. "date" is the date's field.

        Never add private_details here. If search looked at it, someone could
        try "R.K.", see the umbrella appear, and learn the secret.
        """
        self.is_valid()  # fills cleaned_data with the boxes that make sense
        data = self.cleaned_data
        for word in data.get("q", "").split():
            posts = posts.filter(
                Q(title__icontains=word) | Q(caption__icontains=word) | Q(location__icontains=word)
            )
        if data.get("category"):
            posts = posts.filter(category=data["category"])
        if data.get("place"):
            posts = posts.filter(location__icontains=data["place"])
        if data.get("since"):
            posts = posts.filter(**{f"{date}__gte": data["since"]})
        return posts
