from django.core.management.base import BaseCommand, CommandError

from security.backups import check_backup, saved_backups


class Command(BaseCommand):
    help = "Prove that a backup works, by restoring it into a temporary database."

    def add_arguments(self, parser):
        parser.add_argument("file", nargs="?", help="Leave this out to check the newest backup.")

    def handle(self, *args, file, **options):
        if file is None:
            backups = saved_backups()
            if not backups:
                raise CommandError("There are no backups yet. Make one with: manage.py backup")
            file = backups[0]
        self.stdout.write(f"Checking {file}")
        counts, problems = check_backup(file)
        self.stdout.write("Inside: " + ", ".join(f"{number} {name}" for name, number in counts.items()))
        if problems:
            raise CommandError("It can be restored, but:\n- " + "\n- ".join(problems))
        self.stdout.write(self.style.SUCCESS("This backup works. Your real data wasn't touched."))
