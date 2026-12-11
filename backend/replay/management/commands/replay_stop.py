from replay.cli import ReplayCommand
from replay.storage import directory, session


class Command(ReplayCommand):
    help = 'Request a replay stop after a complete frame; never delete its lock or data.'

    def add_arguments(self, parser):
        parser.add_argument('--session', required=True)

    def handle(self, *args, **options):
        source = self.checked(session, options['session'])
        folder = directory(source.key)
        if (folder / 'RUNNING.lock').exists():
            (folder / 'stop.request').write_text('stop\n', encoding='utf-8')
        self.result({'session': source.key, 'state': 'stop_requested'})
