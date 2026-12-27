"""
The activity record (audit log): who did what, and when.

Each line carries a "fingerprint" of itself plus the line before it, like links
in a chain. If someone changes an old line in the database, its fingerprint no
longer fits. They can't work out a new one without the SECRET_KEY from .env.
"""

import json
from datetime import timedelta

from django.db import connection, transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import AuditEvent

# Admin sees these. They are about accounts.
ACCOUNT_ACTIONS = {
    "account_created": "Created an account",
    "logged_in": "Logged in",
    "login_failed": "Wrong password",
    "login_limited": "Too many wrong passwords, has to wait",
    "password_reset": "Reset their own password",
    "password_set": "Set someone's password",
    "role_changed": "Changed a role",
    "account_blocked": "Blocked an account",
    "account_unblocked": "Unblocked an account",
    "account_edited": "Changed an account's name or email",
    "name_changed": "Changed their own name",
    "password_changed": "Changed their own password",
}

# Staff see these. They are about items, claims and lost posts.
DESK_ACTIONS = {
    "item_posted": "Posted an item",
    "item_edited": "Edited a post",
    "item_removed": "Removed a post",
    "item_received": "Received an item at the desk",
    "receipt_undone": "Undid “received”, after a mistake",
    "private_opened": "Opened the private details",
    "claim_made": "Claimed an item",
    "claim_approved": "Approved a claim",
    "claim_rejected": "Rejected a claim",
    "claim_cancelled": "Cancelled an approval",
    "claim_returned": "Handed over the item",
    "claim_closed": "Closed a claim, because the item was returned",
    "claims_stopped": "Stopped someone from claiming an item",
    "claims_allowed": "Allowed someone to claim an item again",
    "code_made": "Got a handover code",
    "code_wrong": "Typed a wrong handover code",
    "chat_opened": "Opened a chat",
    "message_sent": "Sent a chat message",
    "lost_posted": "Posted a lost item",
    "lost_edited": "Edited a lost post",
    "lost_removed": "Removed a lost post",
    "lost_archived": "Moved a lost post to the archive",
    "lost_posted_again": "Posted a lost item again",
    "lost_got_back": "Got a lost item back",
    "direct_started": "Started a direct chat",
    "direct_message": "Sent a direct message",
    "direct_ended": "Ended a direct chat",
    "direct_reported": "Reported a direct chat",
    "report_opened": "Read a reported chat",
    "report_handled": "Marked a report as handled",
}

# Kept as proof, but not shown on the Activity page. Who chats with whom about a
# lost item is private, unless someone reports it.
PRIVATE_ACTIONS = {"message_sent", "direct_started", "direct_message", "direct_ended"}

LABELS = {**ACCOUNT_ACTIONS, **DESK_ACTIONS}


def fingerprint(*parts):
    """A short code that changes completely if any part changes."""
    return salted_hmac("activity", json.dumps(parts, default=str), algorithm="sha256").hexdigest()


def name_of(thing):
    return f"{type(thing).__name__} {thing.pk}"


def fingerprint_of(thing):
    """For a claim or a chat message. AUDITED lists the parts that matter."""
    return fingerprint(*(getattr(thing, name) for name in thing.AUDITED))


def fingerprint_of_line(event):
    parts = [
        event.at, event.action, event.actor_id, event.person_id, event.item_id, event.detail,
        event.address, event.about, event.about_fingerprint, event.previous,
    ]
    # Added later. Lines from before lost posts existed must still fit.
    if event.lost_item_id:
        parts.append(event.lost_item_id)
    return fingerprint(*parts)


@transaction.atomic
def record(
    action, *, actor=None, person=None, item=None, lost_item=None, about=None, detail="", address=""
):
    """
    Add a line. Call this LAST, after all other changes in the same action.

    Only one line can be added at a time, so each knows which line came before.
    Doing other work after it could leave two people waiting for each other.
    """
    if action not in LABELS:
        raise ValueError(f"Unknown action: {action}")
    with connection.cursor() as database:
        database.execute("SELECT pg_advisory_xact_lock(hashtext('activity record'))")
    last = AuditEvent.objects.first()  # the newest line
    event = AuditEvent(
        action=action, actor=actor, person=person, item=item, lost_item=lost_item,
        detail=detail, address=address,
        about=name_of(about) if about else "",
        about_fingerprint=fingerprint_of(about) if about else "",
        previous=last.fingerprint if last else "",
    )
    event.fingerprint = fingerprint_of_line(event)
    event.save()


def record_view(action, user, **post):
    """Note that someone opened something private, at most once every 10 minutes."""
    lately = timezone.now() - timedelta(minutes=10)
    if not AuditEvent.objects.filter(action=action, actor=user, at__gt=lately, **post).exists():
        record(action, actor=user, **post)


def record_private_view(user, item):
    if user.pk != item.finder_id:
        record_view("private_opened", user, item=item)


def find_tampering(models, database="default"):
    """
    Check every line, and every claim and message. Returns a list of problems.

    "models" are the kinds of record that must match their newest fingerprint.
    """
    problems, previous, newest = [], "", {}
    for event in AuditEvent.objects.using(database).order_by("pk"):
        if event.previous != previous:
            problems.append(f"A line is missing just before activity {event.pk}.")
        if event.fingerprint != fingerprint_of_line(event):
            problems.append(f"Activity {event.pk} was changed.")
        previous = event.fingerprint
        if event.about:
            newest[event.about] = event.about_fingerprint

    for model in models:
        for thing in model.objects.using(database).order_by("pk"):
            expected = newest.pop(name_of(thing), None)
            if expected is None:
                problems.append(f"{name_of(thing)} was added without the website.")
            elif expected != fingerprint_of(thing):
                problems.append(f"{name_of(thing)} was changed without the website.")
    problems += [f"{name} was deleted." for name in newest]
    return problems
