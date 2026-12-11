from django.core.management.base import BaseCommand, CommandError
from alerts.runtime import run_monitor


class Command(BaseCommand):
    help = "Monitor industrial observations independently of the calculation worker."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")
        parser.add_argument("--interval", type=float, default=2)

    def handle(self, *args, **options):
        try:
            run_monitor(once=options["once"], interval_seconds=options["interval"])
        except ValueError as error:
            raise CommandError(str(error)) from None
