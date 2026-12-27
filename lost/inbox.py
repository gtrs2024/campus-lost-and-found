"""One list with both kinds of chat: with the staff desk, and about lost items."""

import claims.chats
from django.contrib import messages

from . import chats as direct


def inbox(user, archived=False):
    chats = claims.chats.chats_for(user, archived) + direct.chats_for(user, archived)
    return sorted(chats, key=lambda chat: chat.updated_at, reverse=True)


def unread_count(user):
    return claims.chats.unread_count(user) + direct.unread_count(user)


def archive_from_button(request, chat):
    """Used by both kinds of chat. Check first that this person may see the chat."""
    archived = request.POST.get("archive") == "yes"
    claims.chats.set_archived(chat, request.user, archived)
    messages.success(
        request, "Chat moved to your archive." if archived else "Chat moved back to your list."
    )
