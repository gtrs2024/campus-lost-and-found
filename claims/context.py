from django.conf import settings

from accounts.models import Role
from items.models import Item
from lost.chats import reports_for
from lost.inbox import unread_count

from .models import Status


def to_do_at_desk(user):
    """Items with claims this staff member can review, plus reports to read."""
    waiting = (
        Item.objects.filter(claims__status=Status.WAITING)
        .exclude(claims__status=Status.APPROVED)
        .exclude(finder=user)
        .exclude(claims__claimant=user)
        .distinct()
        .count()
    )
    return waiting + sum(chat.handled_at is None for chat in reports_for(user))


def claims(request):
    """Gives every page the numbers in the menu, and the limits we mention."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    return {
        "unread_chats": unread_count(user),
        "new_decisions": user.claims.filter(unseen=True).count(),
        "to_do_at_desk": to_do_at_desk(user) if user.role == Role.STAFF else 0,
        "claims_in_a_row": settings.CLAIMS_IN_A_ROW,
        "code_minutes": settings.HANDOVER_CODE_MINUTES,
    }
