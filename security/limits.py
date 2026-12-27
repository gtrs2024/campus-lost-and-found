"""
Rate limiting: "you've tried too often, wait a bit".

The numbers are in LIMITS in config/settings.py.
"""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import TryCount


def address_of(request):
    """
    The internet address this request came from.

    We ignore headers like X-Forwarded-For on purpose. Anyone can write anything
    in them, so an attacker could look like a new person on every try.
    """
    return request.META.get("REMOTE_ADDR", "") if request else ""


def _key(kind, who):
    text = "|".join([kind, *map(str, who)])
    return salted_hmac("limits", text, algorithm="sha256").hexdigest()


def count_try(kind, *who):
    """
    Count one try. Returns False if this person has to wait.

    We count BEFORE checking a password. If we counted afterwards, someone could
    send 100 guesses at the same instant and have them all checked.
    """
    most, minutes = settings.LIMITS[kind]
    period = timedelta(minutes=minutes)
    now = timezone.now()
    TryCount.objects.filter(started_at__lt=now - timedelta(days=1)).delete()  # tidy up

    with transaction.atomic():
        key = _key(kind, who)
        TryCount.objects.get_or_create(key=key)
        tries = TryCount.objects.select_for_update().get(key=key)  # one at a time
        if tries.blocked_until and now < tries.blocked_until:
            return False
        if tries.blocked_until or now - tries.started_at >= period:
            tries.count, tries.started_at, tries.blocked_until = 0, now, None
        tries.count += 1
        if tries.count >= most:
            tries.blocked_until = now + period  # this try still counts, the next waits
        tries.save()
    return True


def must_wait(kind, *who):
    return TryCount.objects.filter(key=_key(kind, who), blocked_until__gt=timezone.now()).exists()


def forget_tries(kind, *who):
    """Start again from zero, for example after the right password."""
    TryCount.objects.filter(key=_key(kind, who)).delete()


@transaction.atomic
def take_back_try(kind, *who):
    """This one try was fine, so don't count it. The others still count."""
    tries = TryCount.objects.select_for_update().filter(key=_key(kind, who)).first()
    if tries and tries.count:
        tries.count -= 1
        if tries.count < settings.LIMITS[kind][0]:
            tries.blocked_until = None
        tries.save()
