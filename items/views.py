from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_safe

from security.audit import record, record_private_view
from security.limits import count_try
from security.middleware import accepts_photos

from .forms import ItemForm, SearchForm
from .models import Item, Photo
from .photos import CONTENT_TYPES

# All of these pages need a login (see LoginRequiredMiddleware in settings.py).
#
# The number in an address like /items/7/edit/ comes from the visitor, and they
# can type any number they like. So every view here checks what this person may
# do with this item. Forgetting that check is the attack called IDOR.


def get_viewable_item(request, pk, lock=False):
    """
    Find an item, or act as if it doesn't exist when this person may not see it.

    "lock" makes a claim that arrives at the same moment wait until we're done,
    so a post can't be edited in the split second someone claims it.
    """
    items = Item.objects.select_related("finder", "removed_by")
    if lock:
        items = items.select_for_update(of=("self",), no_key=True)
    item = get_object_or_404(items, pk=pk)
    if not item.can_view(request.user):
        raise Http404
    return item


def show_posts(request, form, posts, show):
    """One page of posts with a search box. "show" is the tab that is open."""
    page = Paginator(posts, 12).get_page(request.GET.get("page"))

    # Keep the search in the "next page" links.
    search = request.GET.copy()
    search.pop("page", None)
    return render(
        request,
        "items/list.html",
        {
            "form": form,
            "page": page,
            "show": show,
            "search": search.urlencode(),
            "searching": any(search.values()),
        },
    )


@never_cache
@require_safe
def item_list(request):
    form = SearchForm(request.GET)
    return show_posts(request, form, form.results(), show="found")


@never_cache
@require_safe
def item_detail(request, pk):
    item = get_viewable_item(request, pk)
    # The secret is only loaded from the database for people allowed to see it.
    private_text = None
    if item.can_see_private(request.user):
        record_private_view(request.user, item)
        private_text = item.private_details.text
    return render(
        request,
        "items/detail.html",
        {
            "item": item,
            "private_text": private_text,
            "can_edit": item.can_edit(request.user),
            "can_remove": item.can_remove(request.user),
            "is_locked": item.is_active and item.is_locked,
            "my_claim": item.claims.filter(claimant=request.user).first(),
        },
    )


@accepts_photos  # must stay on top
@never_cache
@sensitive_post_parameters("private_details")  # keep the secret out of error reports
@transaction.atomic
def item_create(request):
    form = ItemForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid() and not request.user.is_desk_staff:
        # Staff are left out, because people hand in many things at the desk.
        if not count_try("found_post", request.user.pk):
            most = settings.LIMITS["found_post"][0]
            form.add_error(None, f"You can post {most} found items a day. Try again tomorrow.")
    if request.method == "POST" and form.is_valid():
        item = form.save(finder=request.user)
        record("item_posted", actor=request.user, item=item)
        messages.success(request, "Item posted. Now hand it in at the staff desk.")
        return redirect("item_detail", pk=item.pk)
    return render(request, "items/form.html", {"form": form})


@accepts_photos
@never_cache
@sensitive_post_parameters("private_details")
@transaction.atomic
def item_edit(request, pk):
    item = get_viewable_item(request, pk, lock=True)
    if not item.can_edit(request.user):
        raise PermissionDenied
    form = ItemForm(request.POST or None, request.FILES or None, instance=item)
    if request.method == "POST" and form.is_valid():
        form.save()
        record("item_edited", actor=request.user, item=item)
        messages.success(request, "Changes saved.")
        return redirect("item_detail", pk=item.pk)
    return render(request, "items/form.html", {"form": form, "item": item})


@never_cache
@transaction.atomic
def item_remove(request, pk):
    item = get_viewable_item(request, pk, lock=True)
    if not item.can_remove(request.user):
        raise PermissionDenied
    if request.method == "POST":
        item.remove(request.user)
        record("item_removed", actor=request.user, item=item)
        messages.success(request, "Post removed.")
        return redirect("feed")
    return render(request, "items/remove.html", {"item": item})


@never_cache
@require_safe
def photo(request, pk):
    """
    Send a photo, but only to someone who may see its post.

    Photos have no public address of their own, so a copied link is useless
    without an account.
    """
    picture = get_object_or_404(Photo.objects.select_related("item"), pk=pk)
    if not picture.item.can_view(request.user):
        raise Http404
    return send_photo(picture)


def send_photo(picture):
    """Only call this after checking that the person may see the post."""
    try:
        file = picture.image.open("rb")
    except FileNotFoundError:
        raise Http404 from None
    # We name the type ourselves, and Django adds "nosniff", which tells the
    # browser not to guess. So a photo can never be treated as a web page.
    return FileResponse(file, content_type=CONTENT_TYPES[Path(picture.image.name).suffix])
