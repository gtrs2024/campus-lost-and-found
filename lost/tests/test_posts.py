"""The feed, lost posts and the archive."""

from datetime import timedelta
from io import BytesIO
from pathlib import Path
from threading import Barrier, Thread

from django.db import connection, transaction
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import User
from items.models import Item
from items.tests.base import SECRET, make_photo
from lost import actions
from lost.models import LostItem, LostPhoto

from .base import LostTestCase


class FeedTests(LostTestCase):
    def test_lost_and_found_together_newest_first(self):
        for title, minutes in (("Pen", 30), ("Mug", 10)):
            item = self.make_item(self.finder, title)
            Item.objects.filter(pk=item.pk).update(created_at=timezone.now() - timedelta(minutes=minutes))
        Item.objects.filter(pk=self.item.pk).update(created_at=timezone.now() - timedelta(hours=2))
        self.make_lost(self.owner, "Scarf", days_ago=1)
        LostItem.objects.filter(pk=self.lost.pk).update(posted_at=timezone.now() - timedelta(minutes=20))
        page = self.get(self.other, "feed")
        self.assertEqual(self.titles(page), ["Mug", "Casio calculator", "Pen", "Black umbrella", "Scarf"])
        self.assertEqual([post.kind for post in page.context["page"].object_list][:2], ["found", "lost"])

    def test_the_feed_is_the_first_page_after_login(self):
        self.owner.set_password("correct-Horse-battery-9")
        self.owner.save()
        page = self.client.post(reverse("login"), {"username": self.owner.email, "password": "correct-Horse-battery-9"})
        self.assertRedirects(page, reverse("feed"))
        self.assertRedirects(self.client.get(reverse("home")), reverse("feed"))

    def test_each_tab_shows_only_its_own_kind(self):
        self.make_lost(self.owner, "Old hat", days_ago=40)
        for page, titles in (
            ("feed", ["Casio calculator", "Black umbrella"]), ("lost_list", ["Casio calculator"]),
            ("item_list", ["Black umbrella"]), ("lost_archive", ["Old hat"]),
        ):
            with self.subTest(page=page):
                self.assertCountEqual(self.titles(self.get(self.other, page)), titles)

    def test_pages_do_not_repeat_or_skip_a_post(self):
        for number in range(15):
            self.make_lost(self.owner, f"Lost {number}")
            self.make_item(self.finder, f"Found {number}")
        seen = [title for page in (1, 2, 3) for title in self.titles(self.get(self.other, "feed", page=page))]
        self.assertEqual((len(seen), len(set(seen))), (32, 32))

    def test_search_works_on_both_kinds_and_never_reads_the_secret(self):
        self.assertEqual(self.titles(self.get(self.other, "feed", q="blue sticker")), ["Casio calculator"])
        self.assertEqual(self.titles(self.get(self.other, "feed", q="wooden handle")), ["Black umbrella"])
        self.assertEqual(self.titles(self.get(self.other, "feed", q="R.K.")), [])

    def test_the_feed_shows_no_names_and_never_loads_the_secret(self):
        with CaptureQueriesContext(connection) as queries:
            page = self.get(self.other, "feed")
        self.assertNotIn("privatedetails", str([query["sql"] for query in queries]).lower())
        for hidden in (SECRET, self.finder.full_name, self.owner.full_name, self.owner.email):
            self.assertNotContains(page, hidden)


class LostPostTests(LostTestCase):
    def test_posting_without_a_photo_and_with_one(self):
        self.post(self.other, "lost_create", data=self.lost_data())
        self.post(self.other, "lost_create", data=self.lost_data(title="Cap", photos=[make_photo()]))
        cap, hoodie = LostItem.objects.filter(owner=self.other)
        self.assertEqual((hoodie.title, hoodie.photos.count(), cap.photos.count()), ("Blue hoodie", 0, 1))

    def test_nobody_can_post_as_someone_else(self):
        self.post(self.other, "lost_create", data=self.lost_data(owner=self.owner.pk, posted_at="2099-01-01"))
        post = LostItem.objects.get(title="Blue hoodie")
        self.assertEqual(post.owner, self.other)
        self.assertLess(post.posted_at, timezone.now())

    def test_photos_are_cleaned_and_checked_like_any_other(self):
        exif = Image.Exif()
        exif[0x0110] = "MeerasPhone"
        data = BytesIO()
        Image.new("RGB", (40, 30)).save(data, "JPEG", exif=exif)
        upload = make_photo(name="x.jpg")
        upload.file = BytesIO(data.getvalue())
        upload.size = len(data.getvalue())
        self.post(self.other, "lost_create", data=self.lost_data(photos=[upload]))
        self.assertNotIn(b"MeerasPhone", Path(LostPhoto.objects.get().image.path).read_bytes())
        fake = make_photo()
        fake.file, fake.size = BytesIO(b"#!/bin/sh"), 9
        page = self.post(self.other, "lost_create", data=self.lost_data(title="Fake", photos=[fake]))
        self.assertIn("photos", page.context["form"].errors)

    def test_the_date_cannot_be_in_the_future(self):
        tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
        page = self.post(self.other, "lost_create", data=self.lost_data(lost_on=tomorrow))
        self.assertIn("lost_on", page.context["form"].errors)

    def test_only_the_owner_can_change_a_post(self):
        """The same IDOR check as for found items, for every button."""
        photo = self.add_lost_photo(self.lost)
        for user in (self.other, self.staff, self.admin):
            for page in ("lost_edit", "lost_to_archive", "lost_post_again", "lost_got_back"):
                with self.subTest(user=str(user), page=page):
                    response = self.post(user, page, self.lost.pk, data=self.lost_data())
                    self.assertEqual(response.status_code, 403)
        for user in (self.other, self.admin):
            self.assertEqual(self.post(user, "lost_remove", self.lost.pk).status_code, 403)
        mine = self.make_lost(self.other, "Pen")
        self.add_lost_photo(mine)
        self.post(self.other, "lost_edit", mine.pk, data=self.lost_data(remove_photos=[photo.pk]))
        self.assertTrue(LostPhoto.objects.filter(pk=photo.pk).exists())
        self.lost.refresh_from_db()
        self.assertEqual((self.lost.title, self.lost.state), ("Casio calculator", "Still looking"))

    def test_owner_can_edit_and_it_does_not_jump_to_the_top(self):
        before = self.lost.posted_at
        self.post(self.owner, "lost_edit", self.lost.pk, data=self.lost_data())
        self.lost.refresh_from_db()
        self.assertEqual((self.lost.title, self.lost.posted_at), ("Blue hoodie", before))

    def test_only_staff_see_whose_post_it_is(self):
        for user, times in ((self.other, 0), (self.admin, 0), (self.staff, 1)):
            page = self.get(user, "lost_detail", self.lost.pk)
            self.assertContains(page, self.owner.full_name, count=times)
            self.assertContains(page, self.owner.email, count=times)

    def test_removing_hides_the_post_and_its_photo_and_closes_its_chats(self):
        photo, chat = self.add_lost_photo(self.lost), self.start_chat()
        self.post(self.staff, "lost_remove", self.lost.pk)
        for user, status in ((self.other, 404), (self.finder, 404), (self.owner, 200), (self.staff, 200)):
            with self.subTest(user=str(user)):
                self.assertEqual(self.get(user, "lost_detail", self.lost.pk).status_code, status)
                self.assertEqual(self.get(user, "lost_photo", photo.pk).status_code, status)
        chat.refresh_from_db()
        self.assertFalse(chat.is_open)
        self.assertNotIn("Casio calculator", self.titles(self.get(self.other, "feed")))

    def test_buttons_do_nothing_when_only_opened(self):
        for page in ("lost_to_archive", "lost_post_again", "lost_got_back", "lost_have_this"):
            self.assertEqual(self.get(self.owner, page, self.lost.pk).status_code, 405)
        self.get(self.owner, "lost_remove", self.lost.pk)
        self.lost.refresh_from_db()
        self.assertEqual(self.lost.state, "Still looking")

    def test_html_is_shown_as_text(self):
        bad = "<script>alert(1)</script>"
        post = self.make_lost(self.owner, bad, caption=bad, location=bad)
        for page, args in (("feed", []), ("lost_detail", [post.pk])):
            self.assertNotContains(self.get(self.other, page, *args), "<script>alert")

    def test_five_posts_in_the_feed_at_a_time(self):
        for number in range(5):
            self.post(self.other, "lost_create", data=self.lost_data(title=f"Thing {number}"))
        page = self.post(self.other, "lost_create", data=self.lost_data(title="Sixth"))
        self.assertContains(page, "You already have 5 lost posts")
        self.assertEqual(self.other.lost_items.count(), 5)
        actions.archive(self.other.lost_items.first(), self.other)
        self.post(self.other, "lost_create", data=self.lost_data(title="Sixth"))
        self.assertEqual(self.other.lost_items.in_feed().count(), 5)


class ArchiveTests(LostTestCase):
    def state(self, post):
        post.refresh_from_db()
        return post.state

    def test_the_owner_can_archive_a_post_and_others_still_find_it(self):
        self.post(self.owner, "lost_to_archive", self.lost.pk)
        self.assertEqual(self.state(self.lost), "In the archive")
        self.assertNotIn("Casio calculator", self.titles(self.get(self.other, "feed")))
        self.assertEqual(self.titles(self.get(self.other, "lost_archive", q="casio")), ["Casio calculator"])
        self.post(self.finder, "lost_have_this", self.lost.pk)
        self.assertEqual(self.lost.chats.count(), 1)

    def test_posts_move_there_by_themselves_after_30_days(self):
        self.make_lost(self.owner, "Day 29", days_ago=29)
        self.make_lost(self.owner, "Day 31", days_ago=31)
        self.assertEqual(self.titles(self.get(self.other, "lost_archive")), ["Day 31"])
        self.assertIn("Day 29", self.titles(self.get(self.other, "feed")))

    def test_post_again_goes_to_the_top_only_once_a_week(self):
        old = self.make_lost(self.owner, "Old hat", days_ago=40)
        self.post(self.owner, "lost_post_again", old.pk)
        self.assertEqual(self.titles(self.get(self.other, "feed"))[0], "Old hat")

        newer = self.make_lost(self.other, "Newer thing")
        for _ in range(3):  # archive and post again, over and over
            self.post(self.owner, "lost_to_archive", old.pk)
            self.post(self.owner, "lost_post_again", old.pk)
        self.assertEqual(self.state(old), "Still looking")
        self.assertEqual(self.titles(self.get(self.other, "feed"))[:2], [newer.title, "Old hat"])

    def test_found_items_never_go_to_the_archive(self):
        Item.objects.update(created_at=timezone.now() - timedelta(days=300))
        self.assertEqual(self.titles(self.get(self.other, "lost_archive")), [])
        self.assertIn("Black umbrella", self.titles(self.get(self.other, "feed")))


class SameMomentTests(TransactionTestCase):
    def test_posting_many_at_once_does_not_beat_the_limit(self):
        owner = User.objects.create_user("a@college.edu", "A", None)
        start = Barrier(9)

        def send():
            try:
                start.wait()
                with transaction.atomic():
                    actions.check_room_in_feed(owner)
                    LostTestCase.make_lost(owner)
            except actions.LostError:
                pass
            finally:
                connection.close()

        threads = [Thread(target=send) for _ in range(9)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(LostItem.objects.count(), 5)
