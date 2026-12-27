"""
Everything that changes a lost post or a direct chat.

As in claims/actions.py, each action locks the post first, so two things can't
happen to it at the same moment, and adds to the activity record last.
"""

from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from django.utils.formats import date_format

from accounts.models import User
from security.audit import record
from security.limits import count_try

from .models import DirectChat, DirectMessage, LostItem

FIRST_MESSAGE = "I think I have this."


class LostError(Exception):
    """Something the person should be told, such as "this post is closed"."""


def lock_post(post):
    return LostItem.objects.select_for_update(no_key=True).get(pk=post.pk)


def lock_own_post(post, user):
    post = lock_post(post)
    if post.owner_id != user.pk:
        raise PermissionDenied
    if not post.is_active:
        raise LostError("This post is closed.")
    return post


# --- Posts ------------------------------------------------------------------


def check_room_in_feed(user):
    """A few posts per person, so nobody can fill the feed alone."""
    # Lock the account, so sending many posts at once can't beat the limit.
    User.objects.select_for_update(no_key=True).get(pk=user.pk)
    if user.lost_items.in_feed().count() >= settings.LOST_POSTS_IN_FEED:
        raise LostError(
            f"You already have {settings.LOST_POSTS_IN_FEED} lost posts in the feed. "
            "Archive one, or mark one as “Got it back”, first."
        )


@transaction.atomic
def archive(post, user):
    post = lock_own_post(post, user)
    if not post.is_archived:
        post.archived_at = timezone.now()
        post.save(update_fields=["archived_at"])
        record("lost_archived", actor=user, lost_item=post)


@transaction.atomic
def post_again(post, user):
    """
    Bring a post back from the archive. Returns True if it is at the top.

    It can go to the top once a week. Before that it returns to its old place,
    so nobody can push their post up again and again.
    """
    post = lock_own_post(post, user)
    if not post.is_archived:
        raise LostError("This post is already in the feed.")
    check_room_in_feed(user)
    to_top = post.posted_at <= timezone.now() - timedelta(days=settings.LOST_POST_AGAIN_DAYS)
    if to_top:
        post.posted_at = timezone.now()
    post.archived_at = None
    post.save(update_fields=["posted_at", "archived_at"])
    record("lost_posted_again", actor=user, lost_item=post)
    return to_top


def close(post, **changes):
    """Close a post for good, with all its chats. They can still be read."""
    for name, value in changes.items():
        setattr(post, name, value)
    post.save(update_fields=list(changes))
    post.chats.update(is_open=False)


@transaction.atomic
def got_it_back(post, user, chat=None):
    """With a chat, the record also shows who gave it back."""
    post = lock_own_post(post, user)
    finder = chat.finder if chat else None
    close(post, got_back_at=timezone.now(), returned_by=finder)
    record("lost_got_back", actor=user, person=finder, lost_item=post)


@transaction.atomic
def remove(post, user):
    post = lock_post(post)
    if not post.can_remove(user):
        raise PermissionDenied
    close(post, removed_at=timezone.now(), removed_by=user)
    record("lost_removed", actor=user, lost_item=post)


# --- Direct chats -----------------------------------------------------------


def add_message(chat, sender, text):
    message = DirectMessage.objects.create(chat=chat, sender=sender, text=text)
    if chat.side_of(sender) == "owner":
        chat.unread_by_finder = True
    else:
        chat.unread_by_owner = True
    chat.updated_at = timezone.now()
    chat.save()
    chat.archived_by.clear()  # a new message brings the chat back
    record("direct_message", actor=sender, lost_item=chat.lost_item, about=message)


@transaction.atomic
def start_chat(post, user):
    """ "I have this". Pressing it again opens the same chat."""
    post = lock_post(post)
    if post.owner_id == user.pk:
        raise LostError("This is your own post.")
    chat = post.chats.filter(finder=user).first()
    if chat:
        return chat
    if not post.is_active:
        raise LostError("This post is closed.")
    if not count_try("direct_chat", user.pk):
        most = settings.LIMITS["direct_chat"][0]
        raise LostError(f"You can start {most} chats a day. Try again tomorrow.")
    chat = DirectChat.objects.create(lost_item=post, finder=user)
    add_message(chat, user, FIRST_MESSAGE)
    record("direct_started", actor=user, person=post.owner, lost_item=post)
    return chat


def lock_chat(chat, user):
    chat = DirectChat.objects.select_for_update(no_key=True).get(pk=chat.pk)
    if chat.side_of(user) is None:
        raise PermissionDenied
    return chat


@transaction.atomic
def send_message(chat, user, text):
    """Returns False if the chat was closed in the meantime."""
    chat = lock_chat(chat, user)
    if not chat.is_open:
        return False
    add_message(chat, user, text)
    return True


@transaction.atomic
def end_chat(chat, user):
    chat = lock_chat(chat, user)
    if chat.is_open:
        chat.is_open = False
        chat.save(update_fields=["is_open"])
        record("direct_ended", actor=user, lost_item=chat.lost_item)


@transaction.atomic
def report(chat, user, reason):
    """
    Close the chat and let Staff read it.

    This also works on a closed chat. Otherwise someone could be rude, end the
    chat, and get away with it.
    """
    chat = lock_chat(chat, user)
    if chat.reported_at:
        raise LostError("This chat has already been reported. Staff can read it.")
    chat.is_open = False
    chat.reported_by, chat.reported_at, chat.report_reason = user, timezone.now(), reason
    chat.save()
    record("direct_reported", actor=user, lost_item=chat.lost_item)


@transaction.atomic
def handle_report(chat, staff):
    chat = DirectChat.objects.select_for_update(no_key=True).get(pk=chat.pk)
    if not chat.can_read_report(staff):
        raise PermissionDenied
    if not chat.handled_at:
        chat.handled_by, chat.handled_at = staff, timezone.now()
        chat.save()
        record("report_handled", actor=staff, lost_item=chat.lost_item)


def week_is_over(post):
    """The day from which "Post again" puts this post at the top."""
    return date_format(
        timezone.localtime(post.posted_at + timedelta(days=settings.LOST_POST_AGAIN_DAYS)), "j F"
    )
