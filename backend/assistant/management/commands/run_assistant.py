from django.core.management.base import BaseCommand, CommandError
from assistant.runtime import run_assistant


class Command(BaseCommand):
    help = 'Run the independent evidence explanation service.'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true')
        parser.add_argument('--interval', type=float, default=2)

    def handle(self, *args, **options):
        try:
            run_assistant(options['once'], options['interval'])
        except ValueError as exc:
            raise CommandError(str(exc)) from None
