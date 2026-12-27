"""Making claims, and the limits that stop guessing."""

from datetime import timedelta
from threading import Barrier, Thread

from django.db import IntegrityError, connection, transaction
from django.test import TransactionTestCase
from django.utils import timezone

from accounts.models import Role, User
from claims import actions
from claims.models import Claim, ClaimBlock
from items.tests.base import ItemTestCase

from .base import ANSWER, ClaimTestCase


class ClaimingTests(ClaimTestCase):
    def test_claiming_an_item(self):
        self.assertTrue(self.send_claim(self.other, self.item))
        claim = Claim.objects.get()
        self.assertEqual((claim.claimant, claim.status, claim.answer), (self.other, "waiting", ANSWER))
        self.assertContains(self.get(self.other, "my_claims"), "Black umbrella")

    def test_both_answers_are_required(self):
        for empty in ("answer", "last_seen"):
            data = {"answer": ANSWER, "last_seen": "Library", empty: " "}
            with self.subTest(empty=empty):
                self.post(self.other, "item_claim", self.item.pk, data=data)
        self.assertEqual(Claim.objects.count(), 0)

    def test_nobody_can_claim_as_someone_else_or_approve_themselves(self):
        data = {"answer": ANSWER, "last_seen": "x", "claimant": self.rival.pk, "status": "approved"}
        self.post(self.other, "item_claim", self.item.pk, data=data)
        claim = Claim.objects.get()
        self.assertEqual((claim.claimant, claim.status), (self.other, "waiting"))

    def test_finder_cannot_claim_their_own_post(self):
        self.assertFalse(self.send_claim(self.finder, self.item))

    def test_removed_and_returned_items_cannot_be_claimed(self):
        self.item.remove(self.staff)
        self.assertFalse(self.send_claim(self.other, self.item))
        self.pen.returned_at = timezone.now()
        self.pen.save()
        self.assertFalse(self.send_claim(self.other, self.pen))

    def test_an_item_waiting_for_collection_cannot_be_claimed(self):
        self.approved(self.rival)
        self.assertFalse(self.send_claim(self.other, self.item))


class LimitTests(ClaimTestCase):
    def test_only_one_waiting_claim_per_item(self):
        self.assertTrue(self.send_claim(self.other, self.item))
        self.assertFalse(self.send_claim(self.other, self.item))
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.claim(self.other)  # the database refuses it too

    def test_three_in_a_row_then_a_three_hour_wait(self):
        for hours_ago in (2.9, 2, 1):
            self.assertTrue(self.send_claim(self.other, self.item))
            Claim.objects.filter(status="waiting").update(
                status="rejected", created_at=timezone.now() - timedelta(hours=hours_ago)
            )
        self.assertFalse(self.send_claim(self.other, self.item))
        self.assertContains(self.response, "3 claims in a row")

        # Someone else, or another item, isn't affected.
        self.assertTrue(self.send_claim(self.rival, self.item))
        self.assertTrue(self.send_claim(self.other, self.pen))

    def test_after_the_wait_the_next_three_open(self):
        for hours_ago in (5, 4, 3.01):
            self.claim(hours_ago=hours_ago, status="rejected")
        for number in range(3):
            with self.subTest(number=number):
                self.assertTrue(self.send_claim(self.other, self.item))
                Claim.objects.filter(status="waiting").update(status="rejected")
        self.assertFalse(self.send_claim(self.other, self.item))

    def test_spread_out_claims_do_not_count_as_in_a_row(self):
        for hours_ago in (72, 48, 24):
            self.claim(hours_ago=hours_ago, status="rejected")
        self.assertTrue(self.send_claim(self.other, self.item))

    def test_ten_a_day_across_all_items(self):
        items = [self.make_item(self.finder, f"Pen {n}") for n in range(11)]
        for item in items[:10]:
            self.assertTrue(self.send_claim(self.other, item))
        self.assertFalse(self.send_claim(self.other, items[10]))
        self.assertContains(self.response, "all 10 claims for today")

        # Yesterday's claims don't count.
        midnight = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
        Claim.objects.update(created_at=midnight - timedelta(minutes=1))
        self.assertTrue(self.send_claim(self.other, items[10]))

    def test_staff_can_stop_someone_from_claiming_an_item(self):
        claim = self.claim(status="rejected")
        self.post(self.staff, "claim_block", claim.pk, data={"block": "yes"})
        self.assertFalse(self.send_claim(self.other, self.item))
        self.assertTrue(self.send_claim(self.other, self.pen))
        self.post(self.staff, "claim_block", claim.pk, data={"block": "no"})
        self.assertEqual(ClaimBlock.objects.count(), 0)
        self.assertTrue(self.send_claim(self.other, self.item))


class SameMomentTests(TransactionTestCase):
    """Race conditions: several requests at exactly the same time."""

    def at_the_same_time(self, jobs):
        """Run the jobs together. Returns how many of them succeeded."""
        start, succeeded = Barrier(len(jobs)), []

        def run(job):
            try:
                start.wait()
                job()
                succeeded.append(job)
            except actions.ClaimError:
                pass
            finally:
                connection.close()

        threads = [Thread(target=run, args=[job]) for job in jobs]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        return len(succeeded)

    def person(self, name, role=Role.STUDENT):
        return User.objects.create_user(f"{name}@college.edu", name, None, role)

    def test_two_staff_approving_different_people_gives_one_winner(self):
        item = ItemTestCase.make_item(self.person("finder"), "Umbrella")
        item.received_at = timezone.now()  # it's at the desk
        item.save()
        jobs = []
        for number in range(4):
            staff = self.person(f"staff{number}", Role.STAFF)
            claim = Claim.objects.create(
                item=item, claimant=self.person(f"student{number}"), answer="x", last_seen="x"
            )
            jobs.append(lambda c=claim, s=staff: actions.decide(c, s, True, "ok"))
        self.assertEqual(self.at_the_same_time(jobs), 1)
        self.assertEqual(Claim.objects.filter(status="approved").count(), 1)

    def test_sending_many_claims_at_once_does_not_beat_the_daily_limit(self):
        finder, student = self.person("finder"), self.person("student")
        items = [ItemTestCase.make_item(finder, f"Item {n}") for n in range(13)]
        jobs = [lambda i=item: actions.make_claim(student, i, "x", "x") for item in items]
        self.assertEqual(self.at_the_same_time(jobs), 10)
        self.assertEqual(Claim.objects.count(), 10)
