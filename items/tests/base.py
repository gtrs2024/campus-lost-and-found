"""People, items and photos shared by all the item tests."""

import tempfile
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import Role, User
from items.models import Item, Photo, PrivateDetails

SECRET = "Initials R.K. scratched under the handle"


def make_photo(kind="PNG", name="photo.png", size=(40, 30)):
    data = BytesIO()
    Image.new("RGB", size, "teal").save(data, kind)
    return SimpleUploadedFile(name, data.getvalue())


class ItemTestCase(TestCase):
    @classmethod
    def setUpClass(cls):
        # Save test photos in a temporary folder, not in the real one.
        folder = tempfile.TemporaryDirectory()
        cls.enterClassContext(override_settings(MEDIA_ROOT=folder.name))
        super().setUpClass()
        cls.addClassCleanup(folder.cleanup)

    @classmethod
    def setUpTestData(cls):
        def person(name, role=Role.STUDENT):
            return User.objects.create_user(f"{name}@college.edu", f"{name.title()} Person", None, role)

        cls.finder = person("finder")
        cls.other = person("other")
        cls.staff = person("staff", Role.STAFF)
        cls.admin = person("admin", Role.ADMIN)
        cls.item = cls.make_item(cls.finder, "Black umbrella")

    @staticmethod
    def make_item(finder, title, secret=SECRET, **extra):
        values = {
            "category": "clothing",
            "caption": "Long stick and a curved wooden handle",
            "location": "Main library",
            "found_on": timezone.localdate(),
            **extra,
        }
        item = Item.objects.create(finder=finder, title=title, **values)
        PrivateDetails.objects.create(item=item, text=secret)
        return item

    def add_photo(self, item):
        return Photo.objects.create(item=item, image=make_photo())

    def form_data(self, **changes):
        return {
            "title": "Red scarf",
            "category": "clothing",
            "location": "Bus stop",
            "found_on": timezone.localdate().isoformat(),
            "caption": "Soft red scarf with white stripes",
            "private_details": "Name tag says Meera",
            **changes,
        }

    def get(self, user, page_name, *args, **query):
        self.client.force_login(user)
        return self.client.get(reverse(page_name, args=args), query)

    def post(self, user, page_name, *args, data=None):
        self.client.force_login(user)
        return self.client.post(reverse(page_name, args=args), data or {})
