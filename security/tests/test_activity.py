"""The activity record: complete, private, and honest."""

from io import StringIO
from threading import Barrier, Thread

from django.conf import settings
from django.core.management import CommandError, call_command
from django.db import connection, transaction
from django.test import TransactionTestCase
from django.urls import reverse

from accounts.models import Role, User
from claims import actions
from claims.models import Claim, Message
from claims.tests.base import ANSWER, ClaimTestCase
from items.models import Item
from items.tests.base import SECRET
from security.audit import find_tampering, record
from security.models import AuditEvent

PASSWORD = "correct-Horse-battery-9"


def sql(command, *values):
    """Someone changing the database directly, without the website."""
    with connection.cursor() as database:
        database.execute(command, values)


def actions_noted(**filters):
    return list(AuditEvent.objects.filter(**filters).exclude(action="logged_in").order_by("pk").values_list("action", flat=True))


class ActivityTestCase(ClaimTestCase):
    def whole_story(self):
        """Two people claim, staff chat with one, approve, and hand over."""
        for user in (self.other, self.rival):
            self.assertTrue(self.send_claim(user, self.item))
        claim = self.other.claims.get()
        self.get(self.staff, "review", self.item.pk)
        self.post(self.staff, "claim_open_chat", claim.pk)
        self.post(self.other, "chat", claim.item.chats.get().pk, data={"text": "My secret message"})
        self.post(self.staff, "claim_decide", claim.pk, data={"decision": "approve", "reason": "Good match"})
        page = self.post(self.other, "handover_code", claim.pk).content.decode()
        self.code = page.split('class="code">')[1][:6]
        wrong = f"{(int(self.code) + 1) % 1_000_000:06d}"
        for code in (wrong, self.code):
            self.post(self.staff, "claim_hand_over", claim.pk, data={"code": code})


class RecordingTests(ActivityTestCase):
    def test_the_whole_story_is_recorded(self):
        self.whole_story()
        self.assertEqual(actions_noted(item=self.item), [
            "claim_made", "claim_made", "private_opened", "message_sent", "chat_opened",
            "message_sent", "claim_approved", "code_made", "code_wrong", "claim_returned", "claim_closed",
        ])
        approved = AuditEvent.objects.get(action="claim_approved")
        self.assertEqual((approved.actor, approved.person), (self.staff, self.other))

    def test_posts_are_recorded(self):
        self.post(self.other, "item_create", data=self.form_data())
        item = Item.objects.first()
        self.post(self.other, "item_edit", item.pk, data=self.form_data(title="Scarf"))
        self.post(self.staff, "item_remove", item.pk)
        self.assertEqual(actions_noted(item=item), ["item_posted", "item_edited", "item_removed"])

    def test_staff_opening_private_details_is_recorded(self):
        for user in (self.finder, self.other, self.staff, self.staff):
            self.get(user, "item_detail", self.item.pk)
        # Not the finder's own look, and not twice within 10 minutes.
        self.assertEqual(AuditEvent.objects.get(action="private_opened").actor, self.staff)

    def test_what_admins_do_to_accounts_is_recorded(self):
        self.client.force_login(self.admin)
        change = reverse("admin:accounts_user_change", args=[self.other.pk])
        data = {"email": self.other.email, "full_name": self.other.full_name, "role": "staff", "is_active": "on"}
        self.client.post(change, data)
        self.client.post(change, {**data, "is_active": ""})
        self.client.post(
            reverse("admin:auth_user_password_change", args=[self.other.pk]),
            {"usable_password": "true", "password1": PASSWORD, "password2": PASSWORD},
        )
        self.assertEqual(actions_noted(person=self.other), ["role_changed", "account_blocked", "password_set"])
        event = AuditEvent.objects.get(action="role_changed")
        self.assertEqual((event.actor, event.detail), (self.admin, "Student to Staff"))

    def test_logins_are_recorded(self):
        self.other.set_password(PASSWORD)
        self.other.save()
        for password in ("wrong", PASSWORD):
            self.client.post(reverse("login"), {"username": self.other.email, "password": password}, REMOTE_ADDR="10.0.0.7")
        events = AuditEvent.objects.filter(person=self.other).order_by("pk").values_list("action", "address")
        self.assertEqual(list(events), [("login_failed", "10.0.0.7"), ("logged_in", "10.0.0.7")])

    def test_an_attacker_cannot_flood_the_record(self):
        for _ in range(50):
            self.client.post(reverse("login"), {"username": self.other.email, "password": "wrong"})
        self.assertEqual(AuditEvent.objects.count(), 6)  # 5 wrong passwords, 1 "has to wait"

    def test_something_that_failed_is_not_recorded_as_done(self):
        claim = self.approved()
        before = AuditEvent.objects.count()
        with self.assertRaises(actions.ClaimError):
            actions.decide(claim, self.staff, False, "Changed my mind")
        self.assertEqual(AuditEvent.objects.count(), before)

    def test_no_secrets_are_recorded(self):
        self.client.post(reverse("login"), {"username": "my-Secret-pass-1", "password": "typed-In-the-wrong-box-2"})
        self.whole_story()
        self.assertTrue(AuditEvent.objects.filter(action="login_failed").exists())
        everything = str(list(AuditEvent.objects.values())).lower()  # the site makes emails lowercase
        for secret in (SECRET, ANSWER, "My secret message", self.code, "my-Secret-pass-1", "typed-In-the-wrong-box-2"):
            self.assertNotIn(secret.lower(), everything)


class WhoMaySeeTests(ActivityTestCase):
    def page(self, user):
        return self.get(user, "activity")

    def test_students_cannot_open_it(self):
        self.assertEqual(self.page(self.other).status_code, 403)

    def test_admin_sees_accounts_and_staff_see_the_desk(self):
        """Least privilege: nobody sees both."""
        self.whole_story()
        admin, staff = self.page(self.admin), self.page(self.staff)
        self.assertContains(admin, "Logged in")
        self.assertContains(staff, "Approved a claim")
        for hidden in ("Black umbrella", "claim", "handover"):
            self.assertNotContains(admin, hidden + "</")
            self.assertNotIn(hidden, admin.content.decode().split("<tbody>")[1])
        self.assertNotContains(staff, "Logged in")

    def test_staff_do_not_see_items_they_posted_or_claimed(self):
        self.send_claim(self.other, self.pen)  # posted by staff_finder
        self.send_claim(self.staff_finder, self.item)
        page = self.page(self.staff_finder)
        self.assertNotContains(page, "Blue pen")
        self.assertNotContains(page, "Black umbrella")
        self.assertContains(self.page(self.staff), "Blue pen")


class TamperingTests(ActivityTestCase):
    def setUp(self):
        self.whole_story()

    def problems(self):
        return find_tampering([Claim, Message])

    def test_an_honest_record_has_no_problems(self):
        self.assertEqual(self.problems(), [])
        out = StringIO()
        call_command("check_activity", stdout=out)
        self.assertIn("Nothing was changed", out.getvalue())

    def test_changing_a_line_shows(self):
        line = AuditEvent.objects.get(action="claim_approved")
        sql("UPDATE security_auditevent SET actor_id = %s WHERE id = %s", self.staff_finder.pk, line.pk)
        self.assertEqual(self.problems(), [f"Activity {line.pk} was changed."])
        with self.assertRaisesMessage(CommandError, "was changed"):
            call_command("check_activity")

    def test_removing_a_line_shows(self):
        line = AuditEvent.objects.get(action="private_opened")
        sql("DELETE FROM security_auditevent WHERE id = %s", line.pk)
        self.assertIn("A line is missing", self.problems()[0])

    def test_changing_or_removing_a_chat_message_shows(self):
        first, last = Message.objects.all()
        sql("UPDATE claims_message SET text = 'I never said that' WHERE id = %s", last.pk)
        self.assertEqual(self.problems(), [f"Message {last.pk} was changed without the website."])
        sql("DELETE FROM claims_message WHERE id = %s", first.pk)
        self.assertIn(f"Message {first.pk} was deleted.", self.problems())

    def test_changing_a_claim_shows(self):
        claim = self.rival.claims.get()
        sql("UPDATE claims_claim SET answer = 'The right answer' WHERE id = %s", claim.pk)
        self.assertEqual(self.problems(), [f"Claim {claim.pk} was changed without the website."])

    def test_adding_a_message_without_the_website_shows(self):
        chat = self.item.chats.get()
        sql(
            "INSERT INTO claims_message (chat_id, sender_id, from_staff, text, created_at) VALUES (%s, %s, false, 'Fake', now())",
            chat.pk, self.other.pk,
        )
        self.assertIn("was added without the website", self.problems()[0])

    def test_the_site_cannot_change_or_delete_a_line(self):
        line = AuditEvent.objects.first()
        for attempt in (line.save, line.delete, lambda: AuditEvent.objects.update(detail="x"), AuditEvent.objects.all().delete):
            with self.assertRaises(TypeError):
                attempt()


class SameMomentTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user("a@college.edu", "A", None, Role.STAFF)

    def together(self, *jobs):
        start = Barrier(len(jobs))

        def run(job):
            try:
                start.wait()
                job()
            finally:
                connection.close()

        threads = [Thread(target=run, args=[job]) for job in jobs]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)

    def test_many_lines_at_once_still_make_one_chain(self):
        self.together(*[lambda: record("logged_in", actor=self.user)] * 8)
        self.assertEqual(AuditEvent.objects.count(), 8)
        self.assertEqual(find_tampering([]), [])

    def test_recording_does_not_wait_for_a_claim_in_progress(self):
        """If it did, two people could end up waiting for each other forever."""
        item = ClaimTestCase.make_item(self.user, "Umbrella")
        other = User.objects.create_user("b@college.edu", "B", None)
        with transaction.atomic():
            actions.make_claim(other, item, "x", "x")
            transaction.set_rollback(True)
        with transaction.atomic():
            Item.objects.select_for_update(no_key=True).get(pk=item.pk)  # as actions.py does
            self.together(lambda: record("private_opened", actor=self.user, item=item))
            self.assertEqual(AuditEvent.objects.filter(action="private_opened").count(), 1)

    def test_every_lock_on_an_item_is_the_kind_that_lets_others_record(self):
        for file in ("claims/actions.py", "items/views.py"):
            code = (settings.BASE_DIR / file).read_text()
            self.assertEqual(code.count("Item.objects.select_for_update()"), 0, file)
