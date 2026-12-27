from django.core.management.base import BaseCommand, CommandError

from security.audit import find_tampering
from security.backups import PROOF
from security.models import AuditEvent


class Command(BaseCommand):
    help = "Check that nobody changed the activity record, a claim or a chat message."

    def handle(self, *args, **options):
        problems = find_tampering(PROOF)
        if problems:
            raise CommandError("Something was changed:\n- " + "\n- ".join(problems))
        self.stdout.write(
            self.style.SUCCESS(f"All {AuditEvent.objects.count()} lines fit together. Nothing was changed.")
        )
