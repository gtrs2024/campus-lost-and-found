"""Creating, editing and removing posts."""

from datetime import timedelta
from io import StringIO

from django.contrib.staticfiles import finders
from django.core.management import CommandError, call_command
from django.db.models import ProtectedError
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from items.forms import find_leak
from items.models import Category, Item
from lost.models import LostItem

from .base import ItemTestCase


class PostingTests(ItemTestCase):
    def test_posting_an_item(self):
        response = self.post(self.other, "item_create", data=self.form_data())
        item = Item.objects.get(title="Red scarf")
        self.assertRedirects(response, reverse("item_detail", args=[item.pk]))
        self.assertEqual(item.finder, self.other)
        self.assertEqual(item.private_details.text, "Name tag says Meera")

    def test_caption_and_private_details_are_both_required(self):
        for name in ("caption", "private_details"):
            with self.subTest(field=name):
                response = self.post(self.other, "item_create", data=self.form_data(**{name: "  "}))
                self.assertIn(name, response.context["form"].errors)
        self.assertFalse(Item.objects.filter(title="Red scarf").exists())

    def test_nobody_can_post_as_someone_else(self):
        data = self.form_data(finder=self.staff.pk, removed_by=self.staff.pk)
        self.post(self.other, "item_create", data=data)
        self.assertEqual(Item.objects.get(title="Red scarf").finder, self.other)

    def test_date_can_be_today_but_not_in_the_future(self):
        tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
        response = self.post(self.other, "item_create", data=self.form_data(found_on=tomorrow))
        self.assertIn("found_on", response.context["form"].errors)

    def test_form_refuses_a_caption_that_gives_away_the_secret(self):
        data = self.form_data(caption="Red scarf. The NAME TAG says  Meera!")
        response = self.post(self.other, "item_create", data=data)
        self.assertIn("private_details", response.context["form"].errors)
        self.assertFalse(Item.objects.filter(title="Red scarf").exists())

    def test_html_in_a_post_is_shown_as_text(self):
        data = self.form_data(
            title="<script>alert(1)</script>",
            caption="<img src=x onerror=alert(2)>",
            private_details="<script>alert(3)</script>",
        )
        self.post(self.other, "item_create", data=data)
        item = Item.objects.latest("pk")
        for page, args in (("item_detail", [item.pk]), ("item_list", []), ("item_edit", [item.pk])):
            with self.subTest(page=page):
                response = self.get(self.other, page, *args)
                self.assertNotContains(response, "<script>")
                self.assertNotContains(response, "<img src=x")

    def test_finder_can_edit_their_post(self):
        self.post(self.finder, "item_edit", self.item.pk, data=self.form_data())
        self.item.refresh_from_db()
        self.assertEqual(self.item.title, "Red scarf")
        self.assertEqual(self.item.private_details.text, "Name tag says Meera")
        self.assertEqual(self.item.finder, self.finder)

    def test_removing_hides_the_post_but_keeps_the_record(self):
        self.post(self.staff, "item_remove", self.item.pk)
        self.item.refresh_from_db()
        self.assertEqual(self.item.removed_by, self.staff)
        self.assertIsNotNone(self.item.removed_at)
        self.assertNotContains(self.get(self.other, "item_list"), "Black umbrella")
        self.assertContains(self.get(self.staff, "staff_desk"), "Black umbrella")
        self.assertContains(self.get(self.finder, "profile", show="found"), "Removed")

    def test_opening_the_remove_page_does_not_remove_anything(self):
        self.get(self.finder, "item_remove", self.item.pk)
        self.item.refresh_from_db()
        self.assertFalse(self.item.is_removed)

    def test_a_person_with_posts_cannot_be_deleted(self):
        with self.assertRaises(ProtectedError):
            self.finder.delete()

    @override_settings(DEBUG=False)
    def test_sample_items_are_refused_on_a_real_site(self):
        with self.assertRaises(CommandError):
            call_command("create_demo_items", stdout=StringIO())

    @override_settings(DEBUG=True)
    def test_sample_items_can_be_made_twice_safely(self):
        for role in ("student", "student2", "staff"):
            User.objects.create_user(f"demo.{role}@college.edu", "Demo", None, role.rstrip("2"))
        call_command("create_demo_items", stdout=StringIO())
        counts = Item.objects.count(), LostItem.objects.count()
        call_command("create_demo_items", stdout=StringIO())
        self.assertEqual((Item.objects.count(), LostItem.objects.count()), counts)


class FindLeakTests(SimpleTestCase):
    private = "Initials R.K. on the handle. One bent rib."

    def test_repeated_details_are_found(self):
        for public in (
            "It has one bent rib",
            "ONE   BENT, RIB",
            "Umbrella with initials R.K. on the handle",
        ):
            with self.subTest(public=public):
                self.assertIsNotNone(find_leak(self.private, public))

    def test_ordinary_captions_are_allowed(self):
        for public in ("Black umbrella with a long stick", "A sticker on the handle", ""):
            with self.subTest(public=public):
                self.assertIsNone(find_leak(self.private, public))

    def test_a_one_word_secret_is_checked_too(self):
        self.assertEqual(find_leak("Meera", "Scarf with the name Meera"), "Meera")
        self.assertIsNone(find_leak("red", "Scarf, slightly bored"))


class IconTests(SimpleTestCase):
    def test_every_category_has_an_icon_for_its_posts(self):
        for category in Category.values:
            with self.subTest(category=category):
                self.assertIsNotNone(finders.find(f"img/icons/{category}.svg"))
