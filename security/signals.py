from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver

from .audit import record
from .limits import address_of


@receiver(user_logged_in)
def note_login(sender, request, user, **kwargs):
    """Django calls this after every login, whichever page it came from."""
    record("logged_in", actor=user, person=user, address=address_of(request))
