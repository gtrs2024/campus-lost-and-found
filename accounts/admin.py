from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.models import Group

from security.audit import record
from security.limits import address_of

from .forms import AdminAddUserForm
from .models import Role, User

admin.site.site_header = "Campus Lost and Found admin"
admin.site.site_title = "Lost and Found admin"
admin.site.index_title = "Manage the site"

# We use one simple "role" per person instead of Django's groups.
admin.site.unregister(Group)


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    add_form = AdminAddUserForm
    list_display = ("email", "full_name", "role", "is_active", "date_joined")
    list_filter = ("role", "is_active")
    search_fields = ("email", "full_name")
    ordering = ("email",)
    filter_horizontal = ()
    readonly_fields = ("last_login", "date_joined")
    fieldsets = (
        (None, {"fields": ("email", "full_name", "password")}),
        ("Access", {"fields": ("role", "is_active")}),
        ("Dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "email",
                    "full_name",
                    "role",
                    "usable_password",
                    "password1",
                    "password2",
                ),
            },
        ),
    )

    # Admins can't change their own role or block themselves. That way the site
    # always keeps at least one admin.
    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if obj is not None and obj == request.user:
            return (*fields, "role", "is_active")
        return fields

    # Everything an admin does to an account goes in the activity record.
    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)

        def note(action, detail=""):
            record(
                action, actor=request.user, person=obj, detail=detail, address=address_of(request)
            )

        if not change:
            note("account_created", f"as {obj.get_role_display()}")
            return
        if "role" in form.changed_data:
            note("role_changed", f"{Role(form.initial['role']).label} to {obj.get_role_display()}")
        if "is_active" in form.changed_data:
            note("account_unblocked" if obj.is_active else "account_blocked")
        if {"email", "full_name"} & set(form.changed_data):
            note("account_edited")

    def user_change_password(self, request, id, form_url=""):
        before = User.objects.filter(pk=id).values_list("password", flat=True).first()
        response = super().user_change_password(request, id, form_url)
        person = User.objects.filter(pk=id).first()
        if person and person.password != before:
            record("password_set", actor=request.user, person=person, address=address_of(request))
        return response

    # Accounts are blocked (untick "Active"), never deleted. Deleting would lose
    # records, and Django's delete page lists what someone posted and claimed,
    # which is none of an admin's business.
    def has_delete_permission(self, request, obj=None):
        return False
