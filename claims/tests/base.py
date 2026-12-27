"""Shared by all the claim tests. Adds a second staff member and claims."""

from datetime import timedelta

from django.utils import timezone

from accounts.models import Role, User
from claims import actions
from claims.models import Claim, ClaimBlock
from items.tests.base import ItemTestCase

ANSWER = "It has my initials, RK, near the handle"


class ClaimTestCase(ItemTestCase):
    """
    finder posted the item. other and rival want it. staff may decide.
    staff_finder is staff too, but posted "Blue pen", so may not decide on that.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.rival = User.objects.create_user("rival@college.edu", "Rival Person", None)
        cls.staff_finder = User.objects.create_user(
            "desk2@college.edu", "Second Desk", None, Role.STAFF
        )
        cls.pen = cls.make_item(cls.staff_finder, "Blue pen", secret="Chewed at the end")
        # Both are already at the desk, or no claim could be approved.
        for item in (cls.item, cls.pen):
            item.received_at, item.received_by = timezone.now(), cls.staff
            item.save()

    def claim(self, user=None, item=None, hours_ago=0, **extra):
        return Claim.objects.create(
            item=item or self.item,
            claimant=user or self.other,
            answer=ANSWER,
            last_seen="Library, Tuesday at 4 pm",
            created_at=timezone.now() - timedelta(hours=hours_ago),
            **extra,
        )

    def approved(self, user=None, item=None):
        claim = self.claim(user, item)
        actions.decide(claim, self.staff, True, "Good match")
        claim.refresh_from_db()
        return claim

    def send_claim(self, user, item):
        """Claim through the website. Returns True if it was accepted."""
        before = Claim.objects.count()
        self.response = self.post(
            user, "item_claim", item.pk, data={"answer": ANSWER, "last_seen": "Library"}
        )
        return Claim.objects.count() == before + 1

    def snapshot(self):
        """Everything a staff button could change, to prove that nothing did."""
        return (
            list(Claim.objects.order_by("pk").values_list("pk", "status", "decided_by", "finished_by")),
            ClaimBlock.objects.count(),
        )
