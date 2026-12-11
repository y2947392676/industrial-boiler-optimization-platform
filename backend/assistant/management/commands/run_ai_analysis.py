import json
from pathlib import Path
from django.core.management.base import BaseCommand, CommandError
from alerts.models import AlertEpisode
from forecasting.models import ForecastEpisode
from assistant.service import enqueue


class Command(BaseCommand):
    help = 'Manually queue source events for evaluation; the assistant executes sequentially under the daily cap.'

    def add_arguments(self, parser):
        parser.add_argument('--source', required=True)
        parser.add_argument('--language', choices=('zh', 'en', 'ru'), default='zh')
        parser.add_argument('--limit', type=int, default=200)
        parser.add_argument('--manifest', help='New file freezing the analysis cohort; refuses existing files.')

    def handle(self, *args, **options):
        if not 1 <= options['limit'] <= 1000:
            raise CommandError('invalid_limit')
        manifest = Path(options['manifest']) if options['manifest'] else None
        if manifest and manifest.exists():
            raise CommandError('cohort_manifest_already_exists')
        queued = []
        for kind, model in [('rule', AlertEpisode), ('forecast', ForecastEpisode)]:
            for ident in model.objects.filter(source__key=options['source']).order_by('id').values_list('id', flat=True)[:options['limit']-len(queued)]:
                row, _ = enqueue(kind, ident, options['language'])
                queued.append(row.pk)
            if len(queued) >= options['limit']:
                break
        if manifest:
            manifest.parent.mkdir(parents=True, exist_ok=True)
            with manifest.open('x', encoding='utf-8') as stream:
                json.dump({'source_key': options['source'], 'language': options['language'], 'analysis_ids': queued}, stream, ensure_ascii=False, indent=2)
        self.stdout.write('queued_analysis_ids='+','.join(map(str, queued)))
