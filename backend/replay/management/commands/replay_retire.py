from django.core.management.base import CommandError
from replay.cli import ReplayCommand
from replay.storage import directory, session


class Command(ReplayCommand):
    help = 'Disable a stopped replay source while retaining every stored row.'

    def add_arguments(self, parser):
        parser.add_argument('--session', required=True)

    def handle(self, *args, **options):
        source = self.checked(session, options['session'])
        if (directory(source.key) / 'RUNNING.lock').exists():
            raise CommandError('stop_replay_and_wait_before_retiring')
        source.enabled = False
        source.save(update_fields=['enabled'])
        self.result({'session': source.key, 'state': 'retired'})
