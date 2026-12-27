from django.conf import settings
from django.db import models
from django.utils import timezone


class WriteOnceQuerySet(models.QuerySet):
    def update(self, **values):
        raise TypeError("This record can't be changed.")

    def delete(self):
        raise TypeError("This record can't be deleted.")


class WriteOnce(models.Model):
    """Something the site may add but never change or delete, because it is proof."""

    objects = WriteOnceQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise TypeError("This record can't be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise TypeError("This record can't be deleted.")


class TryCount(models.Model):
    """How often something was tried lately. Used by limits.py."""

    # A fingerprint, so this table doesn't become a list of emails and addresses.
    key = models.CharField(max_length=64, unique=True)
    count = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(default=timezone.now)
    blocked_until = models.DateTimeField(null=True)


class AuditEvent(WriteOnce):
    """
    One line in the activity record: who did what, and when.

    "fingerprint" is worked out from everything on this line AND the fingerprint
    of the line before it. So changing or removing an old line breaks the chain
    from there on. See audit.py.
    """

    at = models.DateTimeField(default=timezone.now, editable=False)
    action = models.CharField(max_length=30)
    # Who did it. Empty when we don't know, such as a login with an unknown email.
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    # Whose account or claim it was about.
    person = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    item = models.ForeignKey("items.Item", on_delete=models.PROTECT, null=True, related_name="+")
    lost_item = models.ForeignKey(
        "lost.LostItem", on_delete=models.PROTECT, null=True, related_name="+"
    )
    # A few words written by our own code. Never put anything secret here.
    detail = models.CharField(max_length=200, blank=True)
    address = models.CharField("internet address", max_length=45, blank=True)

    # For claims and chat messages: which one, and a fingerprint of what it said.
    about = models.CharField(max_length=40, blank=True)
    about_fingerprint = models.CharField(max_length=64, blank=True)

    previous = models.CharField(max_length=64, blank=True)
    fingerprint = models.CharField(max_length=64)

    class Meta:
        ordering = ["-pk"]

    def __str__(self):
        return f"Activity {self.pk}: {self.action}"
