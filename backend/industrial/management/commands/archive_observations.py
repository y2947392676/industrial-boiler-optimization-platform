"""Keep raw readings of live sources for a limited time; archive older ones as one-minute summaries (2026-11-08).

    manage.py archive_observations --source <key> [--keep-days 90] [--archive-dir data/archive]           (dry run)
    manage.py archive_observations --source <key> --apply [--confirm-backup backups/boiler-mysql-....sql]

For every UTC day older than the cutoff, each point's readings are reduced to one row per minute
(count, good count, mean, min, max, first and last value), written to <archive-dir>/<source>/<day>.csv.gz
with a .manifest.json (SHA-256, row counts), and only then deleted from the database, one day at a time.
Only live sources are handled: imported public data and replays are reference data and stay untouched.
Without a schema change, archived minutes are files for offline analysis; the trend page shows what is
still in the database. On MySQL --apply needs a managed backup made in the last 24 hours, as for
compact_forecast_runs.
"""
import csv
import gzip
import hashlib
import io
import json
import math
from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from industrial.models import DataSource, Observation

FIELDS = ('point_key', 'minute_utc', 'count', 'good', 'mean', 'min', 'max', 'first', 'last')


def check_backup(path_text):
    backup = Path(path_text or '')
    try:
        manifest = json.loads(backup.with_suffix('.manifest.json').read_text(encoding='utf-8'))
        created = datetime.fromisoformat(manifest['created_at'])
    except (OSError, ValueError, KeyError, TypeError):
        raise CommandError('--confirm-backup must name a managed backup with its manifest') from None
    if manifest.get('filename') != backup.name or datetime.now(dt_timezone.utc) - created > timedelta(hours=24):
        raise CommandError('The backup must match its manifest and be less than 24 hours old')


def summarize(rows):
    """rows: (point_key, observed_at, value, quality) ordered by point and time -> one dict per point and minute."""
    out, current = [], None
    for key, stamp, value, quality in rows:
        minute = stamp.astimezone(dt_timezone.utc).replace(second=0, microsecond=0)
        if current is None or current['point_key'] != key or current['minute_utc'] != minute:
            if current:
                out.append(current)
            current = {'point_key': key, 'minute_utc': minute, 'count': 0, 'good': 0, 'sum': 0., 'min': None, 'max': None, 'first': None, 'last': None}
        current['count'] += 1
        if quality == Observation.Quality.GOOD and value is not None and math.isfinite(value):
            current['good'] += 1
            current['sum'] += value
            current['min'] = value if current['min'] is None else min(current['min'], value)
            current['max'] = value if current['max'] is None else max(current['max'], value)
            current['first'] = value if current['first'] is None else current['first']
            current['last'] = value
    if current:
        out.append(current)
    for row in out:
        row['mean'] = row.pop('sum') / row['good'] if row['good'] else None
    return out


class Command(BaseCommand):
    help = 'Archive raw readings of a live source older than --keep-days as one-minute summaries, then delete them. Dry run by default.'

    def add_arguments(self, parser):
        parser.add_argument('--source', required=True)
        parser.add_argument('--keep-days', type=int, default=90)
        parser.add_argument('--archive-dir', default=None)
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--confirm-backup', help='Managed backup .sql made in the last 24 hours (required with --apply on MySQL)')

    def handle(self, *args, **options):
        if not 7 <= options['keep_days'] <= 3650:
            raise CommandError('--keep-days must be between 7 and 3650')
        source = DataSource.objects.filter(key=options['source']).first()
        if source is None:
            raise CommandError('Unknown source')
        if source.nature != DataSource.Nature.LIVE:
            raise CommandError('Only live sources are archived; imported and replayed data are reference data')
        if options['apply'] and connection.vendor == 'mysql':
            check_backup(options['confirm_backup'])
        archive = Path(options['archive_dir'] or Path(settings.PROJECT_DIR) / 'data' / 'archive') / source.key
        cutoff = (datetime.now(dt_timezone.utc) - timedelta(days=options['keep_days'])).replace(hour=0, minute=0, second=0, microsecond=0)
        old = Observation.objects.filter(point__source=source, observed_at__lt=cutoff)
        first = old.order_by('observed_at').values_list('observed_at', flat=True).first()
        summary = {'mode': 'apply' if options['apply'] else 'dry_run', 'source': source.key, 'cutoff_utc': cutoff.isoformat(),
                   'raw_rows_before_cutoff': old.count(), 'days': [], 'archive_dir': str(archive)}
        day = first.astimezone(dt_timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) if first else cutoff
        while day < cutoff:
            end = day + timedelta(days=1)
            rows_query = Observation.objects.filter(point__source=source, observed_at__gte=day, observed_at__lt=end)
            raw = rows_query.count()
            if raw:
                entry = {'day': day.date().isoformat(), 'raw_rows': raw}
                if options['apply']:
                    entry.update(self.archive_day(archive, source, day, rows_query))
                summary['days'].append(entry)
            day = end
        self.stdout.write(json.dumps(summary, ensure_ascii=False))

    def archive_day(self, archive, source, day, rows_query):
        rows = rows_query.order_by('point__key', 'observed_at', 'id').values_list('point__key', 'observed_at', 'value', 'quality').iterator(chunk_size=20000)
        minutes = summarize(rows)
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator='\n')
        writer.writerow(FIELDS)
        for row in minutes:
            writer.writerow([row['point_key'], row['minute_utc'].isoformat(), row['count'], row['good']] +
                            ['' if row[k] is None else repr(float(row[k])) for k in ('mean', 'min', 'max', 'first', 'last')])
        data = gzip.compress(buffer.getvalue().encode('utf-8'), mtime=0)
        archive.mkdir(parents=True, exist_ok=True)
        name, part = day.date().isoformat(), 0
        while (archive / f'{name}{"" if not part else f".part{part}"}.csv.gz').exists():
            part += 1
        target = archive / f'{name}{"" if not part else f".part{part}"}.csv.gz'
        temporary = target.with_suffix('.tmp')
        temporary.write_bytes(data)
        temporary.replace(target)
        raw = sum(row['count'] for row in minutes)
        manifest = {'source': source.key, 'day_utc': name, 'file': target.name, 'sha256': hashlib.sha256(data).hexdigest(),
                    'raw_rows': raw, 'minute_rows': len(minutes), 'points': sorted({row['point_key'] for row in minutes}),
                    'created_at': datetime.now(dt_timezone.utc).isoformat(), 'fields': list(FIELDS),
                    'note': 'One-minute summaries of raw readings deleted from the database after this file was written.'}
        target.with_name(target.name.replace('.csv.gz', '.manifest.json')).write_text(json.dumps(manifest, indent=1), encoding='utf-8')
        if hashlib.sha256(target.read_bytes()).hexdigest() != manifest['sha256']:
            raise CommandError('Archive file check failed; nothing deleted for ' + name)
        with transaction.atomic():
            deleted, _ = rows_query.delete()
        return {'file': target.name, 'minute_rows': len(minutes), 'deleted': deleted, 'bytes': len(data)}
