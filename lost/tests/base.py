"""Shared by all the tests about lost items."""

from datetime import timedelta

from django.core.files.base import ContentFile
from django.utils import timezone

from accounts.models import Role, User
from items.tests.base import ItemTestCase, make_photo
from lost import actions
from lost.models import LostItem, LostPhoto


class LostTestCase(ItemTestCase):
    """
    owner lost a calculator. finder has it. other and staff have nothing to do
    with it. (finder, other, staff and admin come from ItemTestCase.)
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.owner = User.objects.create_user("owner@college.edu", "Meera Owner", None)
        cls.staff2 = User.objects.create_user("staff2@college.edu", "Second Desk", None, Role.STAFF)
        cls.lost = cls.make_lost(cls.owner)

    @staticmethod
    def make_lost(owner, title="Casio calculator", days_ago=0, **extra):
        ago = timezone.now() - timedelta(days=days_ago)
        values = {
            "category": "electronics", "caption": "Black, with a blue sticker", "location": "Canteen",
            "lost_on": timezone.localdate(ago), "posted_at": ago, **extra,
        }
        return LostItem.objects.create(owner=owner, title=title, **values)

    def add_lost_photo(self, post):
        return LostPhoto.objects.create(lost_item=post, image=ContentFile(make_photo().read(), "p.png"))

    def lost_data(self, **changes):
        return {
            "title": "Blue hoodie", "category": "clothing", "location": "Gym",
            "lost_on": timezone.localdate().isoformat(), "caption": "Dark blue, size M", **changes,
        }

    def start_chat(self, finder=None, post=None):
        return actions.start_chat(post or self.lost, finder or self.finder)

    def say(self, user, chat, text):
        return self.post(user, "direct_chat", chat.pk, data={"text": text})

    def titles(self, page):
        return [post.title for post in page.context["page"].object_list]
