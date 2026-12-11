from django.core.management.base import BaseCommand, CommandError
from forecasting.runtime import run_trainer

class Command(BaseCommand):
    help = 'Run the independent forecasting training queue worker.'
    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true')
        parser.add_argument('--interval', type=float, default=2)
    def handle(self, *args, **options):
        try:
            run_trainer(once=options['once'], interval_seconds=options['interval'])
        except ValueError as error:
            raise CommandError(str(error)) from None
