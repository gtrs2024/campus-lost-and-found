"""Finding direct chats and reports."""

from django.db.models import F, Q

from .models import DirectChat


def chats_for(user, archived=False):
    """The direct chats this person is part of, each with an "unread" mark for them."""
    chats = DirectChat.objects.filter(Q(finder=user) | Q(lost_item__owner=user))
    chats = chats.filter(archived_by=user) if archived else chats.exclude(archived_by=user)
    for chat in (chats := chats.select_related("lost_item__owner", "finder")):
        is_owner = chat.side_of(user) == "owner"
        chat.unread = chat.unread_by_owner if is_owner else chat.unread_by_finder
        chat.name = chat.finder.full_name if is_owner else chat.lost_item.owner.full_name
        chat.topic = f"Lost: {chat.lost_item.title}"
    return list(chats)


def unread_count(user):
    return DirectChat.objects.filter(
        Q(lost_item__owner=user, unread_by_owner=True) | Q(finder=user, unread_by_finder=True)
    ).count()


def mark_read(chat, side):
    field = f"unread_by_{side}"
    if getattr(chat, field):
        DirectChat.objects.filter(pk=chat.pk).update(**{field: False})


def reports_for(user):
    """Reported chats this staff member may read. Open ones first."""
    return (
        DirectChat.objects.filter(reported_at__isnull=False)
        .exclude(finder=user)
        .exclude(lost_item__owner=user)
        .select_related("lost_item", "reported_by", "handled_by")
        .order_by(F("handled_at").desc(nulls_first=True), "reported_at")[:50]
    )
