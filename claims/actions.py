"""
Everything that changes a claim.

Each action first "locks" the item in the database. If two people press a button
at the same moment, the second one waits until the first has finished, and then
sees the new situation. That prevents a "race condition".

The last thing each action does is add a line to the activity record.
"""

import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from items.models import Item
from security.audit import record

from .chats import FIRST_MESSAGE, add_message
from .limits import why_not
from .models import Chat, Claim, ClaimBlock, HandoverCode, Status


class ClaimError(Exception):
    """Something the person should be told, such as "already decided"."""


def lock_for_staff(claim, staff):
    """Lock the item, check this staff member may act, and get a fresh claim."""
    item = Item.objects.select_for_update(no_key=True).get(pk=claim.item_id)
    if not item.can_handle_claims(staff):
        raise PermissionDenied
    claim = Claim.objects.select_related("claimant").get(pk=claim.pk)
    claim.item = item
    return claim


def record_claim(action, claim, actor):
    record(action, actor=actor, person=claim.claimant, item=claim.item, about=claim)


def close_chat(claim):
    Chat.objects.filter(item=claim.item_id, claimant=claim.claimant_id).update(is_open=False)


# --- The claimant -----------------------------------------------------------


@transaction.atomic
def make_claim(user, item, answer, last_seen):
    # Lock the account too, so sending many claims at once can't beat the limit.
    User.objects.select_for_update(no_key=True).get(pk=user.pk)
    item = Item.objects.select_for_update(no_key=True).get(pk=item.pk)
    problem = why_not(user, item)
    if problem:
        raise ClaimError(problem)
    claim = Claim.objects.create(item=item, claimant=user, answer=answer, last_seen=last_seen)
    record_claim("claim_made", claim, user)
    return claim


@transaction.atomic
def make_code(claim, user):
    """
    Make a new one-time code and return it. Any older code stops working.

    This is the only moment the real code exists. We keep just its hash.
    """
    Item.objects.select_for_update(no_key=True).get(pk=claim.item_id)
    claim.refresh_from_db()
    if claim.claimant_id != user.pk:
        raise PermissionDenied
    if claim.status != Status.APPROVED:
        raise ClaimError("Only an approved claim has a handover code.")
    # "secrets" makes numbers nobody can predict. The "random" module doesn't.
    code = f"{secrets.randbelow(1_000_000):06d}"
    HandoverCode.objects.update_or_create(
        claim=claim,
        defaults={
            "code_hash": make_password(code),
            "expires_at": timezone.now() + timedelta(minutes=settings.HANDOVER_CODE_MINUTES),
            "wrong_tries": 0,
        },
    )
    record("code_made", actor=user, person=user, item=claim.item)
    return code


# --- Staff ------------------------------------------------------------------


@transaction.atomic
def set_received(item, staff, received):
    """
    Note that the item is at the desk, or undo that after a mistake.

    Without this, staff could approve a claim for something that never arrived.
    """
    item = Item.objects.select_for_update(no_key=True).get(pk=item.pk)
    if not item.can_handle_claims(staff):
        raise PermissionDenied
    if not item.is_active:
        raise ClaimError("This item is no longer available.")
    if received == bool(item.received_at):
        raise ClaimError("Someone already did that.")
    if not received and item.claims.filter(status=Status.APPROVED).exists():
        raise ClaimError("A claim on this item is approved. Cancel the approval first.")
    item.received_at = timezone.now() if received else None
    item.received_by = staff if received else None
    item.save(update_fields=["received_at", "received_by"])
    record("item_received" if received else "receipt_undone", actor=staff, item=item)


@transaction.atomic
def decide(claim, staff, approve, reason):
    claim = lock_for_staff(claim, staff)
    if claim.status != Status.WAITING:
        raise ClaimError("This claim has already been decided.")
    if approve and claim.item.claims.filter(status=Status.APPROVED).exists():
        raise ClaimError("Another claim on this item is already approved.")
    if approve and not claim.item.received_at:
        raise ClaimError("This item isn't at the desk yet, so the claim can't be approved.")
    claim.status = Status.APPROVED if approve else Status.REJECTED
    claim.decided_by, claim.decided_at, claim.reason = staff, timezone.now(), reason
    claim.unseen = True
    claim.save()
    if not approve:
        close_chat(claim)
    record_claim("claim_approved" if approve else "claim_rejected", claim, staff)


def finish(claim, staff, status):
    claim.status = status
    claim.finished_by, claim.finished_at = staff, timezone.now()
    claim.unseen = status != Status.RETURNED  # they were at the desk for that one
    claim.save()
    close_chat(claim)


@transaction.atomic
def cancel_approval(claim, staff):
    """For when nobody collects the item. Others can then claim it again."""
    claim = lock_for_staff(claim, staff)
    if claim.status != Status.APPROVED:
        raise ClaimError("Only an approved claim can be cancelled.")
    HandoverCode.objects.filter(claim=claim).delete()
    finish(claim, staff, Status.CANCELLED)
    record_claim("claim_cancelled", claim, staff)


def hand_over(claim, staff, code):
    # Raising an error inside "atomic" would undo everything, including the
    # count of wrong tries. So we note the problem, and raise it afterwards.
    with transaction.atomic():
        problem = _check_code_and_return(claim, staff, code)
    if problem:
        raise ClaimError(problem)


def _check_code_and_return(claim, staff, code):
    claim = lock_for_staff(claim, staff)
    if claim.status != Status.APPROVED:
        return "Only an approved claim can be handed over."
    saved = HandoverCode.objects.filter(claim=claim).first()
    if saved is None or not saved.works:
        return "There is no working code. Ask the claimant to get a new one from My claims."
    if not check_password(code, saved.code_hash):
        saved.wrong_tries += 1
        saved.save()
        record("code_wrong", actor=staff, person=claim.claimant, item=claim.item)
        left = settings.HANDOVER_CODE_WRONG_TRIES - saved.wrong_tries
        if left == 0:
            return "Wrong code. That was the last try, so ask the claimant to get a new code."
        return f"Wrong code. {left} {'try' if left == 1 else 'tries'} left."

    saved.delete()  # one-time: it can never be used again
    finish(claim, staff, Status.RETURNED)
    claim.item.returned_at = timezone.now()
    claim.item.save(update_fields=["returned_at"])
    others = list(claim.item.claims.open().select_related("claimant"))
    for other in others:
        finish(other, staff, Status.CLOSED)

    record_claim("claim_returned", claim, staff)
    for other in others:
        record_claim("claim_closed", other, staff)
    return None


@transaction.atomic
def open_chat(claim, staff):
    """Only staff can start a chat, and only about an open claim."""
    claim = lock_for_staff(claim, staff)
    if not claim.is_open:
        raise ClaimError("You can only open a chat while the claim is waiting or approved.")
    chat, created = Chat.objects.select_for_update().get_or_create(
        item=claim.item, claimant=claim.claimant
    )
    if created or not chat.is_open:
        chat.is_open = True
        add_message(chat, staff, from_staff=True, text=FIRST_MESSAGE)
        record("chat_opened", actor=staff, person=claim.claimant, item=claim.item)
    return chat


@transaction.atomic
def set_block(claim, staff, blocked):
    """Stop this person from claiming this item again, or allow them again."""
    claim = lock_for_staff(claim, staff)
    if blocked:
        ClaimBlock.objects.get_or_create(
            item=claim.item, person=claim.claimant, defaults={"blocked_by": staff}
        )
    else:
        ClaimBlock.objects.filter(item=claim.item, person=claim.claimant).delete()
    action = "claims_stopped" if blocked else "claims_allowed"
    record(action, actor=staff, person=claim.claimant, item=claim.item)
