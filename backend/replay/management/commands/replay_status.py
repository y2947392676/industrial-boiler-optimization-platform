from django.db.models import Max, Count
from industrial.models import DataSource, Observation
from replay.cli import ReplayCommand
from replay.storage import directory, read_json, session


class Command(ReplayCommand):
    help = 'Read replay progress without disclosing private configuration or tokens.'

    def add_arguments(self, parser):
        parser.add_argument('--session')

    def handle(self, *args, **options):
        sources = [self.checked(session, options['session'])] if options['session'] else DataSource.objects.filter(nature='replay').order_by('-id')
        self.result({'sessions': [{'session': source.key, 'enabled': source.enabled,
             'variant': source.metadata.get('variant'),
             'database': Observation.objects.filter(point__source=source).aggregate(rows=Count('id'), last=Max('sample_index')),
             'runtime': read_json(directory(source.key) / 'status.json')} for source in sources]})
