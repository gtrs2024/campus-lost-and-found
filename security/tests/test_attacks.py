"""
Problems found by attacking the finished site in Phase 5.

Each one was real, then fixed. These tests make sure it stays fixed.
"""

import logging
from io import StringIO
from threading import Barrier, Thread
from unittest import mock

from django.core import mail
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from accounts.models import User
from claims.tests.base import ClaimTestCase
from items.forms import ItemForm
from items.models import Item, PrivateDetails
from security.models import AuditEvent

PASSWORD = "correct-Horse-battery-9"
HOME, ELSEWHERE = "10.0.0.1", "10.0.0.2"


def sign_up(client, email, address=HOME, password2=PASSWORD):
    data = {"email": email, "full_name": "New Person", "password1": PASSWORD, "password2": password2}
    return client.post(reverse("signup"), data, REMOTE_ADDR=address)


class BrokenRequestTests(TestCase):
    def test_a_nonsense_size_does_not_crash_the_site(self):
        for size in ("abc", "1e3", "-5", " "):
            for method in ("GET", "POST"):
                with self.subTest(size=size, method=method):
                    page = self.client.generic(method, reverse("login"), CONTENT_LENGTH=size)
                    self.assertEqual(page.status_code, 200)

    def test_a_crash_is_written_down_and_shows_nothing(self):
        self.client.raise_request_exception = False
        terminal = logging.getLogger("django.request").handlers[0]
        with mock.patch("accounts.views.render", side_effect=RuntimeError("the reason")):
            with mock.patch.object(terminal, "stream", StringIO()) as written:
                page = self.client.get(reverse("home"))
        self.assertNotContains(page, "the reason", status_code=500)
        self.assertIn("RuntimeError: the reason", written.getvalue())


class ContentSecurityPolicyTests(ClaimTestCase):
    def test_every_page_only_allows_our_own_scripts(self):
        pages = [self.client.get(reverse("login")), self.client.get("/nothing/")]
        pages += [self.get(self.finder, "feed"), self.get(self.admin, "admin:index")]
        for page in pages:
            policy = page["Content-Security-Policy"]
            self.assertIn("default-src 'none'", policy)
            self.assertIn("script-src 'self';", policy)
            self.assertNotIn("unsafe", policy)

    def test_our_pages_have_no_code_that_the_policy_would_block(self):
        for page in (
            self.client.get(reverse("login")), self.get(self.finder, "feed"),
            self.get(self.finder, "item_detail", self.item.pk), self.get(self.finder, "item_create"),
        ):
            self.assertNotRegex(page.content.decode(), r"<script(?![^>]* src=)|<style| style=| on\w+=")


@override_settings(ALLOWED_EMAIL_DOMAINS=["college.edu"])
class SignUpQuestionTests(TestCase):
    """The sign-up page has to say when an email is taken, but not without end."""

    @classmethod
    def setUpTestData(cls):
        User.objects.create_user("real@college.edu", "Real Person", PASSWORD)

    def test_ten_answers_an_hour_about_who_has_an_account(self):
        for _ in range(10):
            self.assertContains(sign_up(self.client, "real@college.edu", password2="x"), "can&#x27;t be used")
        for email in ("real@college.edu", "free@college.edu"):  # now the same answer for both
            page = sign_up(self.client, email, password2="x")
            self.assertContains(page, "Too many tries from this network")
            self.assertNotContains(page, "can&#x27;t be used")
        self.assertContains(sign_up(self.client, "real@college.edu", ELSEWHERE), "can&#x27;t be used")

    def test_ordinary_mistakes_do_not_count(self):
        for _ in range(15):
            sign_up(self.client, "new@college.edu", password2="a typing mistake")
        self.assertEqual(sign_up(self.client, "new@college.edu").status_code, 302)


@override_settings(ALLOWED_EMAIL_DOMAINS=["college.edu"])
class SameEmailSameMomentTests(TransactionTestCase):
    def test_one_gets_the_account_and_nobody_sees_a_crash(self):
        start, answers = Barrier(6), []

        def person():
            try:
                start.wait()
                answers.append(sign_up(Client(raise_request_exception=False), "twin@college.edu").status_code)
            finally:
                connection.close()

        threads = [Thread(target=person) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(answers), [200] * 5 + [302])
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(AuditEvent.objects.filter(action="account_created").count(), 1)


class FloodingTests(ClaimTestCase):
    def test_three_reset_emails_an_hour_per_person(self):
        for user in (self.staff, self.other):
            user.set_password(PASSWORD)
            user.save()
        pages = [self.client.post(reverse("password_reset"), {"email": self.staff.email}) for _ in range(6)]
        self.assertEqual(len(mail.outbox), 3)
        self.assertEqual({page.url for page in pages}, {reverse("password_reset_done")})  # no hint
        self.client.post(reverse("password_reset"), {"email": "\u017ftaff@college.edu"})  # an odd "s"
        self.client.post(reverse("password_reset"), {"email": "STAFF@college.edu"})
        self.assertEqual(len(mail.outbox), 3)  # the same person, written differently
        self.client.post(reverse("password_reset"), {"email": self.other.email})
        self.assertEqual(len(mail.outbox), 4)

    def test_ten_found_posts_a_day_but_staff_can_post_more(self):
        def posted(user):
            before = Item.objects.count()
            for _ in range(12):
                self.page = self.post(user, "item_create", data=self.form_data())
            return Item.objects.count() - before

        self.assertEqual(posted(self.other), 10)
        self.assertContains(self.page, "You can post 10 found items a day")
        self.assertContains(self.page, "Red scarf")  # what they typed isn't lost
        self.assertEqual(posted(self.staff), 12)


class PracticeSecretTests(ClaimTestCase):
    def test_no_practice_secret_is_printed_on_the_form(self):
        from items.management.commands import create_demo_items

        with open(create_demo_items.__file__, encoding="utf-8") as file:
            demo = file.read()
        example = ItemForm.base_fields["private_details"].help_text.split("“")[1].split("”")[0]
        for part in example.split(". "):
            self.assertNotIn(part.strip("."), demo)
        self.assertFalse(PrivateDetails.objects.filter(text__contains=example).exists())
