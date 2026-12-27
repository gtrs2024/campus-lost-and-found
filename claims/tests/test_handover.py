"""The one-time handover code."""

import re
from datetime import timedelta

from django.utils import timezone

from claims.models import HandoverCode
from items.models import Item

from .base import ClaimTestCase


class HandoverTests(ClaimTestCase):
    def get_code(self, claim, user=None):
        page = self.post(user or claim.claimant, "handover_code", claim.pk).content.decode()
        return re.search(r'class="code">(\d+)<', page).group(1)

    def hand_over(self, claim, code):
        self.client.force_login(self.staff)
        self.response = self.client.post(
            f"/staff/claims/{claim.pk}/hand-over/", {"code": code}, follow=True
        )
        claim.refresh_from_db()
        return claim.status == "returned"

    @staticmethod
    def wrong(code):
        return f"{(int(code) + 1) % 1_000_000:06d}"

    def test_the_right_code_returns_the_item(self):
        claim, loser = self.claim(self.other), self.claim(self.rival)
        self.post(self.staff, "claim_decide", claim.pk, data={"decision": "approve", "reason": "ok"})
        code = self.get_code(claim)
        self.assertRegex(code, r"^\d{6}$")
        self.assertTrue(self.hand_over(claim, code))
        self.assertEqual(claim.finished_by, self.staff)

        self.item.refresh_from_db()
        self.assertIsNotNone(self.item.returned_at)
        self.assertFalse(Item.objects.visible().filter(pk=self.item.pk).exists())
        loser.refresh_from_db()
        self.assertEqual(loser.status, "closed")
        self.assertNotContains(self.get(self.rival, "my_claims"), "Other Person")

    def test_a_code_works_only_once(self):
        claim = self.approved()
        code = self.get_code(claim)
        self.assertTrue(self.hand_over(claim, code))
        self.assertContains(self.response, "The code is right")
        self.assertEqual(HandoverCode.objects.count(), 0)
        self.hand_over(claim, code)
        self.assertNotContains(self.response, "The code is right")

    def test_the_code_is_stored_hashed_and_shown_once(self):
        claim = self.approved()
        code = self.get_code(claim)
        saved = HandoverCode.objects.get()
        self.assertTrue(saved.code_hash.startswith("argon2"))
        self.assertNotContains(self.get(self.other, "my_claims"), code)
        self.assertNotContains(self.get(self.staff, "review", self.item.pk), code)

    def test_five_wrong_tries_kill_the_code(self):
        claim = self.approved()
        code = self.get_code(claim)
        for left in (4, 3, 2, 1, 0):
            self.assertFalse(self.hand_over(claim, self.wrong(code)))
            self.assertContains(self.response, "last try" if left == 0 else f"{left} tr")
        self.assertFalse(self.hand_over(claim, code))
        self.assertTrue(self.hand_over(claim, self.get_code(claim)))  # a new code works

    def test_the_code_expires_after_15_minutes(self):
        claim = self.approved()
        code = self.get_code(claim)
        left = HandoverCode.objects.get().expires_at - timezone.now()
        self.assertAlmostEqual(left, timedelta(minutes=15), delta=timedelta(seconds=30))
        HandoverCode.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertFalse(self.hand_over(claim, code))

    def test_a_new_code_cancels_the_old_one(self):
        claim = self.approved()
        old, new = self.get_code(claim), self.get_code(claim)
        if old != new:  # one time in a million they are the same
            self.assertFalse(self.hand_over(claim, old))
        self.assertTrue(self.hand_over(claim, new))

    def test_only_the_claimant_can_get_a_code(self):
        claim = self.approved()
        for user in (self.rival, self.finder, self.staff, self.admin):
            with self.subTest(user=str(user)):
                self.assertEqual(self.post(user, "handover_code", claim.pk).status_code, 404)
        self.assertEqual(HandoverCode.objects.count(), 0)

    def test_a_claim_that_is_not_approved_has_no_code(self):
        claim = self.claim()
        self.post(self.other, "handover_code", claim.pk)
        self.assertEqual(HandoverCode.objects.count(), 0)

    def test_someone_elses_code_does_not_work(self):
        mine, theirs = self.approved(self.other), self.claim(self.rival, self.pen)
        self.post(self.staff, "claim_decide", theirs.pk, data={"decision": "approve", "reason": "ok"})
        my_code, their_code = self.get_code(mine), self.get_code(theirs)
        if my_code != their_code:
            self.assertFalse(self.hand_over(mine, their_code))

    def test_cancelling_the_approval_kills_the_code(self):
        claim = self.approved()
        code = self.get_code(claim)
        self.post(self.staff, "claim_cancel", claim.pk)
        self.assertFalse(self.hand_over(claim, code))
