from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F, Value
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST, require_safe

from accounts.models import Role
from accounts.permissions import role_required
from items.forms import SearchForm
from items.models import Item
from items.views import send_photo, show_posts
from security.audit import record, record_view
from security.limits import count_try
from security.middleware import accepts_photos

from . import actions
from .actions import LostError
from .chats import mark_read
from .forms import DirectMessageForm, LostItemForm, ReportForm
from .inbox import archive_from_button, inbox
from .models import DirectChat, LostItem, LostPhoto

# As in items/views.py: every number in an address can be typed by anyone, so
# every view checks that this person may see or change this post or chat.


# --- The feed ---------------------------------------------------------------


class NewestFirst:
    """
    Lost and found posts mixed together, newest first.

    The database first sorts only their numbers and times. Then we load the 12
    posts on this page. Private details are in another table, never touched here.
    """

    def __init__(self, found, lost):
        def numbers(posts, kind, time):
            return posts.order_by().annotate(which=Value(kind), at=F(time)).values_list("which", "id", "at")

        self.rows = numbers(found, "found", "created_at").union(
            numbers(lost, "lost", "posted_at"), all=True
        ).order_by("-at", "-id")

    def __len__(self):
        return self.rows.count()

    def __getitem__(self, part):
        rows = list(self.rows[part])
        found = Item.objects.prefetch_related("photos").in_bulk([pk for kind, pk, _ in rows if kind == "found"])
        lost = LostItem.objects.prefetch_related("photos").in_bulk([pk for kind, pk, _ in rows if kind == "lost"])
        return [(found if kind == "found" else lost)[pk] for kind, pk, _ in rows]


@never_cache
@require_safe
def feed(request):
    form = SearchForm(request.GET)
    posts = NewestFirst(
        form.matches(Item.objects.visible(), "found_on"),
        form.matches(LostItem.objects.in_feed(), "lost_on"),
    )
    return show_posts(request, form, posts, show="all")


@never_cache
@require_safe
def lost_list(request):
    form = SearchForm(request.GET)
    posts = form.matches(LostItem.objects.in_feed(), "lost_on").prefetch_related("photos")
    return show_posts(request, form, posts, show="lost")


@never_cache
@require_safe
def lost_archive(request):
    form = SearchForm(request.GET)
    posts = form.matches(LostItem.objects.in_archive(), "lost_on").prefetch_related("photos")
    return show_posts(request, form, posts, show="archive")


# --- One lost post ----------------------------------------------------------


def get_viewable_post(request, pk, lock=False):
    """Find a post, or act as if it doesn't exist when this person may not see it."""
    posts = LostItem.objects.select_related("owner", "removed_by", "returned_by")
    if lock:
        posts = posts.select_for_update(of=("self",), no_key=True)
    post = get_object_or_404(posts, pk=pk)
    if not post.can_view(request.user):
        raise Http404
    return post


@never_cache
@require_safe
def lost_detail(request, pk):
    post = get_viewable_post(request, pk)
    is_owner = post.owner_id == request.user.pk
    return render(
        request,
        "lost/detail.html",
        {
            "post": post,
            "is_owner": is_owner,
            "can_remove": post.can_remove(request.user),
            "my_chat": None if is_owner else post.chats.filter(finder=request.user).first(),
            "top_from": actions.week_is_over(post) if is_owner and post.is_archived else None,
            "days": settings.LOST_POST_DAYS,
        },
    )


@accepts_photos  # must stay on top
@never_cache
@transaction.atomic
def lost_create(request):
    form = LostItemForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            actions.check_room_in_feed(request.user)
        except LostError as error:
            form.add_error(None, str(error))
        else:
            post = form.save(owner=request.user)
            record("lost_posted", actor=request.user, lost_item=post)
            messages.success(request, "Posted. You'll see a number next to Chats if someone has it.")
            return redirect(post)
    return render(request, "items/form.html", {"form": form, "kind": "lost"})


@accepts_photos
@never_cache
@transaction.atomic
def lost_edit(request, pk):
    post = get_viewable_post(request, pk, lock=True)
    if not post.can_edit(request.user):
        raise PermissionDenied
    form = LostItemForm(request.POST or None, request.FILES or None, instance=post)
    if request.method == "POST" and form.is_valid():
        form.save()
        record("lost_edited", actor=request.user, lost_item=post)
        messages.success(request, "Changes saved.")
        return redirect(post)
    return render(request, "items/form.html", {"form": form, "item": post, "kind": "lost"})


@never_cache
def lost_remove(request, pk):
    post = get_viewable_post(request, pk)
    if not post.can_remove(request.user):
        raise PermissionDenied
    if request.method == "POST":
        actions.remove(post, request.user)
        messages.success(request, "Post removed.")
        return redirect("feed")
    return render(request, "items/remove.html", {"item": post})


def post_button(view):
    """Shared by the buttons on a lost post: POST only, find it, show any LostError."""

    @never_cache
    @require_POST
    @wraps(view)
    def wrapper(request, pk):
        post = get_viewable_post(request, pk)
        try:
            response = view(request, post)
        except LostError as error:
            messages.error(request, str(error))
            response = None
        return response or redirect(post)

    return wrapper


@post_button
def lost_to_archive(request, post):
    actions.archive(post, request.user)
    messages.success(request, "Moved to the archive. People can still find it there.")


@post_button
def lost_post_again(request, post):
    if actions.post_again(post, request.user):
        messages.success(request, "Posted again, at the top of the feed.")
    else:
        messages.success(request, "Back in the feed, in its old place. It can go to the top once a week.")


@post_button
def lost_got_back(request, post):
    actions.got_it_back(post, request.user)
    messages.success(request, "Good news! The post and its chats are closed.")


@post_button
def lost_have_this(request, post):
    return redirect(actions.start_chat(post, request.user).address)


@never_cache
@require_safe
def lost_photo(request, pk):
    """Send a photo, but only to someone who may see its post."""
    picture = get_object_or_404(LostPhoto.objects.select_related("lost_item"), pk=pk)
    if not picture.lost_item.can_view(request.user):
        raise Http404
    return send_photo(picture)


# --- Direct chats -----------------------------------------------------------


def find_chat(request, pk):
    chat = get_object_or_404(DirectChat.objects.select_related("lost_item__owner", "finder"), pk=pk)
    side = chat.side_of(request.user)
    if side is None:
        raise Http404  # don't even confirm that this chat exists
    return chat, side


@never_cache
@sensitive_post_parameters("text")
def direct_chat(request, pk):
    chat, side = find_chat(request, pk)
    form = DirectMessageForm(request.POST or None)
    if request.method == "POST" and form.is_valid() and not count_try("chat", request.user.pk):
        form.add_error("text", "You're sending messages very fast. Wait a minute, then try again.")
    if request.method == "POST" and form.is_valid():
        if not actions.send_message(chat, request.user, form.cleaned_data["text"]):
            messages.error(request, "This chat is closed, so your message wasn't sent.")
        return redirect(chat.address)
    return show_chat(request, chat, side, form)


def show_chat(request, chat, side, form=None, report_form=None):
    mark_read(chat, side)
    context = {"chat": chat, "chat_messages": chat.messages.select_related("sender")}
    if request.GET.get("part") == "messages":
        # chat.js asks for just this part every few seconds.
        return render(request, "lost/_messages.html", context)
    return render(
        request,
        "lost/chat.html",
        {
            **context,
            "other": chat.finder if side == "owner" else chat.lost_item.owner,
            "side": side,
            "form": form or DirectMessageForm(),
            "report_form": report_form or ReportForm(),
            "chats": inbox(request.user),
            "is_archived": chat.archived_by.filter(pk=request.user.pk).exists(),
        },
    )


@never_cache
@require_POST
def direct_archive(request, pk):
    chat, _ = find_chat(request, pk)
    archive_from_button(request, chat)
    return redirect("chat_list")


@never_cache
@require_POST
def direct_end(request, pk):
    chat, _ = find_chat(request, pk)
    actions.end_chat(chat, request.user)
    messages.success(request, "You ended this chat.")
    return redirect(chat.address)


@never_cache
@require_POST
@sensitive_post_parameters("reason")
def direct_report(request, pk):
    chat, side = find_chat(request, pk)
    form = ReportForm(request.POST)
    if not form.is_valid():
        return show_chat(request, chat, side, report_form=form)
    try:
        actions.report(chat, request.user, form.cleaned_data["reason"])
    except LostError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Reported. The chat is closed, and staff can now read it.")
    return redirect(chat.address)


@never_cache
@require_POST
def direct_got_back(request, pk):
    chat, side = find_chat(request, pk)
    if side != "owner":
        raise PermissionDenied
    try:
        actions.got_it_back(chat.lost_item, request.user, chat)
    except LostError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Good news! The post and its chats are closed.")
    return redirect(chat.address)


# --- Staff: reported chats --------------------------------------------------


@never_cache
@role_required(Role.STAFF)
def report(request, pk):
    chat = get_object_or_404(
        DirectChat.objects.select_related("lost_item__owner", "finder", "reported_by", "handled_by"), pk=pk
    )
    if not chat.can_read_report(request.user):
        raise Http404  # don't even confirm that this chat exists
    if request.method == "POST":
        actions.handle_report(chat, request.user)
        messages.success(request, "Marked as handled.")
        return redirect("staff_desk")
    record_view("report_opened", request.user, lost_item=chat.lost_item)
    return render(
        request,
        "lost/report.html",
        {
            "chat": chat,
            "chat_messages": chat.messages.select_related("sender"),
            "can_remove": chat.lost_item.can_remove(request.user),
        },
    )
