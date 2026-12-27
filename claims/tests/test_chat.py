"""The chat between a claimant and the staff desk."""

from django.db import connection
from django.test.utils import CaptureQueriesContext

from claims import actions
from claims.chats import FIRST_MESSAGE
from claims.models import Chat, Message
from items.tests.base import SECRET

from .base import ANSWER, ClaimTestCase


class ChatTests(ClaimTestCase):
    def open_chat(self, user=None, item=None):
        claim = self.claim(user, item)
        return actions.open_chat(claim, self.staff)

    def say(self, user, chat, text):
        return self.post(user, "chat", chat.pk, data={"text": text})

    def test_only_staff_can_start_a_chat(self):
        claim = self.claim()
        for user in (self.other, self.finder, self.admin):
            self.assertEqual(self.post(user, "claim_open_chat", claim.pk).status_code, 403)
        self.assertEqual(Chat.objects.count(), 0)
        self.post(self.staff, "claim_open_chat", claim.pk)
        self.assertEqual(Chat.objects.get().claimant, self.other)

    def test_opening_a_chat_gives_nothing_away(self):
        self.claim(self.rival)
        chat = self.open_chat()
        self.assertEqual([m.text for m in chat.messages.all()], [FIRST_MESSAGE])
        page = self.get(self.other, "chat", chat.pk)
        self.assertContains(page, "Staff desk")
        for hidden in ("Staff Person", "Rival", SECRET):
            self.assertNotContains(page, hidden)

    def test_only_the_claimant_and_staff_can_read_or_write(self):
        chat = self.open_chat()
        self.say(self.other, chat, "My private message")
        self.claim(self.rival)
        self.claim(self.staff_finder)  # staff, but wants the item too
        for user, status in (
            (self.other, 200), (self.staff, 200), (self.rival, 404), (self.finder, 404),
            (self.admin, 404), (self.staff_finder, 404),
        ):
            with self.subTest(user=str(user)):
                self.assertEqual(self.get(user, "chat", chat.pk).status_code, status)
                self.assertEqual(self.get(user, "chat", chat.pk, part="messages").status_code, status)
                listed = "/chats/%d/" % chat.pk in self.get(user, "chat_list").content.decode()
                self.assertEqual(listed, status == 200)
                if status == 404:
                    self.assertEqual(self.say(user, chat, "Let me in").status_code, 404)
        self.assertFalse(Message.objects.filter(text="Let me in").exists())

    def test_both_sides_can_talk(self):
        chat = self.open_chat()
        self.say(self.other, chat, "It was my grandfather's")
        self.say(self.staff, chat, "What else was with it?")
        for user in (self.other, self.staff):
            page = self.get(user, "chat", chat.pk)
            self.assertContains(page, "It was my grandfather&#x27;s")
            self.assertContains(page, "What else was with it?")
        senders = list(Message.objects.values_list("sender", "from_staff"))
        self.assertEqual(senders, [(self.staff.pk, True), (self.other.pk, False), (self.staff.pk, True)])

    def test_messages_cannot_be_changed_or_deleted(self):
        self.open_chat()
        message = Message.objects.get()
        message.text = "Something else"
        for attempt in (
            message.save,
            message.delete,
            lambda: Message.objects.update(text="Something else"),
            Message.objects.all().delete,
        ):
            with self.assertRaises(TypeError):
                attempt()
        self.assertEqual(Message.objects.get().text, FIRST_MESSAGE)

    def test_staff_cannot_leak_the_secret_by_accident(self):
        chat = self.open_chat()
        response = self.say(self.staff, chat, f"Is this right: {SECRET}?")
        self.assertContains(response, "must not read it from you")
        self.say(self.other, chat, SECRET)  # the claimant may say it, of course
        self.assertEqual(Message.objects.filter(text__contains=SECRET).get().sender, self.other)

    def test_the_claimants_chat_never_loads_the_secret(self):
        chat = self.open_chat()
        with CaptureQueriesContext(connection) as queries:
            self.get(self.other, "chat", chat.pk)
            self.say(self.other, chat, "Hello")
        self.assertFalse(any("privatedetails" in q["sql"] for q in queries))

    def test_chat_closes_with_the_claim_but_stays_readable(self):
        chat = self.open_chat()
        claim = self.other.claims.get()
        actions.decide(claim, self.staff, False, "Not enough detail")
        for user in (self.other, self.staff):
            self.say(user, chat, "One more thing")
            self.assertContains(self.get(user, "chat", chat.pk), "This chat is closed")
        self.assertFalse(Message.objects.filter(text="One more thing").exists())

    def test_a_second_claim_continues_the_same_chat_when_staff_reopen_it(self):
        chat = self.open_chat()
        actions.decide(self.other.claims.get(), self.staff, False, "Not enough detail")
        second = self.claim()
        self.say(self.other, chat, "Hello?")  # still closed: only staff can reopen it
        self.assertFalse(Message.objects.filter(text="Hello?").exists())
        self.assertEqual(actions.open_chat(second, self.staff).pk, chat.pk)
        page = self.get(self.other, "chat", chat.pk)
        self.assertContains(page, ANSWER, count=2)  # the whole story, in one place
        self.assertContains(page, "Not enough detail")

    def test_no_chat_about_a_finished_claim(self):
        claim = self.claim(status="rejected")
        self.post(self.staff, "claim_open_chat", claim.pk)
        self.assertEqual(Chat.objects.count(), 0)

    def test_unread_marks(self):
        def new_for(user):
            return self.get(user, "feed").context.get("unread_chats")

        chat = self.open_chat()
        self.assertEqual((new_for(self.other), new_for(self.staff), new_for(self.rival)), (1, 0, 0))
        self.get(self.other, "chat", chat.pk)
        self.say(self.other, chat, "Hello")
        self.assertEqual((new_for(self.other), new_for(self.staff)), (0, 1))
        self.assertEqual((new_for(self.admin), new_for(self.finder)), (0, 0))

    def test_html_in_claims_and_messages_is_shown_as_text(self):
        bad = "<script>alert(1)</script>"
        chat = self.open_chat()
        self.say(self.other, chat, bad)
        self.other.claims.update(answer=bad, last_seen=bad)
        for user, page, args in (
            (self.staff, "chat", [chat.pk]), (self.other, "chat", [chat.pk]),
            (self.staff, "review", [self.item.pk]), (self.other, "my_claims", []),
        ):
            with self.subTest(page=page, user=str(user)):
                response = self.get(user, page, *args)
                self.assertNotContains(response, bad)
                self.assertContains(response, "&lt;script&gt;")
