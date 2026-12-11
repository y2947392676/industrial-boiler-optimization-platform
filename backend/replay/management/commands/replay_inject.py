from replay.cli import ReplayCommand
from replay.faults import TYPES
from replay.player import inject


class Command(ReplayCommand):
    help = 'Append a reproducible labelled synthetic fault; no change to original data.'

    def add_arguments(self, parser):
        parser.add_argument('--session', required=True)
        parser.add_argument('--type', choices=TYPES, required=True)
        parser.add_argument('--point', required=True)
        parser.add_argument('--length', type=int)
        parser.add_argument('--magnitude', type=float)

    def handle(self, *args, **options):
        self.result(self.checked(inject, options['session'], options['type'], options['point'],
                                 length=options['length'], magnitude=options['magnitude']))
