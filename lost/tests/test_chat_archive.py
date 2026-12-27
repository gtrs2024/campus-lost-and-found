"""Archiving chats of both kinds, and the numbers in the menu."""

from claims import actions as claim_actions
from claims.models import Claim
from items.models import Item

from .base import LostTestCase


class ChatArchiveTests(LostTestCase):
    def setUp(self):
        claim = Claim.objects.create(item=self.item, claimant=self.other, answer="x", last_seen="y")
        self.desk = claim_actions.open_chat(claim, self.staff)
        self.direct = self.start_chat()

    def listed(self, user, page="chat_list"):
        return [chat.address for chat in self.get(user, page).context["chats"]]

    def test_archiving_tidies_only_your_own_list(self):
        for page, chat, me, them in (
            ("chat_archive", self.desk, self.other, self.staff),
            ("direct_archive", self.direct, self.owner, self.finder),
        ):
            with self.subTest(page=page):
                self.post(me, page, chat.pk, data={"archive": "yes"})
                self.assertNotIn(chat.address, self.listed(me))
                self.assertIn(chat.address, self.listed(me, "archived_chats"))
                self.assertIn(chat.address, self.listed(them))
                self.assertEqual(self.get(me, "chat" if chat is self.desk else "direct_chat", chat.pk).status_code, 200)
                self.assertEqual(chat.messages.count(), 1)  # nothing was deleted
                self.post(me, page, chat.pk, data={"archive": "no"})
                self.assertIn(chat.address, self.listed(me))

    def test_one_staff_member_archiving_does_not_hide_it_from_another(self):
        self.post(self.staff, "chat_archive", self.desk.pk, data={"archive": "yes"})
        self.assertNotIn(self.desk.address, self.listed(self.staff))
        self.assertIn(self.desk.address, self.listed(self.staff2))

    def test_a_new_message_brings_the_chat_back(self):
        self.post(self.other, "chat_archive", self.desk.pk, data={"archive": "yes"})
        self.post(self.owner, "direct_archive", self.direct.pk, data={"archive": "yes"})
        self.post(self.staff, "chat", self.desk.pk, data={"text": "One more question"})
        self.say(self.finder, self.direct, "Are you there?")
        self.assertIn(self.desk.address, self.listed(self.other))
        self.assertIn(self.direct.address, self.listed(self.owner))

    def test_nobody_can_archive_someone_elses_chat(self):
        for page, chat in (("chat_archive", self.desk), ("direct_archive", self.direct)):
            self.assertEqual(self.post(self.admin, page, chat.pk, data={"archive": "yes"}).status_code, 404)
            self.assertEqual(chat.archived_by.count(), 0)


class MenuNumberTests(LostTestCase):
    def claim(self, user):
        return Claim.objects.create(item=self.item, claimant=user, answer="Secret answer", last_seen="y")

    def test_a_decision_shows_until_my_claims_is_opened(self):
        Item.objects.update(received_at="2026-01-01T00:00Z")
        claim = self.claim(self.other)
        self.assertNotContains(self.get(self.other, "feed"), "My claims (")
        claim_actions.decide(claim, self.staff, True, "Good match")
        page = self.get(self.other, "feed")
        self.assertContains(page, "My claims (1 new)")
        self.assertNotContains(page, "Good match")
        self.assertNotContains(self.get(self.owner, "feed"), "My claims (")
        self.assertContains(self.get(self.other, "my_claims"), ">New<")
        self.assertNotContains(self.get(self.other, "feed"), "My claims (")
        claim_actions.cancel_approval(claim, self.staff)
        self.assertContains(self.get(self.other, "feed"), "My claims (1 new)")

    def test_staff_see_how_many_items_wait_for_them(self):
        self.claim(self.other)
        self.claim(self.owner)  # the same item, so it counts once
        self.assertContains(self.get(self.staff, "feed"), "Staff desk (1)")
        for user in (self.other, self.admin, self.finder):
            self.assertNotContains(self.get(user, "feed"), "Staff desk")

    def test_staff_do_not_get_a_number_for_their_own_items(self):
        for change in ({"finder": self.staff}, {}):
            Item.objects.filter(pk=self.item.pk).update(**change or {"finder": self.finder})
            Claim.objects.all().delete()
            self.claim(self.other if change else self.staff)
            self.assertNotContains(self.get(self.staff, "feed"), "Staff desk (")

    def test_numbers_are_not_made_for_visitors(self):
        self.assertNotContains(self.client.get("/"), "My claims")
