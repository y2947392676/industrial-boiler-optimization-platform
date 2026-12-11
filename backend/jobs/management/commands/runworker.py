from django.core.management.base import BaseCommand, CommandError
from jobs.runtime import AlreadyRunning, run_worker


class Command(BaseCommand):
    help = "Run the single durable calculation worker (separate from the HTTP server)."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Recover unfinished work and process at most one queued job, then exit.")

    def handle(self, *args, **options):
        try:
            run_worker(once=options["once"])
        except AlreadyRunning as exc:
            raise CommandError(str(exc))
