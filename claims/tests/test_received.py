"""The handed-in check: no approval before the item is at the desk."""

from claims import actions
from claims.models import Claim
from items.models import Item
from security.models import AuditEvent

from .base import ClaimTestCase


class ReceivedTests(ClaimTestCase):
    def setUp(self):
        Item.objects.update(received_at=None, received_by=None)

    def receive(self, user, item=None, received="yes"):
        return self.post(user, "item_receive", (item or self.item).pk, data={"received": received})

    def fresh(self):
        return Item.objects.get(pk=self.item.pk)

    def test_claiming_is_allowed_but_approving_is_not(self):
        """The server refuses it, even if someone gets around the hidden button."""
        self.assertTrue(self.send_claim(self.other, self.item))
        claim = Claim.objects.get()
        self.assertNotContains(self.get(self.staff, "review", self.item.pk), 'value="approve"')
        data = {"decision": "approve", "reason": "Good match"}
        self.post(self.staff, "claim_decide", claim.pk, data=data)
        claim.refresh_from_db()
        self.assertEqual(claim.status, "waiting")

        self.receive(self.staff)
        self.assertContains(self.get(self.staff, "review", self.item.pk), 'value="approve"')
        self.post(self.staff, "claim_decide", claim.pk, data=data)
        claim.refresh_from_db()
        self.assertEqual(claim.status, "approved")

    def test_rejecting_does_not_need_the_item(self):
        actions.decide(self.claim(), self.staff, False, "No")
        self.assertEqual(Claim.objects.get().status, "rejected")

    def test_receiving_records_who_and_when(self):
        self.receive(self.staff)
        self.assertEqual(self.fresh().received_by, self.staff)
        self.assertIsNotNone(self.fresh().received_at)
        event = AuditEvent.objects.get(action="item_received")
        self.assertEqual((event.actor, event.item), (self.staff, self.item))

    def test_only_staff_and_never_for_their_own_item(self):
        for user in (self.other, self.finder, self.admin):
            self.assertEqual(self.receive(user).status_code, 403)
        self.assertEqual(self.receive(self.staff_finder, self.pen).status_code, 403)  # posted it
        self.claim(self.staff)
        self.assertEqual(self.receive(self.staff).status_code, 403)  # claimed it
        self.assertFalse(Item.objects.filter(received_at__isnull=False).exists())
        self.assertEqual(self.get(self.staff_finder, "item_receive", self.item.pk).status_code, 405)

    def test_a_mistake_can_be_undone_until_a_claim_is_approved(self):
        self.receive(self.staff)
        self.receive(self.staff, received="no")
        self.assertIsNone(self.fresh().received_at)
        self.receive(self.staff)
        actions.decide(self.claim(), self.staff, True, "Good match")
        self.receive(self.staff, received="no")
        self.assertIsNotNone(self.fresh().received_at)

    def test_the_finder_cannot_change_the_post_after_handing_it_in(self):
        self.assertEqual(self.get(self.finder, "item_edit", self.item.pk).status_code, 200)
        self.receive(self.staff)
        for page in ("item_edit", "item_remove"):
            self.assertEqual(self.post(self.finder, page, self.item.pk, data=self.form_data()).status_code, 403)
        self.assertEqual(self.get(self.staff, "item_remove", self.item.pk).status_code, 200)
        # Staff who posted something count as its finder, not as the desk.
        self.receive(self.staff, self.pen)
        self.assertEqual(self.get(self.staff_finder, "item_remove", self.pen.pk).status_code, 403)

    def test_everyone_sees_where_the_item_is(self):
        self.assertContains(self.get(self.other, "item_detail", self.item.pk), "Not handed in yet")
        self.assertContains(self.get(self.staff, "staff_desk"), "Black umbrella")
        self.receive(self.staff)
        self.assertContains(self.get(self.other, "feed"), "At the staff desk")
        self.assertContains(self.get(self.finder, "profile", show="found"), "At the staff desk")
        self.assertNotContains(self.get(self.staff, "staff_desk"), "Black umbrella")
