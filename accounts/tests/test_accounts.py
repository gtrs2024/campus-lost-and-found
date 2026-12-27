"""Sign-up, login, logout and password reset."""

import re
from datetime import datetime, timedelta
from unittest import mock

from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from accounts.models import Role, User

PASSWORD = "correct-Horse-battery-9"


@override_settings(ALLOWED_EMAIL_DOMAINS=["college.edu"])
class SignUpTests(TestCase):
    def sign_up(self, **changes):
        data = {
            "email": "ana@college.edu",
            "full_name": "Ana Example",
            "password1": PASSWORD,
            "password2": PASSWORD,
        }
        data.update(changes)
        return self.client.post(reverse("signup"), data)

    def test_new_account_is_a_logged_in_student(self):
        response = self.sign_up()
        self.assertRedirects(response, reverse("feed"))
        self.assertEqual(User.objects.get().role, Role.STUDENT)

    def test_password_is_stored_hashed_with_argon2(self):
        self.sign_up()
        stored = User.objects.get().password
        self.assertTrue(stored.startswith("argon2"))
        self.assertNotIn(PASSWORD, stored)

    def test_attacker_cannot_choose_their_own_role(self):
        self.sign_up(role="admin", is_staff="on", is_superuser="on")
        user = User.objects.get()
        self.assertEqual(user.role, Role.STUDENT)
        self.assertFalse(user.is_staff)

    def test_only_college_emails_are_accepted(self):
        for email in (
            "ana@gmail.com",
            "ana@evilcollege.edu",
            "ana@college.edu.evil.com",
            "ana@sub.college.edu",
        ):
            with self.subTest(email=email):
                response = self.sign_up(email=email)
                self.assertContains(response, "Use your college email")
        self.assertEqual(User.objects.count(), 0)

    def test_same_email_in_capitals_is_not_a_second_account(self):
        self.sign_up()
        self.client.logout()
        response = self.sign_up(email="ANA@College.EDU")
        self.assertContains(response, "This email can&#x27;t be used")
        self.assertEqual(User.objects.count(), 1)

    def test_weak_passwords_are_refused(self):
        for password in ("short1!", "password123", "9182736450918", "ana@college.edu"):
            with self.subTest(password=password):
                response = self.sign_up(password1=password, password2=password)
                self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.count(), 0)

    def test_name_cannot_inject_html(self):
        self.sign_up(full_name="<script>alert(1)</script>")
        response = self.client.get(reverse("profile"))
        self.assertNotContains(response, "<script>")
        self.assertContains(response, "&lt;script&gt;")


class LoginTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("ana@college.edu", "Ana Example", PASSWORD)

    def log_in(self, email="ana@college.edu", password=PASSWORD, **extra):
        return self.client.post(
            reverse("login"), {"username": email, "password": password, **extra}
        )

    def test_correct_password_logs_in(self):
        self.assertRedirects(self.log_in(), reverse("feed"))

    def test_capitals_in_email_do_not_matter(self):
        self.assertRedirects(self.log_in(email="ANA@college.edu"), reverse("feed"))

    def test_errors_do_not_reveal_who_has_an_account(self):
        blocked = User.objects.create_user("blocked@college.edu", "Blocked", PASSWORD)
        blocked.is_active = False
        blocked.save()
        errors = [
            self.log_in(password="wrong").context["form"].non_field_errors(),
            self.log_in(email="nobody@college.edu").context["form"].non_field_errors(),
            self.log_in(email="blocked@college.edu").context["form"].non_field_errors(),
        ]
        self.assertTrue(errors[0])
        self.assertEqual(errors[0], errors[1])
        self.assertEqual(errors[0], errors[2])

    def test_login_never_redirects_to_another_website(self):
        response = self.log_in(next="https://evil.example/")
        self.assertRedirects(response, reverse("feed"))

    def test_session_id_changes_at_login(self):
        """Stops "session fixation": reusing a session id planted before login."""
        session = self.client.session
        session["planted"] = True
        session.save()
        before = session.session_key
        self.log_in()
        self.assertNotEqual(self.client.session.session_key, before)

    def test_logout_only_works_from_our_button(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.assertEqual(self.client.get(reverse("profile")).status_code, 200)
        self.client.post(reverse("logout"))
        self.assertEqual(self.client.get(reverse("profile")).status_code, 302)

    def test_forms_without_csrf_token_are_refused(self):
        strict = Client(enforce_csrf_checks=True)
        for name in ("login", "signup", "logout", "password_reset"):
            with self.subTest(page=name):
                self.assertEqual(strict.post(reverse(name), {}).status_code, 403)


class PasswordResetTests(TestCase):
    NEW_PASSWORD = "another-Good-phrase-7"

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("ana@college.edu", "Ana Example", PASSWORD)

    def request_link(self):
        self.client.post(reverse("password_reset"), {"email": "ana@college.edu"})
        return re.search(r"https?://[^/]+(/\S+)", mail.outbox[-1].body).group(1)

    def use_link(self, link):
        page = self.client.get(link, follow=True)
        if not page.context["validlink"]:
            return False
        self.client.post(
            page.redirect_chain[-1][0],
            {"new_password1": self.NEW_PASSWORD, "new_password2": self.NEW_PASSWORD},
        )
        return True

    def test_known_and_unknown_emails_get_the_same_answer(self):
        known = self.client.post(
            reverse("password_reset"), {"email": "ana@college.edu"}, follow=True
        )
        unknown = self.client.post(
            reverse("password_reset"), {"email": "nobody@college.edu"}, follow=True
        )
        self.assertEqual(known.redirect_chain, unknown.redirect_chain)
        self.assertEqual(known.content, unknown.content)
        self.assertEqual(len(mail.outbox), 1)  # only the real account got an email

    def test_link_changes_the_password_and_works_once(self):
        link = self.request_link()
        self.assertTrue(self.use_link(link))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.NEW_PASSWORD))
        self.assertFalse(self.use_link(link))

    def test_link_expires_after_one_hour(self):
        link = self.request_link()
        for minutes, should_work in ((61, False), (59, True)):
            later = datetime.now() + timedelta(minutes=minutes)
            with self.subTest(minutes=minutes):
                with mock.patch.object(PasswordResetTokenGenerator, "_now", return_value=later):
                    self.assertEqual(self.use_link(link), should_work)
