"""Your own profile: your posts, your name and your password."""

from django.urls import reverse

from accounts.models import Role, User
from lost.tests.base import LostTestCase
from security.models import AuditEvent

PASSWORD = "correct-Horse-battery-9"
NEW = "another-Horse-battery-7"


class ProfileTests(LostTestCase):
    def test_it_shows_my_posts_and_nobody_elses(self):
        self.make_lost(self.owner, "Old hat", days_ago=40)
        self.make_lost(self.other, "Not mine")
        self.make_lost(self.other, "Not mine either", days_ago=40)
        self.make_item(self.owner, "Found mug")
        for show, titles in (("lost", ["Casio calculator"]), ("found", ["Found mug"]), ("archive", ["Old hat"])):
            with self.subTest(show=show):
                page = self.get(self.owner, "profile", show=show)
                self.assertEqual(self.titles(page), titles)
                self.assertContains(page, f"{show.title()} (1)")

    def test_finished_posts_stay_with_their_status(self):
        self.post(self.owner, "lost_got_back", self.lost.pk)
        self.assertContains(self.get(self.owner, "profile"), "Got it back")

    def test_there_is_no_page_for_someone_elses_profile(self):
        for address in (f"/profile/{self.owner.pk}/", f"/profile/?user={self.owner.pk}", f"/profile/?id={self.owner.pk}"):
            self.client.force_login(self.other)
            page = self.client.get(address)
            self.assertNotIn(self.owner.full_name, page.content.decode())
            self.assertNotIn("Casio", page.content.decode())

    def test_nonsense_in_the_address_does_not_crash_it(self):
        self.assertEqual(self.get(self.owner, "profile", show="<b>", page="x").status_code, 200)


class NameTests(LostTestCase):
    def rename(self, user, name, **extra):
        self.page = self.post(user, "change_name", data={"full_name": name, **extra})
        user.refresh_from_db()
        return user.full_name

    def test_changing_your_name_is_recorded(self):
        self.assertEqual(self.rename(self.owner, "Meera K"), "Meera K")
        event = AuditEvent.objects.get(action="name_changed")
        self.assertEqual((event.person, event.detail), (self.owner, "Meera Owner to Meera K"))
        self.assertContains(self.get(self.admin, "activity"), "Meera Owner to Meera K")

    def test_email_and_role_cannot_be_changed_here(self):
        self.rename(self.owner, "Meera K", email="x@college.edu", role="admin", is_active="", pk=self.other.pk)
        self.assertEqual((self.owner.email, self.owner.role), ("owner@college.edu", Role.STUDENT))
        self.other.refresh_from_db()
        self.assertEqual(self.other.full_name, "Other Person")

    def test_nobody_can_pretend_to_be_staff(self):
        for name in ("Staff desk", "ADMIN", "The Staff", "S.t.a.f.f Desk", "Ｓｔａｆｆ", "The St\u200baff", "Lost and Found"):
            with self.subTest(name=name):
                self.assertEqual(self.rename(self.owner, name), "Meera Owner")
                data = {"email": "new@college.edu", "full_name": name, "password1": PASSWORD, "password2": PASSWORD}
                self.client.logout()
                self.client.post(reverse("signup"), data)
                self.assertFalse(User.objects.filter(email="new@college.edu").exists())

    def test_ordinary_names_are_allowed(self):
        self.assertEqual(self.rename(self.owner, "Asha Stafford"), "Asha Stafford")
        self.assertEqual(self.rename(self.owner, "मीरा"), "मीरा")

    def test_three_changes_a_day(self):
        for name in ("One", "Two", "Three", "Four"):
            self.rename(self.owner, name)
        self.assertEqual(self.owner.full_name, "Three")
        self.assertContains(self.page, "3 times a day")


class PasswordTests(LostTestCase):
    def setUp(self):
        self.owner.set_password(PASSWORD)
        self.owner.save()

    def change(self, old, new=NEW):
        self.page = self.client.post(
            reverse("change_password"), {"old_password": old, "new_password1": new, "new_password2": new}
        )
        self.owner.refresh_from_db()
        return self.owner.check_password(new)

    def test_the_old_password_is_needed(self):
        self.client.force_login(self.owner)
        self.assertFalse(self.change("wrong"))
        self.assertTrue(self.change(PASSWORD))
        self.assertEqual(AuditEvent.objects.get(action="password_changed").person, self.owner)
        self.assertNotIn(NEW, str(list(AuditEvent.objects.values())))

    def test_weak_new_passwords_are_refused(self):
        self.client.force_login(self.owner)
        self.assertFalse(self.change(PASSWORD, "password123"))

    def test_guessing_the_old_password_is_limited(self):
        self.client.force_login(self.owner)
        for _ in range(5):
            self.change("wrong")
        self.assertFalse(self.change(PASSWORD))
        self.assertContains(self.page, "Too many tries")

    def test_other_devices_are_logged_out(self):
        thief = self.client_class()
        thief.force_login(self.owner)
        self.client.force_login(self.owner)
        self.change(PASSWORD)
        self.assertEqual(self.client.get(reverse("profile")).status_code, 200)
        self.assertEqual(thief.get(reverse("profile")).status_code, 302)
