from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from security.models import WriteOnce


class Status(models.TextChoices):
    WAITING = "waiting", "Waiting"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    RETURNED = "returned", "Returned"
    CANCELLED = "cancelled", "Cancelled"  # approved, but nobody collected it
    CLOSED = "closed", "Closed"  # the item went to someone else


OPEN = [Status.WAITING, Status.APPROVED]


class ClaimQuerySet(models.QuerySet):
    def open(self):
        return self.filter(status__in=OPEN)


class Claim(models.Model):
    """
    One person saying "this item is mine", and what happened next.

    Claims are never deleted. They are the record of who claimed an item, who
    decided, and when.
    """

    item = models.ForeignKey("items.Item", on_delete=models.PROTECT, related_name="claims")
    claimant = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="claims"
    )
    answer = models.TextField(max_length=1000)
    last_seen = models.TextField(max_length=300)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.WAITING)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    # Approved or rejected
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    decided_at = models.DateTimeField(null=True)
    reason = models.CharField(max_length=300, blank=True)

    # Returned, cancelled or closed
    finished_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    finished_at = models.DateTimeField(null=True)

    # The claimant hasn't opened My claims since staff decided something.
    unseen = models.BooleanField(default=False)

    objects = ClaimQuerySet.as_manager()

    # The activity record keeps a fingerprint of these (see security/audit.py).
    AUDITED = (
        "item_id", "claimant_id", "answer", "last_seen", "created_at", "status",
        "decided_by_id", "decided_at", "reason", "finished_by_id", "finished_at",
    )

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            # Even if two staff approve at the same moment, or our code has a
            # mistake, the database accepts only one winner per item.
            models.UniqueConstraint(
                fields=["item"],
                condition=Q(status__in=[Status.APPROVED, Status.RETURNED]),
                name="one_winner_per_item",
            ),
            models.UniqueConstraint(
                fields=["item", "claimant"],
                condition=Q(status__in=OPEN),
                name="one_open_claim_per_person_per_item",
            ),
        ]

    def __str__(self):
        # Never put the answer here: Django prints this in logs.
        return f"Claim {self.pk} on item {self.item_id}"

    @property
    def is_open(self):
        return self.status in OPEN


class ClaimBlock(models.Model):
    """Staff stopped this person from claiming this item, because of guessing."""

    item = models.ForeignKey("items.Item", on_delete=models.CASCADE, related_name="claim_blocks")
    person = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="claim_blocks"
    )
    blocked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["item", "person"], name="one_block_per_person_per_item")
        ]


class HandoverCode(models.Model):
    """
    The one-time code for an approved claim.

    Only a hash is stored, like a password. So nobody can look the code up,
    not even someone reading the database.
    """

    claim = models.OneToOneField(Claim, on_delete=models.CASCADE, related_name="handover_code")
    code_hash = models.CharField(max_length=200)
    expires_at = models.DateTimeField()
    wrong_tries = models.PositiveSmallIntegerField(default=0)

    def __str__(self):
        return f"Handover code for claim {self.claim_id}"

    @property
    def works(self):
        return (
            timezone.now() < self.expires_at
            and self.wrong_tries < settings.HANDOVER_CODE_WRONG_TRIES
        )


class Chat(models.Model):
    """
    A private chat between one claimant and the staff desk, about one item.

    Only staff can open one. All of that person's claims on the item share it.
    """

    item = models.ForeignKey("items.Item", on_delete=models.PROTECT, related_name="chats")
    claimant = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="chats"
    )
    is_open = models.BooleanField(default=True)  # closed chats can still be read
    unread_by_claimant = models.BooleanField(default=False)
    unread_by_staff = models.BooleanField(default=False)
    updated_at = models.DateTimeField(default=timezone.now)
    # Archiving only tidies this person's own list. Nothing is deleted.
    archived_by = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="+")

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(fields=["item", "claimant"], name="one_chat_per_person_per_item")
        ]

    def __str__(self):
        return f"Chat {self.pk} about item {self.item_id}"

    @property
    def address(self):
        return reverse("chat", args=[self.pk])

    def side_of(self, user):
        """Is this user the "claimant" here, "staff", or nobody (None)?"""
        if user.pk == self.claimant_id:
            return "claimant"
        if self.item.can_handle_claims(user):
            return "staff"
        return None


class Message(WriteOnce):
    """One chat message. It is proof, so it can never be changed or deleted."""

    chat = models.ForeignKey(Chat, on_delete=models.PROTECT, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    from_staff = models.BooleanField()
    text = models.TextField(max_length=1000)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    AUDITED = ("chat_id", "sender_id", "from_staff", "text", "created_at")

    class Meta:
        ordering = ["created_at", "pk"]

    def __str__(self):
        return f"Message {self.pk} in chat {self.chat_id}"
