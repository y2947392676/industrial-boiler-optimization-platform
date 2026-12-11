import json
from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from forecasting.models import ForecastEpisode, ForecastRun, ForecastTask

REPEATABLE = ('data_unchanged', 'data_stale', 'clock_skew')


def streaks(rows, protected):
    """Groups of consecutive identical no-new-position checks; protected rows are never merged away."""
    group = []
    for row in rows:
        key = (row['status'], row['model_id'], (row['data_position'] or {}).get('observation_id'))
        origin = (row['evidence'] or {}).get('forecast_origin_run_id')
        if group and row['status'] in REPEATABLE and row['id'] not in protected and key == group[0]['key'] \
                and origin == group[0]['origin']:
            group.append({**row, 'key': key})
            continue
        if len(group) > 1:
            yield group
        group = [{**row, 'key': key, 'origin': (row['evidence'] or {}).get('forecast_origin_run_id') or row['id']}] \
            if row['status'] in REPEATABLE else []
    if len(group) > 1:
        yield group


class Command(BaseCommand):
    help = ('Merge consecutive identical no-new-data forecast checks into one counted run. '
            'Dry run by default; --apply on MySQL requires a managed backup made in the last 24 hours.')

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--task', type=int)
        parser.add_argument('--confirm-backup', help='Managed backup .sql made in the last 24 hours (required with --apply on MySQL)')

    def handle(self, *args, **options):
        if options['apply'] and connection.vendor == 'mysql':
            backup = Path(options['confirm_backup'] or '')
            try:
                manifest = json.loads(backup.with_suffix('.manifest.json').read_text(encoding='utf-8'))
                created = datetime.fromisoformat(manifest['created_at'])
            except (OSError, ValueError, KeyError, TypeError):
                raise CommandError('--confirm-backup must name a managed backup with its manifest') from None
            if manifest.get('filename') != backup.name or datetime.now(dt_timezone.utc) - created > timedelta(hours=24):
                raise CommandError('The backup must match its manifest and be less than 24 hours old')
        tasks = ForecastTask.objects.order_by('id')
        if options['task']:
            tasks = tasks.filter(pk=options['task'])
        protected = set()
        for field in ('trigger_run_id', 'last_run_id', 'recovered_run_id'):
            protected.update(value for value in ForecastEpisode.objects.values_list(field, flat=True) if value)
        summary = {'mode': 'apply' if options['apply'] else 'dry_run', 'tasks': 0, 'groups': 0, 'rows_removed': 0}
        for task_id in tasks.values_list('id', flat=True):
            rows = list(ForecastRun.objects.filter(task_id=task_id).order_by('id').values(
                'id', 'status', 'model_id', 'data_position', 'evidence', 'checked_at'))
            # A run named as another run's forecast origin stays, so saved forecasts keep their source.
            referenced = protected | {(row['evidence'] or {}).get('forecast_origin_run_id') for row in rows}
            groups = list(streaks(rows, referenced))
            summary['tasks'] += 1
            summary['groups'] += len(groups)
            summary['rows_removed'] += sum(len(group) - 1 for group in groups)
            if not options['apply'] or not groups:
                continue
            with transaction.atomic():
                for group in groups:
                    first, last = group[0], group[-1]
                    count = sum((row['evidence'] or {}).get('repeat_count', 1) for row in group)
                    evidence = dict(first['evidence'] or {}, repeat_count=count,
                                    first_checked_at=(first['evidence'] or {}).get('first_checked_at') or first['checked_at'].isoformat(),
                                    last_repeat_at=last['checked_at'].isoformat(), compacted=True)
                    ForecastRun.objects.filter(pk=first['id']).update(checked_at=last['checked_at'], evidence=evidence)
                    ForecastRun.objects.filter(pk__in=[row['id'] for row in group[1:]]).delete()
        self.stdout.write(json.dumps(summary))
