from replay.cli import ReplayCommand
from replay.evaluation import evaluate


class Command(ReplayCommand):
    help = 'Read completed clean/faults replays; export recomputable metrics, report and PNG figures.'

    def add_arguments(self, parser):
        parser.add_argument('--session', required=True)
        parser.add_argument('--baseline', required=True)
        parser.add_argument('--out', required=True)

    def handle(self, *args, **options):
        self.result(self.checked(evaluate, options['session'], options['baseline'], options['out']))
