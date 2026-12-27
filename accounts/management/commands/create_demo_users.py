import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts.models import Role, User

# Two students and two staff, because nobody may claim their own post or decide
# about it.
DEMO_USERS = [
    ("student", Role.STUDENT),
    ("student2", Role.STUDENT),
    ("staff", Role.STAFF),
    ("staff2", Role.STAFF),
    ("admin", Role.ADMIN),
]


class Command(BaseCommand):
    help = "Create practice accounts for every role, using DEMO_PASSWORD from .env."

    def handle(self, *args, **options):
        # Practice accounts share one password, so never make them on a real site.
        if not settings.DEBUG:
            raise CommandError("Practice accounts are only allowed when DEBUG=True.")

        password = os.environ.get("DEMO_PASSWORD")
        if not password or password == "change-me":
            raise CommandError("Set your own DEMO_PASSWORD in the .env file first.")
        if not settings.ALLOWED_EMAIL_DOMAINS:
            raise CommandError("Set ALLOWED_EMAIL_DOMAINS in the .env file first.")

        for name, role in DEMO_USERS:
            email = f"demo.{name}@{settings.ALLOWED_EMAIL_DOMAINS[0]}"
            user = User.objects.filter(email=email).first() or User(email=email)
            user.full_name = f"Demo {name.title().replace('2', ' 2')}"
            user.role = role
            user.is_active = True
            user.set_password(password)
            user.save()
            self.stdout.write(f"{role.label}: {email}")
        self.stdout.write(self.style.SUCCESS("Ready. The password is DEMO_PASSWORD in .env."))
