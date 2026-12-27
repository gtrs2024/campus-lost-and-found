"""The most important tests: private details must stay private."""

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from items.models import Item, Photo

from .base import SECRET, ItemTestCase


class PrivateDetailsTests(ItemTestCase):
    def test_only_the_finder_and_staff_see_private_details(self):
        for user, allowed in (
            (self.finder, True),
            (self.staff, True),
            (self.other, False),
            (self.admin, False),  # least privilege: admins only manage users
        ):
            with self.subTest(user=str(user)):
                response = self.get(user, "item_detail", self.item.pk)
                self.assertEqual(SECRET in response.content.decode(), allowed)
                self.assertEqual("Finder Person" in response.content.decode(), allowed)

    def test_the_secret_is_never_even_loaded_for_other_people(self):
        """Not just hidden on the page: the database is never asked for it."""
        pages = (
            ("item_detail", [self.item.pk], {}),
            ("item_list", [], {}),
            ("item_list", [], {"q": "R.K.", "place": "library"}),
        )
        for page, args, query in pages:
            with self.subTest(page=page, query=query):
                with CaptureQueriesContext(connection) as queries:
                    self.get(self.other, page, *args, **query)
                self.assertTrue(any("items_item" in q["sql"] for q in queries))
                self.assertFalse(any("privatedetails" in q["sql"] for q in queries))

    def test_searching_for_the_secret_finds_nothing(self):
        for user in (self.other, self.finder, self.staff):
            for word in ("R.K.", "Initials", "scratched"):
                for box in ("q", "place"):
                    with self.subTest(user=str(user), word=word, box=box):
                        response = self.get(user, "item_list", **{box: word})
                        self.assertEqual(response.context["page"].paginator.count, 0)

    def test_private_details_do_not_appear_in_logs(self):
        self.assertNotIn("R.K.", f"{self.item.private_details!r} {self.item!r}")


class OtherPeoplesPostsTests(ItemTestCase):
    """IDOR: typing someone else's item number into the address."""

    def test_only_the_finder_can_edit(self):
        for user in (self.other, self.staff, self.admin):
            with self.subTest(user=str(user)):
                page = self.get(user, "item_edit", self.item.pk)
                self.assertEqual(page.status_code, 403)
                self.assertNotContains(page, SECRET, status_code=403)
                sent = self.post(user, "item_edit", self.item.pk, data=self.form_data())
                self.assertEqual(sent.status_code, 403)
        self.item.refresh_from_db()
        self.assertEqual(self.item.title, "Black umbrella")

    def test_only_the_finder_and_staff_can_remove(self):
        for user, status in ((self.other, 403), (self.admin, 403), (self.finder, 302), (self.staff, 302)):
            with self.subTest(user=str(user)):
                item = self.make_item(self.finder, "Blue pen")
                self.assertEqual(self.post(user, "item_remove", item.pk).status_code, status)
                item.refresh_from_db()
                self.assertEqual(item.is_removed, status == 302)

    def test_removed_posts_look_missing_to_everyone_else(self):
        photo = self.add_photo(self.item)
        self.item.remove(self.finder)
        for user, status in ((self.other, 404), (self.admin, 404), (self.finder, 200), (self.staff, 200)):
            with self.subTest(user=str(user)):
                self.assertEqual(self.get(user, "item_detail", self.item.pk).status_code, status)
                response = self.get(user, "photo", photo.pk)
                self.assertEqual(response.status_code, status)
                b"".join(response)  # read the photo to the end, which closes the file

    def test_removed_posts_cannot_be_edited(self):
        self.item.remove(self.staff)
        self.assertEqual(self.get(self.finder, "item_edit", self.item.pk).status_code, 403)

    def test_nobody_can_delete_a_photo_from_someone_elses_post(self):
        theirs = self.add_photo(self.item)
        mine = self.make_item(self.other, "Blue pen", secret="Chewed at the end")
        self.add_photo(mine)
        response = self.post(
            self.other, "item_edit", mine.pk, data=self.form_data(remove_photos=[theirs.pk])
        )
        self.assertIn("remove_photos", response.context["form"].errors)
        self.assertTrue(Photo.objects.filter(pk=theirs.pk).exists())

    def test_my_posts_shows_only_my_own(self):
        self.make_item(self.other, "Blue pen")
        response = self.get(self.other, "profile", show="found")
        self.assertContains(response, "Blue pen")
        self.assertNotContains(response, "Black umbrella")

    def test_visitors_without_an_account_see_nothing(self):
        photo = self.add_photo(self.item)
        for page, args in (
            ("item_list", []), ("profile", []), ("item_create", []),
            ("item_detail", [self.item.pk]), ("item_edit", [self.item.pk]),
            ("item_remove", [self.item.pk]), ("photo", [photo.pk]),
        ):
            with self.subTest(page=page):
                address = reverse(page, args=args)
                for response in (self.client.get(address), self.client.post(address)):
                    self.assertRedirects(response, f"{reverse('login')}?next={address}")
        self.assertFalse(Item.objects.get().is_removed)
