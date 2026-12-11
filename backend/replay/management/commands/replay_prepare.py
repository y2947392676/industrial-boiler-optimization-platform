from replay.cli import ReplayCommand
from replay.prepare import prepare


class Command(ReplayCommand):
    help = 'Create a new historical replay source, copy seed, and wait for frozen models.'

    def add_arguments(self, parser):
        parser.add_argument('--variant', choices=('clean', 'demo', 'faults'), required=True)
        parser.add_argument('--plan')
        parser.add_argument('--train-end', type=int, default=43200)
        parser.add_argument('--play-start', type=int, default=45540)
        parser.add_argument('--play-end', type=int)
        parser.add_argument('--wait', type=int, default=600)

    def handle(self, *args, **options):
        source = self.checked(prepare, **{key: options[key] for key in (
            'variant', 'plan', 'train_end', 'play_start', 'play_end', 'wait')})
        self.result({'session': source.key, 'nature': 'replay', 'variant': source.metadata['variant'],
                     'state': 'prepared', 'train_end': source.metadata['train_end']})
