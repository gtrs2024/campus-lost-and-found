"""Direct chats: private to two people, unless one of them asks for help."""

from datetime import timedelta
from threading import Barrier, Thread

from django.db import connection
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Role, User
from lost import actions
from lost.models import DirectChat, DirectMessage
from security.audit import find_tampering
from security.models import AuditEvent, TryCount

from .base import LostTestCase


class DirectChatTests(LostTestCase):
    def test_i_have_this_opens_one_chat_with_the_owner(self):
        for _ in range(2):
            page = self.post(self.finder, "lost_have_this", self.lost.pk)
        chat = DirectChat.objects.get()
        self.assertRedirects(page, reverse("direct_chat", args=[chat.pk]))
        self.assertEqual((chat.finder, chat.lost_item, chat.messages.count()), (self.finder, self.lost, 1))
        self.assertContains(self.get(self.owner, "feed"), "Chats (1 new)")
        self.assertContains(self.get(self.owner, "chat_list"), self.finder.full_name)

    def test_both_can_talk_and_see_only_names(self):
        chat = self.start_chat()
        self.say(self.owner, chat, "What is written inside?")
        self.say(self.finder, chat, "Meera, in pencil")
        for user, other in ((self.owner, self.finder), (self.finder, self.owner)):
            page = self.get(user, "direct_chat", chat.pk)
            self.assertContains(page, "Meera, in pencil")
            self.assertContains(page, other.full_name)
            self.assertNotContains(page, other.email)

    def test_nobody_else_can_read_or_write_or_press_a_button(self):
        """Not even Staff or Admin: this chat wasn't reported."""
        chat = self.start_chat()
        for user in (self.other, self.staff, self.admin):
            for page in ("direct_chat", "direct_archive", "direct_end", "direct_report", "direct_got_back"):
                with self.subTest(user=str(user), page=page):
                    data = {"text": "Hi", "reason": "x", "archive": "yes"}
                    self.assertEqual(self.post(user, page, chat.pk, data=data).status_code, 404)
            self.assertEqual(self.get(user, "direct_chat", chat.pk).status_code, 404)
            self.assertNotContains(self.get(user, "chat_list"), self.finder.full_name)
        self.assertEqual(self.get(self.staff, "report", chat.pk).status_code, 404)
        chat.refresh_from_db()
        self.assertEqual((chat.is_open, chat.reported_at, chat.messages.count()), (True, None, 1))

    def test_two_finders_do_not_know_about_each_other(self):
        first, second = self.start_chat(), self.start_chat(self.other)
        self.assertEqual(self.get(self.finder, "direct_chat", second.pk).status_code, 404)
        self.assertNotContains(self.get(self.finder, "lost_detail", self.lost.pk), self.other.full_name)
        self.assertNotContains(self.get(self.finder, "direct_chat", first.pk), self.other.full_name)

    def test_no_chat_about_your_own_or_a_closed_post(self):
        self.post(self.owner, "lost_have_this", self.lost.pk)
        self.post(self.owner, "lost_got_back", self.lost.pk)
        self.post(self.finder, "lost_have_this", self.lost.pk)
        self.assertEqual(DirectChat.objects.count(), 0)

    def test_got_it_back_closes_everything_and_records_who_returned_it(self):
        chat, wrong = self.start_chat(), self.start_chat(self.other)
        self.assertEqual(self.post(self.finder, "direct_got_back", chat.pk).status_code, 403)
        self.post(self.owner, "direct_got_back", chat.pk)
        self.lost.refresh_from_db()
        self.assertEqual((self.lost.state, self.lost.returned_by), ("Got it back", self.finder))
        self.assertEqual(AuditEvent.objects.get(action="lost_got_back").person, self.finder)
        for each, user in ((chat, self.finder), (wrong, self.other)):
            self.say(user, each, "Too late")
            self.assertEqual(self.get(user, "direct_chat", each.pk).status_code, 200)  # still readable
        self.assertFalse(DirectMessage.objects.filter(text="Too late").exists())
        self.assertNotIn("Casio calculator", self.titles(self.get(self.other, "feed")))
        self.assertNotContains(self.get(self.other, "lost_detail", self.lost.pk), self.finder.full_name)

    def test_five_new_chats_a_day(self):
        posts = [self.make_lost(self.owner, f"Thing {number}") for number in range(6)]
        for post in posts:
            self.post(self.finder, "lost_have_this", post.pk)
        self.assertEqual(DirectChat.objects.count(), 5)
        self.post(self.finder, "lost_have_this", posts[0].pk)  # an old chat still opens
        TryCount.objects.update(started_at=timezone.now() - timedelta(days=1, minutes=1))
        self.post(self.finder, "lost_have_this", posts[5].pk)
        self.assertEqual(DirectChat.objects.count(), 6)

    def test_twenty_messages_a_minute(self):
        chat = self.start_chat()
        for number in range(21):
            page = self.say(self.owner, chat, f"Hello {number}")
        self.assertContains(page, "very fast")
        self.assertEqual(DirectMessage.objects.filter(sender=self.owner).count(), 20)

    def test_messages_cannot_be_changed_or_deleted(self):
        self.start_chat()
        message = DirectMessage.objects.get()
        for attempt in (message.save, message.delete, DirectMessage.objects.all().delete, lambda: DirectMessage.objects.update(text="x")):
            with self.assertRaises(TypeError):
                attempt()

    def test_changing_a_message_in_the_database_shows(self):
        chat = self.start_chat()
        self.assertEqual(find_tampering([DirectMessage]), [])
        with connection.cursor() as database:
            database.execute("UPDATE lost_directmessage SET text = 'Pay me first'")
        message = chat.messages.get()
        self.assertEqual(find_tampering([DirectMessage]), [f"DirectMessage {message.pk} was changed without the website."])

    def test_html_in_messages_names_and_reports_is_shown_as_text(self):
        bad = "<script>alert(1)</script>"
        chat = self.start_chat()
        self.say(self.finder, chat, bad)
        User.objects.filter(pk=self.finder.pk).update(full_name=bad)
        self.post(self.owner, "direct_report", chat.pk, data={"reason": bad})
        for user, page, args in (
            (self.owner, "direct_chat", [chat.pk]), (self.owner, "chat_list", []),
            (self.staff, "report", [chat.pk]), (self.staff, "staff_desk", []),
        ):
            with self.subTest(page=page):
                self.assertNotContains(self.get(user, page, *args), "<script>alert")

    def test_ending_a_chat(self):
        chat = self.start_chat()
        self.post(self.finder, "direct_end", chat.pk)
        self.say(self.owner, chat, "Hello?")
        self.assertEqual(chat.messages.count(), 1)
        self.post(self.finder, "lost_have_this", self.lost.pk)  # doesn't reopen it
        chat.refresh_from_db()
        self.assertFalse(chat.is_open)


class ReportTests(LostTestCase):
    def setUp(self):
        self.chat = self.start_chat()
        self.say(self.finder, self.chat, "Pay me 500 first")

    def report(self, user=None):
        return self.post(user or self.owner, "direct_report", self.chat.pk, data={"reason": "Asked for money"})

    def test_a_report_closes_the_chat_and_lets_staff_read_it(self):
        self.report()
        self.say(self.finder, self.chat, "Wait")
        self.assertFalse(DirectMessage.objects.filter(text="Wait").exists())
        self.assertContains(self.get(self.staff, "staff_desk"), "Needs a look")
        self.assertContains(self.get(self.staff, "feed"), "Staff desk (1)")
        page = self.get(self.staff, "report", self.chat.pk)
        for shown in ("Pay me 500 first", "Asked for money", self.finder.email, self.owner.email):
            self.assertContains(page, shown)

    def test_only_staff_can_read_a_report(self):
        self.report()
        for user in (self.other, self.owner, self.finder, self.admin):
            self.assertEqual(self.get(user, "report", self.chat.pk).status_code, 403)

    def test_staff_cannot_write_in_a_reported_chat(self):
        self.report()
        self.assertEqual(self.say(self.staff, self.chat, "Hi").status_code, 404)

    def test_staff_cannot_judge_a_chat_they_are_part_of(self):
        self.chat = self.start_chat(self.staff)
        self.report()
        self.assertEqual(self.get(self.staff, "report", self.chat.pk).status_code, 404)
        self.assertEqual(self.post(self.staff, "report", self.chat.pk).status_code, 404)
        self.assertNotContains(self.get(self.staff, "staff_desk"), "Needs a look")
        self.assertEqual(self.get(self.staff2, "report", self.chat.pk).status_code, 200)

    def test_ending_the_chat_first_does_not_stop_a_report(self):
        self.post(self.finder, "direct_end", self.chat.pk)
        self.report()
        self.assertEqual(self.get(self.staff, "report", self.chat.pk).status_code, 200)

    def test_a_reason_is_needed_and_the_first_report_stays(self):
        self.post(self.owner, "direct_report", self.chat.pk, data={"reason": " "})
        self.assertEqual(self.get(self.staff, "report", self.chat.pk).status_code, 404)
        self.report()
        self.post(self.finder, "direct_report", self.chat.pk, data={"reason": "No, they did"})
        self.chat.refresh_from_db()
        self.assertEqual((self.chat.reported_by, self.chat.report_reason), (self.owner, "Asked for money"))

    def test_opening_and_handling_a_report_is_recorded(self):
        self.report()
        for _ in range(2):
            self.get(self.staff, "report", self.chat.pk)
        self.post(self.staff, "report", self.chat.pk)
        self.chat.refresh_from_db()
        self.assertEqual(self.chat.handled_by, self.staff)
        self.assertEqual(AuditEvent.objects.filter(action="report_opened", actor=self.staff).count(), 1)
        self.assertEqual(AuditEvent.objects.get(action="report_handled").actor, self.staff)
        self.assertNotContains(self.get(self.staff, "feed"), "Staff desk (1)")


class ActivityTests(LostTestCase):
    def test_staff_do_not_see_who_chats_with_whom(self):
        chat = self.start_chat()
        self.say(self.owner, chat, "Hello")
        self.post(self.finder, "direct_end", chat.pk)
        page = self.get(self.staff, "activity")
        for hidden in ("direct chat", "direct message", self.finder.full_name):
            self.assertNotContains(page, hidden)
        self.assertEqual(
            set(AuditEvent.objects.values_list("action", flat=True)) - {"logged_in"},
            {"direct_started", "direct_message", "direct_ended"},
        )

    def test_admin_does_not_see_lost_posts_and_staff_not_their_own(self):
        self.post(self.staff, "lost_create", data=self.lost_data(title="My own cap"))
        self.post(self.other, "lost_create", data=self.lost_data(title="Someones cap"))
        self.assertNotContains(self.get(self.admin, "activity"), "cap")
        page = self.get(self.staff, "activity")
        self.assertContains(page, "Someones cap")
        self.assertNotContains(page, "My own cap")

    def test_words_people_typed_are_not_in_the_record(self):
        chat = self.start_chat()
        self.say(self.owner, chat, "Secret words")
        self.post(self.owner, "direct_report", chat.pk, data={"reason": "Private reason"})
        everything = str(list(AuditEvent.objects.values()))
        for text in ("Secret words", "Private reason"):
            self.assertNotIn(text, everything)

    def test_moving_a_line_to_another_lost_post_shows(self):
        self.start_chat()
        other = self.make_lost(self.other, "Pen")
        for value in (other.pk, None):
            with connection.cursor() as database:
                database.execute("UPDATE security_auditevent SET lost_item_id = %s WHERE action = 'direct_started'", [value])
            self.assertIn("was changed", find_tampering([])[0])


class SameMomentTests(TransactionTestCase):
    def setUp(self):
        self.owner = User.objects.create_user("o@college.edu", "O", None)
        self.finder = User.objects.create_user("f@college.edu", "F", None, Role.STAFF)
        self.lost = LostTestCase.make_lost(self.owner)

    def together(self, *jobs):
        start = Barrier(len(jobs))

        def run(job):
            try:
                start.wait()
                job()
            except actions.LostError:
                pass
            finally:
                connection.close()

        threads = [Thread(target=run, args=[job]) for job in jobs]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)

    def test_pressing_the_button_many_times_makes_one_chat(self):
        self.together(*[lambda: actions.start_chat(self.lost, self.finder)] * 6)
        self.assertEqual((DirectChat.objects.count(), DirectMessage.objects.count()), (1, 1))

    def test_closing_while_someone_writes_leaves_no_open_chat(self):
        chat = actions.start_chat(self.lost, self.finder)
        other = User.objects.create_user("x@college.edu", "X", None)
        self.together(
            lambda: actions.got_it_back(self.lost, self.owner, chat),
            lambda: actions.start_chat(self.lost, other),
            lambda: actions.send_message(chat, self.finder, "Hi"),
            lambda: actions.send_message(chat, self.owner, "Hi"),
        )
        self.assertFalse(DirectChat.objects.filter(is_open=True).exists())
        self.assertEqual(find_tampering([DirectMessage]), [])
