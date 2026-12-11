from django.core.management.base import BaseCommand, CommandError
from industrial.models import DataSource
from forecasting.models import ForecastTask
from forecasting.training import request_training

class Command(BaseCommand):
    help = 'Create three explicit public-data forecast tasks; never invent fault labels.'
    def add_arguments(self, parser):
        parser.add_argument('--source', required=True)
        parser.add_argument('--queue', action='store_true')
    def handle(self, *args, **options):
        try:
            source = DataSource.objects.get(key=options['source'])
        except DataSource.DoesNotExist:
            raise CommandError('source_not_found') from None
        preferred = ['steam_temperature_c', 'steam_pressure', 'steam_flow']
        points = list(source.points.filter(key__in=preferred).select_related('asset').order_by('key'))
        if not points:
            points = list(source.points.select_related('asset').order_by('id')[:3])
        for point in points:
            existing = ForecastTask.objects.filter(point=point).first()
            task = existing or ForecastTask.objects.create(point=point, name=point.name+' forecast')
            if options['queue']:
                request_training(task.pk)
            self.stdout.write(str(task.pk)+' '+point.key+' '+('existing' if existing else 'created'))
