"""Rate limiting, and the size limit on uploads."""

from datetime import timedelta
from threading import Barrier, Thread

from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Role, User
from claims import actions
from claims.models import Message
from claims.tests.base import ClaimTestCase
from security.limits import count_try
from security.models import TryCount

PASSWORD = "correct-Horse-battery-9"
HOME, ELSEWHERE = "10.0.0.1", "10.0.0.2"


class LoginLimitTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.student = User.objects.create_user("student@college.edu", "Student", PASSWORD)
        cls.admin = User.objects.create_user("admin@college.edu", "Admin", PASSWORD, Role.ADMIN)

    def log_in(self, email="student@college.edu", password="wrong", address=HOME, **headers):
        """Returns True if it worked. Keeps the page for checks."""
        self.client.logout()
        self.page = self.client.post(
            reverse("login"), {"username": email, "password": password}, REMOTE_ADDR=address, **headers
        )
        return self.page.status_code == 302

    def test_five_wrong_passwords_then_even_the_right_one_waits(self):
        for _ in range(5):
            self.assertFalse(self.log_in())
            self.assertContains(self.page, "don&#x27;t match")
        self.assertFalse(self.log_in(password=PASSWORD))
        self.assertContains(self.page, "Too many tries. Wait 15 minutes")

        TryCount.objects.update(blocked_until=timezone.now() - timedelta(seconds=1))
        self.assertTrue(self.log_in(password=PASSWORD))

    def test_the_wait_does_not_reveal_who_has_an_account(self):
        pages = []
        for email in ("student@college.edu", "nobody@college.edu"):
            for _ in range(6):
                self.log_in(email)
            pages.append(self.page.context["form"].non_field_errors())
        self.assertEqual(pages[0], pages[1])
        self.assertIn("Too many tries", str(pages[0]))

    def test_nobody_can_lock_the_real_owner_out(self):
        for _ in range(6):
            self.log_in(address=ELSEWHERE)
        self.assertTrue(self.log_in(password=PASSWORD, address=HOME))

    def test_a_made_up_address_does_not_help(self):
        for number in range(5):
            self.log_in(HTTP_X_FORWARDED_FOR=f"1.2.3.{number}")
        self.assertFalse(self.log_in(password=PASSWORD, HTTP_X_FORWARDED_FOR="9.9.9.9"))

    def test_capitals_and_spaces_do_not_give_extra_tries(self):
        for email in ("student@college.edu", "Student@college.edu", "STUDENT@COLLEGE.EDU", " student@college.edu", "student@College.edu "):
            self.log_in(email)
        self.assertFalse(self.log_in(password=PASSWORD))

    def test_thirty_wrong_passwords_across_many_accounts(self):
        for number in range(30):
            self.log_in(f"person{number}@college.edu")
            self.assertContains(self.page, "don&#x27;t match")
        self.assertFalse(self.log_in(password=PASSWORD))
        self.assertContains(self.page, "Too many tries")
        self.assertTrue(self.log_in(password=PASSWORD, address=ELSEWHERE))

    def test_an_attackers_own_login_does_not_reset_the_address(self):
        for number in range(29):
            self.log_in(f"person{number}@college.edu")
        self.assertTrue(self.log_in(password=PASSWORD))
        self.log_in("person30@college.edu")
        self.assertFalse(self.log_in(password=PASSWORD))

    def test_the_right_password_starts_the_count_again(self):
        for _ in range(3):
            for _ in range(4):
                self.log_in()
            self.assertTrue(self.log_in(password=PASSWORD))

    def test_there_is_only_one_login_page(self):
        """/admin/login/ must not be a second door without a limit."""
        page = self.client.post("/admin/login/", {"username": self.admin.email, "password": PASSWORD})
        self.assertRedirects(page, "/login/?next=/admin/")
        self.assertNotIn("_auth_user_id", self.client.session)
        page = self.client.post("/login/", {"username": self.admin.email, "password": PASSWORD, "next": "/admin/"})
        self.assertRedirects(page, "/admin/")

    def test_a_logged_in_student_at_admin_is_refused_and_not_sent_in_circles(self):
        self.client.force_login(self.student)
        self.assertEqual(self.client.get("/admin/", follow=True).status_code, 403)

    def test_only_ten_new_accounts_an_hour_from_one_address(self):
        def sign_up(number, address=HOME):
            self.client.logout()
            data = {"email": f"new{number}@college.edu", "full_name": "New", "password1": PASSWORD, "password2": PASSWORD}
            self.client.post(reverse("signup"), data, REMOTE_ADDR=address)
            return User.objects.filter(email=data["email"]).exists()

        self.assertTrue(all(sign_up(number) for number in range(10)))
        self.assertFalse(sign_up(10))
        self.assertTrue(sign_up(11, ELSEWHERE))

    def test_emails_and_addresses_are_not_stored_in_the_counter(self):
        self.log_in()
        self.assertEqual(TryCount.objects.count(), 2)
        for row in TryCount.objects.all():
            self.assertRegex(row.key, r"^[0-9a-f]{64}$")


class ChatLimitTests(ClaimTestCase):
    def test_twenty_messages_a_minute(self):
        chat = actions.open_chat(self.claim(), self.staff)
        for number in range(20):
            self.post(self.other, "chat", chat.pk, data={"text": f"Hello {number}"})
        page = self.post(self.other, "chat", chat.pk, data={"text": "One too many"})
        self.assertContains(page, "very fast")
        self.assertContains(page, "One too many")  # what they typed isn't lost
        self.assertEqual(Message.objects.filter(sender=self.other).count(), 20)
        self.post(self.staff, "chat", chat.pk, data={"text": "Staff can still answer"})
        self.assertTrue(Message.objects.filter(text="Staff can still answer").exists())


class SameMomentTests(TransactionTestCase):
    def test_guessing_all_at_once_does_not_beat_the_limit(self):
        start, allowed = Barrier(12), []

        def guess():
            try:
                start.wait()
                allowed.append(count_try("login_account", "a@college.edu", HOME))
            finally:
                connection.close()

        threads = [Thread(target=guess) for _ in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual((allowed.count(True), allowed.count(False)), (5, 7))


class UploadSizeTests(ClaimTestCase):
    class NeverRead:
        def read(self, *args):
            raise AssertionError("The upload was read")

        readline = read

    def send(self, address, megabytes):
        return self.client.generic(
            "POST", address, b"x", content_type="multipart/form-data; boundary=x",
            CONTENT_LENGTH=str(int(megabytes * 1024 * 1024)), **{"wsgi.input": self.NeverRead()},
        )

    def test_huge_uploads_are_refused_before_reading_them(self):
        self.client.force_login(self.finder)
        for address, megabytes in (
            (reverse("item_create"), 17),
            (reverse("item_edit", args=[self.item.pk]), 5000),
            (reverse("item_claim", args=[self.item.pk]), 2),  # no photos here
        ):
            with self.subTest(address=address):
                self.assertEqual(self.send(address, megabytes).status_code, 413)
        self.client.logout()
        self.assertEqual(self.send(reverse("login"), 2).status_code, 413)
