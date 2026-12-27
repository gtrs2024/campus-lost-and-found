from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_safe

from lost.models import LostItem
from security.audit import record
from security.limits import address_of, count_try, take_back_try

from .forms import NameForm, SignUpForm
from .models import User

# Every page needs a login unless it is marked @login_not_required
# (see LoginRequiredMiddleware in config/settings.py).


@login_not_required
def home(request):
    if request.user.is_authenticated:
        return redirect("feed")
    return render(request, "home.html")


@login_not_required
@sensitive_post_parameters("password1", "password2")  # keep passwords out of error reports
@never_cache
def signup(request):
    if request.user.is_authenticated:
        return redirect("feed")

    form = SignUpForm(request.POST or None)
    address = address_of(request)
    if request.method == "POST" and not may_check_email(form, address):
        # A new, empty form, so the answer is the same for every email.
        form = SignUpForm()
        messages.error(request, "Too many tries from this network. Try again in an hour.")
    elif request.method == "POST" and form.is_valid() and not count_try("signup", address):
        form.add_error(None, "Too many new accounts from this network. Try again in an hour.")
    if form.is_bound and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
                record("account_created", actor=user, person=user, address=address)
        except IntegrityError:
            # Someone took this email in the split second after we checked it.
            form.add_error("email", SignUpForm.Meta.error_messages["email"]["unique"])
        else:
            login(request, user)
            messages.success(request, "Account created. You're logged in.")
            return redirect("feed")
    return render(request, "accounts/signup.html", {"form": form})


def may_check_email(form, address):
    """
    Limit how often one address can learn that an email has an account.

    Like a wrong password, it's counted first and checked after. Otherwise 100
    questions at the same instant would all be answered.
    """
    if not count_try("taken_email", address):
        return False
    if not form.has_error("email", code="unique"):
        take_back_try("taken_email", address)
    return True


@login_not_required
def admin_login(request):
    """
    /admin/login/ sends people to the normal login page.

    With only one login page, its limit on wrong passwords covers everyone.
    """
    if request.user.is_authenticated:
        # Logged in, but sent here because they aren't an admin.
        if not request.user.is_staff:
            raise PermissionDenied
        return redirect("admin:index")
    return redirect_to_login(request.GET.get("next") or reverse("admin:index"))


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    """Django's own page, plus a line in the activity record."""

    def form_valid(self, form):
        response = super().form_valid(form)
        record("password_reset", actor=self.user, person=self.user, address=address_of(self.request))
        return response


# never_cache: on a shared computer, the Back button must not show the last
# person's page after they log out.
@never_cache
@require_safe
def profile(request):
    """
    Your own details and posts. There is no page for someone else's profile.

    If there were, people could learn who found an item or lost one.
    """
    user = request.user
    archive = LostItem.objects.in_archive().filter(owner=user)
    tabs = {
        "lost": user.lost_items.exclude(pk__in=archive.values("pk")),
        "found": user.items.all(),
        "archive": archive,
    }
    show = request.GET.get("show")
    if show not in tabs:
        show = "lost"
    posts = tabs[show].prefetch_related("photos")
    return render(
        request,
        "accounts/profile.html",
        {
            "show": show,
            "counts": {name: posts.count() for name, posts in tabs.items()},
            "page": Paginator(posts, 12).get_page(request.GET.get("page")),
        },
    )


@never_cache
@transaction.atomic
def change_name(request):
    # A fresh copy, so a refused name never shows up in the page's menu.
    user = User.objects.select_for_update(no_key=True).get(pk=request.user.pk)
    old_name = user.full_name
    form = NameForm(request.POST or None, instance=user)
    if request.method == "POST" and form.is_valid():
        if user.full_name == old_name:
            return redirect("profile")
        if count_try("name", user.pk):
            form.save()
            # Kept, so nobody can hide behind a new name.
            record("name_changed", actor=user, person=user, detail=f"{old_name} to {user.full_name}"[:200])
            messages.success(request, "Name changed.")
            return redirect("profile")
        form.add_error("full_name", "You can change your name 3 times a day. Try again tomorrow.")
    return render(request, "accounts/change_name.html", {"form": form})


class PasswordChangeView(auth_views.PasswordChangeView):
    """Django's own page, plus a line in the activity record."""

    success_url = reverse_lazy("profile")

    def form_valid(self, form):
        response = super().form_valid(form)
        user = self.request.user
        record("password_changed", actor=user, person=user, address=address_of(self.request))
        messages.success(self.request, "Password changed. Other devices are logged out.")
        return response
