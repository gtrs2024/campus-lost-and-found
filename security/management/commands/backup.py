from django.conf import settings
from django.core.management.base import BaseCommand

from security.backups import make_backup


class Command(BaseCommand):
    help = "Save the database and photos in one locked file."

    def handle(self, *args, **options):
        file = make_backup()
        self.stdout.write(self.style.SUCCESS(f"Saved {file}"))
        self.stdout.write(
            f"The newest {settings.BACKUPS_TO_KEEP} are kept. Copy this file to another place too, "
            "such as a USB stick: a backup on the same computer is lost together with it."
        )
