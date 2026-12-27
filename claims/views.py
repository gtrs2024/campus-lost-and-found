from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_POST, require_safe

from accounts.models import Role
from accounts.permissions import role_required
from items.models import Item
from items.views import get_viewable_item
from lost.chats import reports_for
from lost.inbox import archive_from_button, inbox
from security.audit import record_private_view
from security.limits import count_try

from . import actions
from .actions import ClaimError
from .chats import mark_read, send_message, timeline
from .forms import ClaimForm, CodeForm, DecisionForm, MessageForm
from .limits import why_not
from .models import Chat, Claim, Status

# As in items/views.py: every number in an address can be typed by anyone, so
# every view checks that this person may see or change this claim or chat.


# --- For everyone -----------------------------------------------------------


@never_cache
@sensitive_post_parameters("answer", "last_seen")
def item_claim(request, pk):
    item = get_viewable_item(request, pk)
    problem = why_not(request.user, item)
    form = ClaimForm(request.POST or None)
    if request.method == "POST" and not problem and form.is_valid():
        try:
            # The limits are checked again in here, with the database locked.
            actions.make_claim(request.user, item, **form.cleaned_data)
        except ClaimError as error:
            problem = str(error)
        else:
            messages.success(request, "Claim sent. Staff will review it.")
            return redirect("my_claims")
    return render(request, "claims/claim.html", {"item": item, "form": form, "problem": problem})


@never_cache
@require_safe
def my_claims(request):
    claims = list(request.user.claims.select_related("item"))
    chats = {chat.item_id: chat for chat in request.user.chats.all()}
    for claim in claims:
        claim.chat = chats.get(claim.item_id)
        claim.can_view_item = claim.item.can_view(request.user)
    # Seen now. Only these ones: staff may decide another at this very moment.
    new = [claim.pk for claim in claims if claim.unseen]
    request.user.claims.filter(pk__in=new).update(unseen=False)
    return render(request, "claims/my_claims.html", {"claims": claims})


@never_cache
@require_POST
@sensitive_variables("code")
def handover_code(request, pk):
    # Looking only among this person's own claims: other numbers don't exist.
    claim = get_object_or_404(request.user.claims.select_related("item"), pk=pk)
    try:
        code = actions.make_code(claim, request.user)
    except ClaimError as error:
        messages.error(request, str(error))
        return redirect("my_claims")
    # The code is shown on this page once, and never stored or sent in an address.
    return render(request, "claims/code.html", {"claim": claim, "code": code})


# --- Staff ------------------------------------------------------------------


@never_cache
@require_safe
@role_required(Role.STAFF)
def staff_desk(request):
    waiting = Count("claims", filter=Q(claims__status=Status.WAITING))
    approved = Count("claims", filter=Q(claims__status=Status.APPROVED))
    to_review = list(
        Item.objects.annotate(waiting=waiting, approved=approved)
        .filter(Q(waiting__gt=0) | Q(approved__gt=0))
        .order_by("created_at")
    )
    for item in to_review:
        item.allowed = item.can_handle_claims(request.user)
    finished = (
        Item.objects.filter(Q(removed_at__isnull=False) | Q(returned_at__isnull=False))
        .select_related("finder", "removed_by")
        .order_by("-pk")[:50]
    )
    not_received = list(
        Item.objects.visible().filter(received_at=None).select_related("finder").order_by("created_at")
    )
    for item in not_received:
        item.allowed = item.can_handle_claims(request.user)
    return render(
        request,
        "claims/staff_desk.html",
        {
            "to_review": to_review,
            "not_received": not_received,
            "finished": finished,
            "reports": reports_for(request.user),
        },
    )


@never_cache
@require_POST
@role_required(Role.STAFF)
def item_receive(request, pk):
    item = get_object_or_404(Item, pk=pk)
    received = request.POST.get("received") == "yes"
    try:
        actions.set_received(item, request.user, received)
    except ClaimError as error:
        messages.error(request, str(error))
    else:
        messages.success(
            request, "Marked as received. Keep it at the desk." if received else "Marked as not handed in."
        )
    return redirect("review", pk=item.pk)


@never_cache
@require_safe
@role_required(Role.STAFF)
def review(request, pk):
    item = get_object_or_404(Item, pk=pk)
    return render_review(request, item)


def render_review(request, item, bad_form=None, bad_claim=None):
    """All claims on one item, side by side, grouped by person."""
    if not item.can_handle_claims(request.user):
        raise PermissionDenied
    record_private_view(request.user, item)
    chats = {chat.claimant_id: chat for chat in item.chats.all()}
    blocked = set(item.claim_blocks.values_list("person", flat=True))
    people = {}
    for claim in item.claims.select_related("claimant", "decided_by", "finished_by").order_by("created_at"):
        person = people.setdefault(
            claim.claimant_id,
            {
                "user": claim.claimant,
                "claims": [],
                "chat": chats.get(claim.claimant_id),
                "blocked": claim.claimant_id in blocked,
            },
        )
        person["claims"].append(claim)
        if claim.status == Status.WAITING:
            claim.form = bad_form if claim == bad_claim else DecisionForm(item=item, auto_id=f"claim{claim.pk}_%s")
        elif claim.status == Status.APPROVED:
            claim.form = bad_form if claim == bad_claim else CodeForm()
    return render(
        request,
        "claims/review.html",
        # People with an open claim come first.
        {
            "item": item,
            "people": sorted(people.values(), key=lambda p: not p["claims"][-1].is_open),
            "private_text": item.private_details.text,
            "can_undo": item.received_at
            and item.is_active
            and not item.claims.filter(status=Status.APPROVED).exists(),
        },
    )


def staff_action(view):
    """
    Shared by every button on the review page: staff only, POST only, find the
    claim, check this staff member may handle it, and show any ClaimError.
    """

    @never_cache
    @require_POST
    @role_required(Role.STAFF)
    def wrapper(request, pk):
        claim = get_object_or_404(Claim.objects.select_related("item"), pk=pk)
        if not claim.item.can_handle_claims(request.user):
            raise PermissionDenied
        try:
            response = view(request, claim)
        except ClaimError as error:
            messages.error(request, str(error))
            response = None
        return response or redirect("review", pk=claim.item_id)

    return wrapper


@staff_action
def claim_decide(request, claim):
    form = DecisionForm(request.POST, item=claim.item, auto_id=f"claim{claim.pk}_%s")
    if not form.is_valid():
        return render_review(request, claim.item, form, claim)
    approve = form.cleaned_data["decision"] == "approve"
    actions.decide(claim, request.user, approve, form.cleaned_data["reason"])
    messages.success(request, "Claim approved." if approve else "Claim rejected.")


@staff_action
def claim_cancel(request, claim):
    actions.cancel_approval(claim, request.user)
    messages.success(request, "Approval cancelled. The item can be claimed again.")


@staff_action
def claim_hand_over(request, claim):
    form = CodeForm(request.POST)
    if not form.is_valid():
        return render_review(request, claim.item, form, claim)
    actions.hand_over(claim, request.user, form.cleaned_data["code"])
    messages.success(request, "The code is right. Hand over the item: it's now marked as returned.")


@staff_action
def claim_open_chat(request, claim):
    chat = actions.open_chat(claim, request.user)
    return redirect("chat", pk=chat.pk)


@staff_action
def claim_block(request, claim):
    blocked = request.POST.get("block") == "yes"
    actions.set_block(claim, request.user, blocked)
    messages.success(
        request,
        "This person can't claim this item again." if blocked else "This person can claim this item again.",
    )


# --- Chats ------------------------------------------------------------------


@never_cache
@require_safe
def chat_list(request, archived=False):
    return render(
        request, "claims/chats.html", {"chats": inbox(request.user, archived), "archived": archived}
    )


def find_chat(request, pk):
    chat = get_object_or_404(Chat.objects.select_related("item", "claimant"), pk=pk)
    side = chat.side_of(request.user)
    if side is None:
        raise Http404  # don't even confirm that this chat exists
    return chat, side


@never_cache
@require_POST
def chat_archive(request, pk):
    chat, _ = find_chat(request, pk)
    archive_from_button(request, chat)
    return redirect("chat_list")


@never_cache
@sensitive_post_parameters("text")
def chat(request, pk):
    conversation, side = find_chat(request, pk)
    form = MessageForm(request.POST or None, item=conversation.item, side=side)
    if request.method == "POST" and form.is_valid() and not count_try("chat", request.user.pk):
        form.add_error("text", "You're sending messages very fast. Wait a minute, then try again.")
    if request.method == "POST" and form.is_valid():
        if not send_message(conversation, request.user, form.cleaned_data["text"]):
            messages.error(request, "This chat is closed, so your message wasn't sent.")
        return redirect("chat", pk=pk)

    mark_read(conversation, side)
    context = {"chat": conversation, "side": side, "events": timeline(conversation)}
    if request.GET.get("part") == "messages":
        # chat.js asks for just this part every few seconds.
        return render(request, "claims/_messages.html", context)
    return render(
        request,
        "claims/chat.html",
        {
            **context,
            "form": form,
            "chats": inbox(request.user),
            "is_archived": conversation.archived_by.filter(pk=request.user.pk).exists(),
        },
    )
