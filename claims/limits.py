"""When someone may claim an item, and when they have to wait."""

from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from django.utils.formats import date_format

from .models import Status


def wait_until(user, item):
    """
    After 3 tries in a row on one item, return when the next 3 open.

    Tries count as "in a row" when there are less than 3 hours between them.
    Returns None if there is no need to wait.
    """
    wait = timedelta(hours=settings.CLAIM_WAIT_HOURS)
    in_a_row, last = 0, None
    for when in user.claims.filter(item=item).order_by("created_at").values_list("created_at", flat=True):
        if last is not None and when - last >= wait:
            in_a_row = 0
        in_a_row += 1
        last = when
    if in_a_row >= settings.CLAIMS_IN_A_ROW and timezone.now() < last + wait:
        return last + wait
    return None


def claims_today(user):
    midnight = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    return user.claims.filter(created_at__gte=midnight).count()


def why_not(user, item):
    """The reason this person can't claim this item now, or None if they can."""
    if user.pk == item.finder_id:
        return "You posted this item, so you can't claim it."
    if not item.is_active:
        return "This item is no longer available."
    if item.claims.filter(claimant=user).open().exists():
        return "You already have a claim on this item. Look under My claims to see how it's going."
    if item.claims.filter(status=Status.APPROVED).exists():
        return "This item is waiting to be collected, so it can't be claimed right now."
    if item.claim_blocks.filter(person=user).exists():
        return "You can't claim this item online any more. If it's yours, visit the staff desk."
    if claims_today(user) >= settings.CLAIMS_PER_DAY:
        return f"You've used all {settings.CLAIMS_PER_DAY} claims for today. You can claim again tomorrow."
    until = wait_until(user, item)
    if until:
        when = date_format(timezone.localtime(until), "j F, H:i")
        return (
            f"You've made {settings.CLAIMS_IN_A_ROW} claims in a row on this item. "
            f"You can try again on {when}."
        )
    return None
