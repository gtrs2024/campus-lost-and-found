from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.db import models, transaction
from django.urls import reverse
from django.utils import timezone


class Category(models.TextChoices):
    ELECTRONICS = "electronics", "Phones and electronics"
    BAGS = "bags", "Bags and wallets"
    KEYS = "keys", "Keys"
    CARDS = "cards", "ID and bank cards"
    CLOTHING = "clothing", "Clothing and umbrellas"
    BOOKS = "books", "Books and stationery"
    OTHER = "other", "Something else"


class ItemQuerySet(models.QuerySet):
    def visible(self):
        """Posts that haven't been removed or returned to their owner."""
        return self.filter(removed_at__isnull=True, returned_at__isnull=True)


class Item(models.Model):
    """
    Something a person found.

    Everything here may be shown to anyone with an account, except who the
    finder is. The secret part is kept away from it, in PrivateDetails.
    """

    # PROTECT: a person's posts can't vanish because their account was deleted.
    finder = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="items"
    )
    title = models.CharField(max_length=100)
    category = models.CharField(max_length=20, choices=Category.choices)
    caption = models.TextField(max_length=1000)
    location = models.CharField("where you found it", max_length=100)
    found_on = models.DateField("date you found it")
    created_at = models.DateTimeField(auto_now_add=True)

    # Removing a post hides it. The record stays, with who removed it and when.
    removed_at = models.DateTimeField(null=True, blank=True, editable=False)
    removed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        editable=False,
        related_name="removed_items",
    )

    # Set when staff have the item at the desk. With who claimed it and who
    # handed it over, this is the "chain of custody": who had it, and when.
    received_at = models.DateTimeField(null=True, blank=True, editable=False)
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        editable=False,
        related_name="+",
    )
    # Set when staff hand the item to its owner.
    returned_at = models.DateTimeField(null=True, blank=True, editable=False)

    kind = "found"  # the other kind is a LostItem, in the "lost" app

    objects = ItemQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("item_detail", args=[self.pk])

    @property
    def shown_at(self):
        """The feed is sorted by this. Editing a post doesn't change it."""
        return self.created_at

    @property
    def state(self):
        if self.is_removed:
            return "Removed"
        if self.returned_at:
            return "Returned to its owner"
        return "At the staff desk" if self.received_at else "Not handed in yet"

    @property
    def is_removed(self):
        return self.removed_at is not None

    @property
    def is_active(self):
        """Still up for claiming: not removed and not returned."""
        return self.removed_at is None and self.returned_at is None

    @property
    def is_locked(self):
        """
        While someone's claim is open, the post can't be edited or removed.

        Otherwise the finder could change the "right answer" halfway through.
        """
        return self.claims.open().exists()

    @property
    def cover(self):
        """The first photo, or None."""
        return next(iter(self.photos.all()), None)

    # --- Who may do what. Every page asks these questions, so the rules are
    # --- written once, here.

    def can_see_private(self, user):
        """Only the finder and desk staff. Admins are left out on purpose."""
        return user.pk == self.finder_id or user.is_desk_staff

    def can_view(self, user):
        if self.is_active or self.can_see_private(user):
            return True
        # People who claimed an item can still look at it once it's returned.
        return not self.is_removed and self.claims.filter(claimant=user).exists()

    def can_edit(self, user):
        # Once it's at the desk, the item has left the finder's hands.
        return (
            user.pk == self.finder_id
            and self.is_active
            and not self.is_locked
            and not self.received_at
        )

    def can_remove(self, user):
        if user.pk == self.finder_id:
            return self.can_edit(user)
        return user.is_desk_staff and self.is_active and not self.is_locked

    def can_handle_claims(self, user):
        """
        Staff only, and never on an item they posted or claimed themselves.

        Someone with a personal interest must not be the judge. This is
        "separation of duties".
        """
        return (
            user.is_desk_staff
            and user.pk != self.finder_id
            and not self.claims.filter(claimant=user).exists()
        )

    def remove(self, user):
        self.removed_at = timezone.now()
        self.removed_by = user
        self.save(update_fields=["removed_at", "removed_by"])


class PrivateDetails(models.Model):
    """
    The secret only the real owner should know.

    It has its own table so that code which lists or searches items never even
    loads it. Showing it has to be a deliberate extra step.
    """

    item = models.OneToOneField(Item, on_delete=models.CASCADE, related_name="private_details")
    text = models.TextField(max_length=1000)

    class Meta:
        verbose_name_plural = "private details"

    def __str__(self):
        # Never put the text here: Django prints this in logs and error pages.
        return f"Private details for item {self.item_id}"


def random_photo_name(photo, filename):
    """
    Ignore the name the person's computer gave the file.

    Names can be harmful ("../../settings.py") or private ("ravi_house.jpg").
    """
    return f"photos/{uuid4().hex}{Path(filename).suffix}"


class BasePhoto(models.Model):
    """What photos of found items and of lost items have in common."""

    image = models.ImageField(upload_to=random_photo_name)

    class Meta:
        abstract = True
        ordering = ["pk"]

    def delete(self, *args, **kwargs):
        """Delete the file too, once the database change is safely saved."""
        storage, name = self.image.storage, self.image.name
        result = super().delete(*args, **kwargs)
        transaction.on_commit(lambda: storage.delete(name))
        return result


class Photo(BasePhoto):
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="photos")

    def __str__(self):
        return f"Photo {self.pk} of item {self.item_id}"

    @property
    def address(self):
        return reverse("photo", args=[self.pk])
