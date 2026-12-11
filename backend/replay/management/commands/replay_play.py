from replay.cli import ReplayCommand
from replay.player import play


class Command(ReplayCommand):
    help = 'Feed historical records to the loopback token-authenticated HTTP ingestion endpoint.'

    def add_arguments(self, parser):
        parser.add_argument('--session', required=True)
        parser.add_argument('--speed', type=float, default=10)

    def handle(self, *args, **options):
        self.result(self.checked(play, options['session'], options['speed']))
