from django.core.paginator import Paginator
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from accounts.models import Role
from accounts.permissions import role_required

from .audit import ACCOUNT_ACTIONS, DESK_ACTIONS, LABELS, PRIVATE_ACTIONS
from .models import AuditEvent


@never_cache
@require_safe
@role_required(Role.STAFF, Role.ADMIN)
def activity(request):
    """
    Admin sees account activity. Staff see desk activity. Nobody sees both.

    Staff also don't see items they posted or claimed, or lost posts they are
    part of, the same rule as for claims and chats.
    """
    user = request.user
    events = AuditEvent.objects.select_related("actor", "person", "item", "lost_item")
    if user.is_desk_staff:
        events = (
            events.filter(action__in=set(DESK_ACTIONS) - PRIVATE_ACTIONS)
            .exclude(item__finder=user)
            .exclude(item__in=user.claims.values("item"))
            .exclude(lost_item__owner=user)
            .exclude(lost_item__in=user.direct_chats.values("lost_item"))
        )
    else:
        events = events.filter(action__in=ACCOUNT_ACTIONS)
    page = Paginator(events, 50).get_page(request.GET.get("page"))
    for event in page:
        event.label = LABELS[event.action]
    return render(request, "security/activity.html", {"page": page})
