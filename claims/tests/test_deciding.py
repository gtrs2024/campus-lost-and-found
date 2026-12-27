"""Who may see and decide claims, and how."""

from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.models import User
from claims.models import Claim
from items.models import Item
from items.tests.base import SECRET

from .base import ANSWER, ClaimTestCase

STAFF_BUTTONS = ("claim_decide", "claim_cancel", "claim_hand_over", "claim_open_chat", "claim_block")


class WhoMaySeeTests(ClaimTestCase):
    def test_only_staff_see_claims(self):
        self.claim()
        for user, status in (
            (self.staff, 200), (self.other, 403), (self.finder, 403), (self.admin, 403),
        ):
            with self.subTest(user=str(user)):
                response = self.get(user, "review", self.item.pk)
                self.assertEqual(response.status_code, status)
                self.assertEqual(ANSWER in response.content.decode(), status == 200)

    def test_staff_cannot_judge_their_own_claim_or_find(self):
        """Separation of duties."""
        on_own_find = self.claim(self.other, self.pen)
        own_claim = self.claim(self.staff_finder, self.item)
        for claim in (on_own_find, own_claim):
            before = self.snapshot()
            with self.subTest(claim=claim.pk):
                self.assertEqual(self.get(self.staff_finder, "review", claim.item_id).status_code, 403)
                for button in STAFF_BUTTONS:
                    data = {"decision": "approve", "reason": "ok", "block": "yes", "code": "123456"}
                    self.assertEqual(self.post(self.staff_finder, button, claim.pk, data=data).status_code, 403)
                self.assertEqual(self.snapshot(), before)

    def test_staff_buttons_refuse_everyone_else(self):
        claim = self.claim()
        before = self.snapshot()
        for user in (self.other, self.rival, self.finder, self.admin):
            for button in STAFF_BUTTONS:
                with self.subTest(user=str(user), button=button):
                    data = {"decision": "approve", "reason": "ok", "block": "yes", "code": "123456"}
                    self.assertEqual(self.post(user, button, claim.pk, data=data).status_code, 403)
        self.assertEqual(self.snapshot(), before)

    def test_staff_buttons_do_nothing_when_only_opened(self):
        claim = self.claim()
        for button in STAFF_BUTTONS:
            with self.subTest(button=button):
                self.assertEqual(self.get(self.staff, button, claim.pk).status_code, 405)

    def test_reviewer_is_warned_when_the_claimant_is_staff(self):
        self.claim(self.staff_finder, self.item)
        self.assertContains(self.get(self.staff, "review", self.item.pk), "could have read the private details")

    def test_finder_knows_about_a_claim_but_not_whose(self):
        self.claim()
        response = self.get(self.finder, "item_detail", self.item.pk)
        self.assertContains(response, "Someone has claimed this item")
        self.assertNotContains(response, "Other Person")
        self.assertNotContains(response, ANSWER)

    def test_admin_cannot_delete_accounts_or_see_their_claims(self):
        self.claim()
        self.client.force_login(self.admin)
        one = reverse("admin:accounts_user_delete", args=[self.other.pk])
        many = reverse("admin:accounts_user_changelist")
        data = {"action": "delete_selected", "_selected_action": [self.other.pk], "post": "yes"}
        for response in (self.client.get(one), self.client.post(one, {"post": "yes"}), self.client.post(many, data)):
            self.assertNotIn("Claim ", response.content.decode())
            self.assertNotIn("Black umbrella", response.content.decode())
        self.assertTrue(User.objects.filter(pk=self.other.pk).exists())

    def test_claimants_never_load_the_secret_or_see_each_other(self):
        self.claim(self.rival)
        self.claim(self.other, status="rejected", reason="Not enough detail")
        for page, args in (("item_claim", [self.item.pk]), ("my_claims", []), ("item_detail", [self.item.pk])):
            with self.subTest(page=page), CaptureQueriesContext(connection) as queries:
                response = self.get(self.other, page, *args)
                self.assertNotContains(response, SECRET)
                self.assertNotContains(response, "Rival")
                self.assertFalse(any("privatedetails" in q["sql"] for q in queries))


class DecidingTests(ClaimTestCase):
    def decide(self, claim, decision, reason="Not enough detail"):
        response = self.post(
            self.staff, "claim_decide", claim.pk, data={"decision": decision, "reason": reason}
        )
        claim.refresh_from_db()
        return response

    def test_approving_and_rejecting_record_who_and_when(self):
        for user, decision, status in ((self.other, "reject", "rejected"), (self.rival, "approve", "approved")):
            with self.subTest(decision=decision):
                claim = self.claim(user)
                self.decide(claim, decision)
                self.assertEqual((claim.status, claim.decided_by), (status, self.staff))
                self.assertIsNotNone(claim.decided_at)
                self.assertContains(self.get(user, "my_claims"), "Not enough detail")

    def test_a_reason_is_required_and_cannot_give_away_the_secret(self):
        claim = self.claim()
        for reason in ("", f"No, the answer was: {SECRET}"):
            with self.subTest(reason=reason):
                self.decide(claim, "reject", reason)
                self.assertEqual(claim.status, "waiting")

    def test_only_one_claim_can_win(self):
        first, second = self.claim(self.other), self.claim(self.rival)
        self.decide(first, "approve")
        self.decide(second, "approve")
        self.assertEqual((first.status, second.status), ("approved", "waiting"))
        with self.assertRaises(IntegrityError), transaction.atomic():
            Claim.objects.filter(pk=second.pk).update(status="approved")

    def test_a_decision_cannot_be_changed_afterwards(self):
        claim = self.claim()
        self.decide(claim, "reject")
        self.decide(claim, "approve")
        self.assertEqual(claim.status, "rejected")

    def test_cancelling_lets_others_claim_again(self):
        claim = self.approved(self.rival)
        self.assertFalse(self.send_claim(self.other, self.item))
        self.post(self.staff, "claim_cancel", claim.pk)
        claim.refresh_from_db()
        self.assertEqual((claim.status, claim.finished_by), ("cancelled", self.staff))
        self.assertTrue(self.send_claim(self.other, self.item))

    def test_post_is_locked_while_a_claim_is_open(self):
        Item.objects.update(received_at=None)  # so only the claim can lock it
        self.item.refresh_from_db()
        claim = self.claim()
        for status in ("waiting", "approved"):
            Claim.objects.update(status=status)
            for user, page in ((self.finder, "item_edit"), (self.finder, "item_remove"), (self.staff, "item_remove")):
                with self.subTest(status=status, user=str(user), page=page):
                    response = self.post(user, page, self.item.pk, data=self.form_data())
                    self.assertEqual(response.status_code, 403)
        self.item.refresh_from_db()
        self.assertEqual((self.item.title, self.item.is_removed), ("Black umbrella", False))
        self.assertEqual(self.item.private_details.text, SECRET)

        Claim.objects.filter(pk=claim.pk).update(status="rejected")
        self.assertEqual(self.get(self.finder, "item_edit", self.item.pk).status_code, 200)

    def test_staff_desk_lists_items_with_claims(self):
        self.claim()
        self.claim(item=self.pen)
        response = self.get(self.staff_finder, "staff_desk")
        self.assertContains(response, "/staff/items/%d/" % self.item.pk)
        self.assertNotContains(response, "/staff/items/%d/" % self.pen.pk)
        self.assertContains(response, "another staff member must handle it")
