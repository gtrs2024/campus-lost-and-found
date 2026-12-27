import re
import unicodedata

from django import forms
from django.conf import settings
from django.contrib.auth.forms import (
    AdminUserCreationForm,
    AuthenticationForm,
    BaseUserCreationForm,
    PasswordChangeForm,
    PasswordResetForm,
    UsernameField,
)

from security.audit import record
from security.limits import address_of, count_try, forget_tries, must_wait, take_back_try

from .models import Role, User, clean_email

OFFICIAL_WORDS = {
    "staff", "admin", "admins", "administrator", "moderator", "official", "support",
    "helpdesk", "desk", "security", "staffdesk", "lostandfound",
}


def refuse_official_name(name):
    """
    Stop someone from calling themselves "Staff desk" to trick people.

    That trick is called impersonation. Before comparing, we turn odd letters
    like "Ｓｔａｆｆ" into normal ones, and drop letters that can't be seen.
    """
    plain = unicodedata.normalize("NFKC", name).casefold()
    plain = "".join(letter for letter in plain if unicodedata.category(letter) != "Cf")
    words = re.split(r"[\W_]+", plain)
    if OFFICIAL_WORDS & {*words, "".join(words)}:
        raise forms.ValidationError("Use your own name. This one looks like an official account.")
    return name


class SignUpForm(BaseUserCreationForm):
    """
    Public sign-up form.

    "role" is left out of the fields on purpose. Django ignores anything that
    isn't listed here, so sending an extra role=admin does nothing.
    """

    class Meta:
        model = User
        fields = ("email", "full_name")
        labels = {"email": "College email", "full_name": "Full name"}
        widgets = {
            "email": forms.EmailInput(attrs={"autocomplete": "email"}),
            "full_name": forms.TextInput(attrs={"autocomplete": "name"}),
        }
        error_messages = {
            "email": {
                "unique": "This email can't be used. If it's yours, log in or reset your password."
            }
        }

    def clean_full_name(self):
        return refuse_official_name(self.cleaned_data["full_name"])

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        # Compare the whole domain. Checking only the ending would wrongly
        # accept addresses like someone@evilcollege.edu.
        domain = email.rsplit("@", 1)[-1]
        if domain not in settings.ALLOWED_EMAIL_DOMAINS:
            allowed = " or ".join(f"@{name}" for name in settings.ALLOWED_EMAIL_DOMAINS)
            raise forms.ValidationError(f"Use your college email, ending in {allowed}.")
        return email


class LoginForm(AuthenticationForm):
    username = UsernameField(
        label="College email",
        widget=forms.EmailInput(attrs={"autocomplete": "username", "autofocus": True}),
    )

    # The same message for a wrong password, an unknown email and a blocked
    # account, so nobody can use this page to find out who has an account.
    error_messages = {
        "invalid_login": "That email and password don't match. Try again or reset your password.",
        "inactive": "That email and password don't match. Try again or reset your password.",
        "too_many": f"Too many tries. Wait {settings.LIMITS['login_account'][1]} minutes, then try again.",
    }

    def clean(self):
        """
        Check the password, but not after too many wrong ones.

        The wait is per account AND address. If it were per account only, anyone
        could lock someone else out by typing wrong passwords on purpose.
        """
        email = clean_email(self.cleaned_data.get("username"))
        if not email or not self.cleaned_data.get("password"):
            return super().clean()

        address = address_of(self.request)
        if not (count_try("login_account", email, address) and count_try("login_address", address)):
            # The same answer whether or not the account exists.
            raise forms.ValidationError(self.error_messages["too_many"], code="too_many")
        try:
            data = super().clean()
        except forms.ValidationError:
            # Never write down the email that was typed: people sometimes type
            # their password in the wrong box.
            person = User.objects.filter(email=email).first()
            detail = "" if person else "No account has that email"
            record("login_failed", person=person, address=address, detail=detail)
            if must_wait("login_account", email, address) or must_wait("login_address", address):
                record("login_limited", person=person, address=address)
            raise
        forget_tries("login_account", email, address)
        take_back_try("login_address", address)
        return data


class ResetForm(PasswordResetForm):
    """Django's own form, plus a limit, so nobody can flood someone's inbox."""

    def get_users(self, email):
        users = list(super().get_users(email))
        if not users:
            count_try("reset", email)  # the same work, so the time gives less away
        # Counted per account, because odd letters like "ſ" find the same person.
        # Quietly skipped after that: the page looks the same, so it gives no hint.
        return [user for user in users if count_try("reset", user.pk)]


class NameForm(forms.ModelForm):
    """
    The only part of an account that people can change themselves.

    The email and role aren't here on purpose, so sending them does nothing.
    """

    class Meta:
        model = User
        fields = ["full_name"]
        labels = {"full_name": "Your name"}
        help_texts = {"full_name": "People you chat with directly can see this."}
        widgets = {"full_name": forms.TextInput(attrs={"autocomplete": "name"})}

    def clean_full_name(self):
        name = self.cleaned_data["full_name"]
        return refuse_official_name(name) if self.instance.role == Role.STUDENT else name


class OwnPasswordForm(PasswordChangeForm):
    """Asks for the old password, with a limit on wrong ones."""

    def clean_old_password(self):
        # Someone at a computer that was left logged in can't keep guessing.
        if not count_try("old_password", self.user.pk):
            wait = settings.LIMITS["old_password"][1]
            raise forms.ValidationError(f"Too many tries. Wait {wait} minutes, then try again.")
        password = super().clean_old_password()
        forget_tries("old_password", self.user.pk)
        return password


class AdminAddUserForm(AdminUserCreationForm):
    """Used by admins, inside /admin/, to add someone with any role."""

    class Meta:
        model = User
        fields = ("email", "full_name", "role")
