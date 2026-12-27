"""Who may open which page, and who may change roles."""

import os
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts import urls as account_urls
from accounts.models import Role, User
from claims import urls as claim_urls
from items import urls as item_urls
from lost import urls as lost_urls
from security import urls as security_urls

PASSWORD = "correct-Horse-battery-9"


class RoleTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.student = User.objects.create_user("student@college.edu", "Student", PASSWORD)
        cls.staff = User.objects.create_user("staff@college.edu", "Staff", PASSWORD, Role.STAFF)
        cls.admin = User.objects.create_user("admin@college.edu", "Admin", PASSWORD, Role.ADMIN)


class PageAccessTests(RoleTestCase):
    def status(self, user, page):
        self.client.logout()
        if user:
            self.client.force_login(user)
        return self.client.get(reverse(page)).status_code

    def test_each_role_opens_only_its_own_pages(self):
        # 200 = opens, 302 = sent to a login page, 403 = refused
        expected = {
            #                 visitor student staff admin
            "home":          (200,    302,    302,  302),  # logged in: on to the feed
            "feed":          (302,    200,    200,  200),
            "profile":       (302,    200,    200,  200),
            "staff_desk":    (302,    403,    200,  403),
            "activity":      (302,    403,    200,  200),
            "admin:index":   (302,    302,    302,  200),
            "admin:accounts_user_changelist": (302, 302, 302, 200),
        }
        people = (None, self.student, self.staff, self.admin)
        for page, statuses in expected.items():
            for person, status in zip(people, statuses):
                with self.subTest(page=page, person=str(person)):
                    self.assertEqual(self.status(person, page), status)

    def test_only_these_pages_are_public(self):
        """If someone adds a page and forgets to protect it, this test fails."""
        public = set()
        for pattern in (
            account_urls.urlpatterns + item_urls.urlpatterns + claim_urls.urlpatterns
            + lost_urls.urlpatterns + security_urls.urlpatterns
        ):
            # Fill any gaps in the address, such as /items/<pk>/, with "1".
            gaps = {name: "1" for name in pattern.pattern.converters}
            if self.client.get(reverse(pattern.name, kwargs=gaps)).status_code == 200:
                public.add(pattern.name)
        self.assertEqual(
            public,
            {
                "home",
                "login",
                "signup",
                "password_reset",
                "password_reset_done",
                "password_reset_confirm",
                "password_reset_complete",
            },
        )

    def test_losing_a_role_takes_effect_immediately(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("staff_desk")).status_code, 200)
        User.objects.filter(pk=self.staff.pk).update(role=Role.STUDENT)
        self.assertEqual(self.client.get(reverse("staff_desk")).status_code, 403)

    def test_blocking_someone_logs_them_out_immediately(self):
        self.client.force_login(self.student)
        User.objects.filter(pk=self.student.pk).update(is_active=False)
        self.assertEqual(self.client.get(reverse("profile")).status_code, 302)

    def test_menu_shows_staff_links_only_to_staff(self):
        for user in (self.student, self.admin):
            self.client.force_login(user)
            self.assertNotContains(self.client.get(reverse("feed")), "Staff desk")
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse("feed")), "Staff desk")


class ManagingUsersTests(RoleTestCase):
    def save_user(self, user, **changes):
        data = {"email": user.email, "full_name": user.full_name, "role": user.role, "is_active": "on"}
        data.update(changes)
        return self.client.post(reverse("admin:accounts_user_change", args=[user.pk]), data)

    def test_admin_can_change_someone_elses_role(self):
        self.client.force_login(self.admin)
        self.save_user(self.student, role="staff")
        self.student.refresh_from_db()
        self.assertEqual(self.student.role, Role.STAFF)

    def test_staff_cannot_change_roles(self):
        self.client.force_login(self.staff)
        self.save_user(self.staff, role="admin")
        self.staff.refresh_from_db()
        self.assertEqual(self.staff.role, Role.STAFF)

    def test_admin_cannot_demote_block_or_delete_themselves(self):
        self.client.force_login(self.admin)
        self.save_user(self.admin, role="student", is_active="")
        self.client.post(
            reverse("admin:accounts_user_delete", args=[self.admin.pk]), {"post": "yes"}
        )
        self.client.post(
            reverse("admin:accounts_user_changelist"),
            {"action": "delete_selected", "_selected_action": [self.admin.pk], "post": "yes"},
        )
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.role, Role.ADMIN)
        self.assertTrue(self.admin.is_active)

    def test_admin_can_add_a_staff_account(self):
        self.client.force_login(self.admin)
        self.client.post(
            reverse("admin:accounts_user_add"),
            {
                "email": "New.Desk@college.edu",
                "full_name": "New Desk",
                "role": "staff",
                "usable_password": "true",
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )
        self.assertEqual(User.objects.get(email="new.desk@college.edu").role, Role.STAFF)

    def test_admin_permissions_stop_at_managing_users(self):
        """Least privilege: an admin manages users and nothing else."""
        self.assertTrue(self.admin.has_perm("accounts.change_user"))
        self.assertFalse(self.admin.has_perm("items.view_item"))
        self.assertFalse(self.admin.has_module_perms("items"))
        for user in (self.student, self.staff):
            self.assertFalse(user.has_perm("accounts.change_user"))

    def test_database_refuses_unknown_roles(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.filter(pk=self.student.pk).update(role="boss")


class CommandTests(TestCase):
    def test_createsuperuser_makes_an_admin(self):
        with mock.patch.dict(os.environ, {"DJANGO_SUPERUSER_PASSWORD": PASSWORD}):
            call_command(
                "createsuperuser",
                interactive=False,
                email="boss@college.edu",
                full_name="Boss",
                stdout=StringIO(),
            )
        self.assertEqual(User.objects.get().role, Role.ADMIN)

    @override_settings(DEBUG=True, ALLOWED_EMAIL_DOMAINS=["college.edu"])
    def test_demo_users_cover_every_role(self):
        with mock.patch.dict(os.environ, {"DEMO_PASSWORD": PASSWORD}):
            call_command("create_demo_users", stdout=StringIO())
            call_command("create_demo_users", stdout=StringIO())  # safe to run twice
        self.assertEqual(set(User.objects.values_list("role", flat=True)), set(Role.values))
        self.assertEqual(User.objects.count(), 5)

    @override_settings(DEBUG=False)
    def test_demo_users_are_refused_on_a_real_site(self):
        with self.assertRaises(CommandError):
            call_command("create_demo_users", stdout=StringIO())
        self.assertEqual(User.objects.count(), 0)
