from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from security.backups import restore_into, unlock


class Command(BaseCommand):
    help = "Bring a backup back, in a NEW database. Your current database stays as it is."

    def add_arguments(self, parser):
        parser.add_argument("file")
        parser.add_argument("new_database", help="For example: lostfound_restored")

    def handle(self, *args, file, new_database, **options):
        if not new_database.replace("_", "").isalnum():
            raise CommandError("Use only letters, numbers and _ in the new name.")
        dump, photos = unlock(file)
        restore_into(new_database, dump)
        added = 0
        for name, content in photos.items():
            photo = Path(settings.MEDIA_ROOT) / name
            if not photo.exists():  # never replace a photo that is still there
                photo.parent.mkdir(parents=True, exist_ok=True)
                photo.write_bytes(content)
                added += 1
        self.stdout.write(self.style.SUCCESS(f"Restored into {new_database}. {added} missing photos added."))
        self.stdout.write(f"To use it, set DB_NAME={new_database} in .env and restart the site.")
