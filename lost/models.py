"""
Things people have lost, and the direct chats about them.

These have their own tables, apart from found items. A mistake here can then
hardly ever show the private details of a found item.
"""

from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from items.models import BasePhoto, Category
from security.models import WriteOnce


def feed_starts():
    """Older posts than this are in the archive."""
    return timezone.now() - timedelta(days=settings.LOST_POST_DAYS)


class LostItemQuerySet(models.QuerySet):
    def active(self):
        """Not removed, and the owner is still looking for it."""
        return self.filter(removed_at__isnull=True, got_back_at__isnull=True)

    def in_feed(self):
        return self.active().filter(archived_at__isnull=True, posted_at__gte=feed_starts())

    def in_archive(self):
        return self.active().filter(Q(archived_at__isnull=False) | Q(posted_at__lt=feed_starts()))


class LostItem(models.Model):
    """Something a person lost. Everyone with an account can see it, but not whose it is."""

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="lost_items"
    )
    title = models.CharField(max_length=100)
    category = models.CharField(max_length=20, choices=Category.choices)
    caption = models.TextField(max_length=1000)
    location = models.CharField("where you last had it", max_length=100)
    lost_on = models.DateField("date you last had it")
    created_at = models.DateTimeField(auto_now_add=True)

    # When it was put in the feed. "Post again" changes this, editing doesn't.
    posted_at = models.DateTimeField(default=timezone.now, editable=False)
    archived_at = models.DateTimeField(null=True, blank=True, editable=False)

    got_back_at = models.DateTimeField(null=True, blank=True, editable=False)
    # Who gave it back. Empty if the owner found it themselves.
    returned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        editable=False,
        related_name="+",
    )
    # Removing a post hides it. The record stays, with who removed it and when.
    removed_at = models.DateTimeField(null=True, blank=True, editable=False)
    removed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        editable=False,
        related_name="+",
    )

    objects = LostItemQuerySet.as_manager()
    kind = "lost"  # the other kind is an Item, in the "items" app

    class Meta:
        ordering = ["-posted_at", "-pk"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("lost_detail", args=[self.pk])

    @property
    def shown_at(self):
        return self.posted_at

    @property
    def cover(self):
        """The first photo, or None."""
        return next(iter(self.photos.all()), None)

    @property
    def is_removed(self):
        return self.removed_at is not None

    @property
    def is_active(self):
        return self.removed_at is None and self.got_back_at is None

    @property
    def is_archived(self):
        return self.is_active and (self.archived_at is not None or self.posted_at < feed_starts())

    @property
    def state(self):
        if self.is_removed:
            return "Removed"
        if self.got_back_at:
            return "Got it back"
        return "In the archive" if self.is_archived else "Still looking"

    # --- Who may do what. Every page asks these questions, so the rules are
    # --- written once, here.

    def can_view(self, user):
        if self.is_active or user.pk == self.owner_id or user.is_desk_staff:
            return True
        # Whoever chatted about it can still look at it when the owner has it back.
        return not self.is_removed and self.chats.filter(finder=user).exists()

    def can_edit(self, user):
        return user.pk == self.owner_id and self.is_active

    def can_remove(self, user):
        return self.is_active and (user.pk == self.owner_id or user.is_desk_staff)


class LostPhoto(BasePhoto):
    lost_item = models.ForeignKey(LostItem, on_delete=models.CASCADE, related_name="photos")

    def __str__(self):
        return f"Photo {self.pk} of lost item {self.lost_item_id}"

    @property
    def address(self):
        return reverse("lost_photo", args=[self.pk])


class DirectChat(models.Model):
    """
    A private chat between the owner of a lost item and someone who has it.

    Only those two can read it. Staff can, but only after one of the two
    reported it. So private chats stay private, and help is there when needed.
    """

    lost_item = models.ForeignKey(LostItem, on_delete=models.PROTECT, related_name="chats")
    finder = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="direct_chats"
    )
    is_open = models.BooleanField(default=True)  # closed chats can still be read
    unread_by_owner = models.BooleanField(default=False)
    unread_by_finder = models.BooleanField(default=False)
    updated_at = models.DateTimeField(default=timezone.now)
    archived_by = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="+")

    reported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    reported_at = models.DateTimeField(null=True)
    report_reason = models.CharField(max_length=300, blank=True)
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    handled_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["lost_item", "finder"], name="one_direct_chat_per_person_per_post"
            )
        ]

    def __str__(self):
        return f"Direct chat {self.pk} about lost item {self.lost_item_id}"

    @property
    def address(self):
        return reverse("direct_chat", args=[self.pk])

    def side_of(self, user):
        """Is this user the "owner" here, the "finder", or nobody (None)?"""
        if user.pk == self.lost_item.owner_id:
            return "owner"
        return "finder" if user.pk == self.finder_id else None

    def can_read_report(self, user):
        """Staff only, only when reported, and never a chat they are part of."""
        return user.is_desk_staff and self.reported_at is not None and self.side_of(user) is None


class DirectMessage(WriteOnce):
    """One message. It is proof, so it can never be changed or deleted."""

    chat = models.ForeignKey(DirectChat, on_delete=models.PROTECT, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    text = models.TextField(max_length=1000)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    AUDITED = ("chat_id", "sender_id", "text", "created_at")

    class Meta:
        ordering = ["created_at", "pk"]

    def __str__(self):
        return f"Direct message {self.pk} in chat {self.chat_id}"
