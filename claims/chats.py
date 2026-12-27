"""Finding, opening and writing in chats."""

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from security.audit import record

from .models import Chat, Message

# It must not hint that the answer was right, or that others claimed too.
FIRST_MESSAGE = "Staff would like to ask you a few questions."


def desk_chats(user):
    """The chats a staff member handles: all, except items they posted or claimed."""
    return ~Q(item__finder=user) & ~Q(item__in=user.claims.values("item"))


def chats_for(user, archived=False):
    """The chats this person may read, each with an "unread" mark for them."""
    allowed = Q(claimant=user)
    if user.is_desk_staff:
        allowed |= desk_chats(user)
    chats = Chat.objects.filter(allowed).select_related("item", "claimant")
    chats = chats.filter(archived_by=user) if archived else chats.exclude(archived_by=user)
    for chat in chats:
        is_claimant = chat.claimant_id == user.pk
        chat.unread = chat.unread_by_claimant if is_claimant else chat.unread_by_staff
        chat.name = "Staff desk" if is_claimant else chat.claimant.full_name
        chat.topic = chat.item.title
    return list(chats)


def set_archived(chat, user, archived):
    """Tidy a chat away, for this person only. The other side doesn't notice."""
    if archived:
        chat.archived_by.add(user)
    else:
        chat.archived_by.remove(user)


def unread_count(user):
    unread = Q(claimant=user, unread_by_claimant=True)
    if user.is_desk_staff:
        unread |= desk_chats(user) & Q(unread_by_staff=True)
    return Chat.objects.filter(unread).count()


def add_message(chat, sender, from_staff, text):
    message = Message.objects.create(chat=chat, sender=sender, from_staff=from_staff, text=text)
    if from_staff:
        chat.unread_by_claimant = True
    else:
        chat.unread_by_staff = True
    chat.updated_at = timezone.now()
    chat.save()
    chat.archived_by.clear()  # a new message brings the chat back
    record("message_sent", actor=sender, person=chat.claimant, item=chat.item, about=message)


@transaction.atomic
def send_message(chat, user, text):
    """Returns False if the chat was closed in the meantime."""
    chat = Chat.objects.select_for_update().get(pk=chat.pk)
    if not chat.is_open:
        return False
    add_message(chat, user, chat.side_of(user) == "staff", text)
    return True


def mark_read(chat, side):
    field = "unread_by_claimant" if side == "claimant" else "unread_by_staff"
    if getattr(chat, field):
        Chat.objects.filter(pk=chat.pk).update(**{field: False})


def timeline(chat):
    """
    Everything that happened, oldest first: claims, decisions and messages.

    So the chat shows the whole story in one place.
    """
    events = [("message", message.created_at, message) for message in chat.messages.select_related("sender")]
    claims = chat.item.claims.filter(claimant=chat.claimant_id).select_related("decided_by", "finished_by")
    for claim in claims:
        events.append(("claim", claim.created_at, claim))
        if claim.decided_at:
            # A finished claim was approved first, unless it was closed while waiting.
            events.append(("rejected" if claim.status == "rejected" else "approved", claim.decided_at, claim))
        if claim.finished_at:
            events.append((claim.status, claim.finished_at, claim))
    return sorted(
        ({"kind": kind, "at": at, "about": about} for kind, at, about in events),
        key=lambda event: event["at"],
    )
