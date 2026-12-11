import json
from datetime import date

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Max, Min
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from industrial.models import DataSource, Observation
from alerts import detectors
from alerts.models import WarningRule

LABELS = {'frozen': 'frozen value', 'volatility': 'short-term variation', 'jump': 'single-step change', 'pair': 'relationship'}


class Command(BaseCommand):
    help = ('Calibrate signal-pattern detector rules for one source on a clean training segment. '
            'Dry run by default; --apply creates rules that do not exist yet. The training segment '
            'must be data the operator accepts as normal; thresholds are 25 % above its largest statistic.')

    def add_arguments(self, parser):
        parser.add_argument('--source', required=True)
        parser.add_argument('--train-end', type=int, help='Exclusive end sample index of the clean segment (default: middle of the source)')
        parser.add_argument('--train-until', help='For time-stamped live sources: end of the clean segment, ISO time with zone (default: middle)')
        parser.add_argument('--kinds', default=','.join(detectors.KINDS))
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--disabled', action='store_true', help='Create the rules disabled for review')

    def handle(self, *args, **options):
        source = DataSource.objects.filter(key=options['source']).first()
        if source is None:
            raise CommandError('source_not_found')
        kinds = [kind for kind in options['kinds'].split(',') if kind]
        if set(kinds) - set(detectors.KINDS):
            raise CommandError('unknown_detector_kind')
        bounds = Observation.objects.filter(point__source=source, sample_index__isnull=False).aggregate(low=Min('sample_index'), high=Max('sample_index'))
        points = list(source.points.select_related('asset').order_by('key'))
        series = {}
        if bounds['high'] is not None:
            low = bounds['low']
            end = options['train_end'] if options['train_end'] is not None else low + (bounds['high'] - low + 1) // 2
            if not low < end <= bounds['high'] + 1:
                raise CommandError('invalid_train_end')
            for point in points:
                values = [None] * (end - low)
                for index, value, quality in Observation.objects.filter(point=point, sample_index__gte=low, sample_index__lt=end).values_list('sample_index', 'value', 'quality'):
                    values[index - low] = value if quality == Observation.Quality.GOOD else None
                series[point.key] = values
            train = [low, end]
        else:
            # Time-stamped (live) history: one row per timestamp seen on any point, so points sharing
            # gateway cycles line up; a point without a reading at that time gets a gap.
            times = Observation.objects.filter(point__source=source, observed_at__isnull=False).aggregate(low=Min('observed_at'), high=Max('observed_at'))
            if times['high'] is None:
                raise CommandError('The source has no history to calibrate on')
            until = parse_datetime(options['train_until']) if options['train_until'] else times['low'] + (times['high'] - times['low']) / 2
            if until is None or timezone.is_naive(until) or not times['low'] < until:
                raise CommandError('invalid_train_until (ISO time with a time zone, after the first reading)')
            readings = {point.key: {at: (value if quality == Observation.Quality.GOOD else None) for at, value, quality in
                                    Observation.objects.filter(point=point, observed_at__isnull=False, observed_at__lt=until)
                                    .values_list('observed_at', 'value', 'quality')} for point in points}
            stamps = sorted(set().union(*readings.values()))
            series = {key: [found.get(at) for at in stamps] for key, found in readings.items()}
            train = [times['low'].isoformat(), until.isoformat()]
        calibration = {'source': source.key, 'train': train, 'method': 'max over clean segment x %.2f' % detectors.MARGIN,
                       'calibrated_on': date.today().isoformat()}
        plan, unsuitable, existing = [], [], []
        for point in points:
            for kind in [kind for kind in kinds if kind != 'pair']:
                config = detectors.calibrate(kind, series[point.key])
                if config is None:
                    unsuitable.append({'kind': kind, 'point': point.key})
                elif WarningRule.objects.filter(point=point, kind=kind).exists():
                    existing.append({'kind': kind, 'point': point.key})
                else:
                    plan.append((point, None, kind, config))
        if 'pair' in kinds:
            for i, point in enumerate(points):
                for other in points[i + 1:]:
                    if other.asset_id != point.asset_id:
                        continue
                    config = detectors.calibrate('pair', series[point.key], series[other.key])
                    if config is None:
                        continue
                    if WarningRule.objects.filter(point=point, partner=other, kind='pair').exists():
                        existing.append({'kind': 'pair', 'point': point.key, 'partner': other.key})
                    else:
                        plan.append((point, other, 'pair', config))
        summary = {'mode': 'apply' if options['apply'] else 'dry_run', 'source': source.key, 'train': train,
                   'create': [{'kind': kind, 'point': point.key, 'partner': other.key if other else None,
                               'threshold': config.get('threshold', config.get('min_run'))} for point, other, kind, config in plan],
                   'unsuitable': unsuitable, 'existing': existing}
        if options['apply']:
            with transaction.atomic():
                for point, other, kind, config in plan:
                    rule = WarningRule(name=point.name + ' · ' + LABELS[kind] + (' · ' + other.name if other else ''), point=point, partner=other,
                                       kind=kind, min_consecutive=1, enabled=not options['disabled'],
                                       config={**config, 'calibration': calibration, 'clear_consecutive': detectors.WINDOW},
                                       description='Calibrated signal-pattern check; an alarm is a data pattern to review, not a confirmed equipment fault.')
                    rule.full_clean()
                    rule.save()
        self.stdout.write(json.dumps(summary, ensure_ascii=False))
