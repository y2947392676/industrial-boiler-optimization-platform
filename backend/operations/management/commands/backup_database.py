import json
from django.core.management.base import BaseCommand, CommandError
from operations.backup import create_backup, restore_backup


class Command(BaseCommand):
    help = "Back up the configured SQLite/MySQL database. Restore requires stopped services and retains a prior backup."

    def add_arguments(self, parser):
        parser.add_argument("--directory")
        parser.add_argument("--restore")
        parser.add_argument("--destination", help="Explicit SQLite path, or the exact configured MySQL database name.")

    def handle(self, *args, **options):
        try:
            if options["restore"]:
                if not options["destination"]:
                    raise ValueError("--destination is required for explicit restore")
                result = restore_backup(options["restore"], options["destination"])
            else:
                result = create_backup(directory=options["directory"])
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(result, ensure_ascii=False, indent=2))
