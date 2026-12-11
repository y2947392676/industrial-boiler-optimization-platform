"""Optimization advice APIs. Results are advice for an operator; nothing here writes to a control system."""
import json
import threading
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from django.core.exceptions import RequestDataTooBig
from django.db import transaction
from django.db.models import Max
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from operations.audit import record_event
from operations.permissions import require_roles, role_for
from . import accounting, chain, commitment, curves, heatloss, implementation, plantconfig
from . import demand as steam_demand
from .models import Implementation, PlantConfiguration, Recommendation

REPORT = Path(__file__).resolve().parents[2] / 'data' / 'models' / 'steamgen_mpc_v3.json'
# Model-mismatch watchdog results (2026-11-08), kept apart so the frozen v3 comparison stays unchanged.
SUPERVISED = REPORT.with_name('steamgen_mpc_supervised_v1.json')
REJECT_REASONS = ('equipment_not_ready', 'demand_differs', 'operating_rule', 'curve_doubt', 'other')
BUSY = threading.BoundedSemaphore(2)
ADVISORY = {'advisory_only': True, 'writes_to_control_system': False}


class InputError(ValueError):
    def __init__(self, code, status=400, detail=None):
        self.code, self.status, self.detail = code, status, detail
        super().__init__(code)


def _body(request, limit=65536):
    if len(request.body) > limit:
        raise RequestDataTooBig()
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        raise InputError('invalid_json') from None
    if not isinstance(data, dict):
        raise InputError('object_required')
    return data


def _respond(view):
    def wrapped(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except InputError as exc:
            body = {'error': exc.code}
            if exc.detail:
                body['detail'] = exc.detail
            return JsonResponse(body, status=exc.status)
        except RequestDataTooBig:
            return JsonResponse({'error': 'payload_too_large'}, status=413)
    wrapped.__name__ = view.__name__
    return wrapped


def _config_row(row):
    return {'key': row.key, 'version': row.version, 'name': row.name, 'basis': row.basis, 'fingerprint': row.fingerprint,
            'boilers': len(row.payload.get('boilers', [])), 'note': row.note, 'created_at': row.created_at.isoformat(),
            'created_by': row.created_by.username if row.created_by else None, 'preset': False}


def _preset_row(key):
    data = plantconfig.preset(key)
    return {'key': key, 'version': 0, 'name': data['name'], 'basis': data['basis'], 'fingerprint': plantconfig.fingerprint(data),
            'boilers': len(data['boilers']), 'note': data['note'], 'created_at': None, 'created_by': None, 'preset': True}


def _resolve(key, version=None, request=None):
    """Configuration payload and (version, fingerprint); presets have version 0 and are visible to everyone."""
    if key in plantconfig.PRESETS and not version:
        data = plantconfig.preset(key)
        return data, 0
    if request is not None and not role_for(request.user):
        raise InputError('authentication_required', 401)
    query = PlantConfiguration.objects.filter(key=key)
    row = query.filter(version=version).first() if version else query.order_by('-version').first()
    if row is None:
        raise InputError('config_not_found', 404)
    return plantconfig.validate(row.payload), row.version


@require_http_methods(['GET', 'POST'])
@_respond
def configs(request):
    if request.method == 'GET':
        rows = [_preset_row(key) for key in plantconfig.PRESETS]
        if role_for(request.user):
            latest = PlantConfiguration.objects.values('key').annotate(v=Max('version'))
            wanted = {(item['key'], item['v']) for item in latest}
            rows += [_config_row(row) for row in PlantConfiguration.objects.select_related('created_by').order_by('key', '-version')
                     if (row.key, row.version) in wanted]
        return JsonResponse({'configs': rows, 'curve_sources': list(plantconfig.CURVE_SOURCES)})
    return _save_config(request)


@require_roles('admin')
def _save_config(request):
    data = _body(request)
    try:
        config = plantconfig.validate(data.get('config'))
    except plantconfig.ConfigError as exc:
        raise InputError('invalid_config', detail=exc.errors) from None
    if config['key'] in plantconfig.PRESETS:
        raise InputError('preset_key_reserved')
    note = str(data.get('note', ''))[:500]
    with transaction.atomic():
        current = PlantConfiguration.objects.select_for_update().filter(key=config['key']).aggregate(v=Max('version'))['v'] or 0
        row = PlantConfiguration.objects.create(key=config['key'], version=current + 1, name=config['name'], basis=str(config.get('basis', ''))[:40],
                                                payload=config, fingerprint=plantconfig.fingerprint(config), note=note, created_by=request.user)
    record_event(request.user, 'optimization.config_saved', '%s v%d' % (row.key, row.version), {'fingerprint': row.fingerprint, 'boilers': len(config['boilers'])})
    return JsonResponse(_config_row(row), status=201)


@require_http_methods(['GET'])
@_respond
def config_detail(request, key):
    try:
        version = int(request.GET['version']) if request.GET.get('version') else None
    except ValueError:
        raise InputError('invalid_version') from None
    data, version = _resolve(key, version, request)
    return JsonResponse({'key': key, 'version': version, 'fingerprint': plantconfig.fingerprint(data), 'config': data})


@require_http_methods(['POST'])
@_respond
def fit_curve(request):
    data = _body(request)
    try:
        fit = curves.fit_from_points(data.get('points'), data.get('stated_sigma'), data.get('reference', ''))
    except ValueError as exc:
        raise InputError('invalid_points', detail=[str(exc)]) from None
    return JsonResponse({'fit': fit, 'config_curve': curves.to_config_curve(fit)})


def _summary(result):
    """What the page and the decision log need; schedules are kept, solver internals are not repeated."""
    best = result['optimized']
    keep = ('status', 'fuel_total', 'fuel_running', 'fuel_startup', 'starts', 'shortfall_t', 'excess_t', 'unserved_t', 'reserve_short_th', 'violations', 'schedule',
            'solve_seconds', 'mip_gap', 'segments', 'binaries', 'convex_curves', 'fuel_unit', 'period_h', 'demand')
    out = {'optimized': {k: best[k] for k in keep if k in best}, 'config': result.get('config'), 'notes': result.get('notes', []), **ADVISORY}
    out['baselines'] = {kind: {k: value[k] for k in ('fuel_total', 'starts', 'shortfall_t', 'excess_t', 'violations', 'schedule') if k in value}
                        for kind, value in result.get('baselines', {}).items()}
    out['uncertainty'] = {kind: {'samples': value['samples'], 'curves_with_uncertainty': value['curves_with_uncertainty'], **value['against']['optimized']}
                          for kind, value in result.get('uncertainty', {}).items()}
    return out


@lru_cache(maxsize=4)
def _example(key):
    config = plantconfig.preset(key)
    capacity = sum(b['capacity_tph'] for b in config['boilers'])
    demand = [round(f * capacity, 2) for f in commitment.EXAMPLE_DAY]
    return {'request': {'config_key': key, 'demand': demand, 'period_h': 1.0, 'demand_basis': 'assumed teaching day profile'},
            **_summary(commitment.recommend(config, demand, 1.0, 20.0))}


@require_http_methods(['GET'])
@_respond
def example(request):
    key = request.GET.get('config', 'teaching-3')
    if key not in plantconfig.PRESETS:
        raise InputError('config_not_found', 404)
    return JsonResponse(_example(key))


def _demand(data):
    demand, period = data.get('demand'), data.get('period_h', 1.0)
    if not isinstance(demand, list) or not 1 <= len(demand) <= commitment.MAX_PERIODS or not all(
            isinstance(v, (int, float)) and not isinstance(v, bool) for v in demand):
        raise InputError('invalid_demand')
    if isinstance(period, bool) or not isinstance(period, (int, float)) or not 0.25 <= period <= 4:
        raise InputError('invalid_period')
    return [float(v) for v in demand], float(period)


def _checks(data, length):
    """Optional demand curves to test the plan against (forecast upper bound, actual demand), same length as the demand."""
    checks = data.get('checks') or {}
    if not isinstance(checks, dict) or set(checks) - {'upper', 'actual'}:
        raise InputError('invalid_checks')
    out = {}
    for name, values in checks.items():
        if values is None:
            continue
        if not isinstance(values, list) or len(values) != length or not all(
                isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 5000 for v in values):
            raise InputError('invalid_checks')
        out[name] = [float(v) for v in values]
    return out


def _basis(data):
    basis = data.get('demand_basis', '')
    if not isinstance(basis, str) or len(basis) > 200:
        raise InputError('invalid_demand_basis')
    return basis.strip()


@require_http_methods(['POST'])
@_respond
def run_commitment(request):
    data = _body(request)
    key = data.get('config_key')
    if not isinstance(key, str):
        raise InputError('config_not_found', 404)
    config, version = _resolve(key, data.get('config_version'), request)
    demand, period = _demand(data)
    checks, basis = _checks(data, len(demand)), _basis(data)
    if not BUSY.acquire(blocking=False):
        raise InputError('optimizer_busy', 429)
    try:
        result = commitment.recommend(config, demand, period, 10.0)
    except ValueError as exc:
        raise InputError('invalid_request', detail=[str(exc)]) from None
    finally:
        BUSY.release()
    if result['optimized'].get('status') == 'no_solution':
        raise InputError('no_solution', 422)
    summary = {'request': {'config_key': key, 'config_version': version, 'demand': demand, 'period_h': period}, **_summary(result)}
    if basis:
        summary['request']['demand_basis'] = basis
    if checks:
        # Online capacity of the advised on/off plan against other demand curves (e.g. the forecast's upper bound).
        summary['checks'] = {name: steam_demand.capacity_shortfall(config, result['optimized']['schedule'], values, period)
                             for name, values in checks.items()}
        summary['request']['checks'] = checks
    if data.get('save'):
        horizon = timedelta(hours=min(len(demand) * period, 24))
        row = Recommendation.objects.create(
            config_key=key, config_version=version, config_fingerprint=plantconfig.fingerprint(config), request=summary['request'],
            result=summary, fuel_optimized=summary['optimized']['fuel_total'], fuel_reference=summary['baselines']['all_on']['fuel_total'],
            valid_until=timezone.now() + horizon, created_by=request.user)
        record_event(request.user, 'optimization.recommendation_created', str(row.pk), {'config': key, 'version': version, 'periods': len(demand)})
        summary['recommendation'] = _recommendation(row)
    return JsonResponse(summary)


@require_http_methods(['POST'])
@_respond
def run_chain(request):
    """Read-only decision chain on one configuration (stage 2, 2026-11-20): unit commitment, hand-off, allocation of
    every period among the boilers the plan keeps on, the three-objective view of one period, and the plan payload for
    the dynamic check. Nothing is saved; saving advice stays with POST commitment/ (save=true)."""
    data = _body(request)
    key = data.get('config_key')
    if not isinstance(key, str):
        raise InputError('config_not_found', 404)
    config, version = _resolve(key, data.get('config_version'), request)
    demand, period = _demand(data)
    tri_period = data.get('tri_period', 0)
    if isinstance(tri_period, bool) or not isinstance(tri_period, int) or not 0 <= tri_period < len(demand):
        raise InputError('invalid_tri_period')
    if not BUSY.acquire(blocking=False):
        raise InputError('optimizer_busy', 429)
    try:
        result = chain.run(config, version, demand, period, tri_period=tri_period, now=timezone.now())
    except chain.ChainError:
        raise InputError('no_solution', 422) from None
    except ValueError as exc:
        raise InputError('invalid_request', detail=[str(exc)]) from None
    finally:
        BUSY.release()
    summary = _summary(result.pop('recommendation'))
    return JsonResponse({'request': {'config_key': key, 'config_version': version, 'demand': demand, 'period_h': period, 'tri_period': tri_period},
                         'commitment': summary, **result, **ADVISORY})


def _recommendation(row, full=False):
    now = timezone.now()
    status = row.status if row.status != Recommendation.Status.PENDING or row.valid_until > now else 'expired'
    out = {'id': row.pk, 'kind': row.kind, 'config_key': row.config_key, 'config_version': row.config_version, 'status': status,
           'fuel_optimized': row.fuel_optimized, 'fuel_reference': row.fuel_reference,
           'saving_vs_reference': round(row.fuel_reference - row.fuel_optimized, 3), 'periods': len(row.request.get('demand', [])),
           'period_h': row.request.get('period_h'), 'created_at': row.created_at.isoformat(), 'valid_until': row.valid_until.isoformat(),
           'created_by': row.created_by.username if row.created_by else None,
           'decided_by': row.decided_by.username if row.decided_by else None, 'decided_at': row.decided_at.isoformat() if row.decided_at else None,
           'decision_reason': row.decision_reason, 'decision_note': row.decision_note, **ADVISORY}
    # What the plan leaves uncovered, so the page can show gaps without opening each record (3.4, 2026-11-23).
    best = (row.result or {}).get('optimized', {})
    out['gaps'] = {'solver_status': best.get('status'), 'shortfall_t': best.get('shortfall_t'), 'reserve_short_th': best.get('reserve_short_th'),
                   'violations': len(best.get('violations') or [])}
    out['demand_basis'] = row.request.get('demand_basis')
    try:
        impl = row.implementation          # loaded with select_related in the list view
    except Implementation.DoesNotExist:
        impl = None
    out['implementation'] = implementation.implementation_json(impl, full=full)
    if full:
        out['result'] = row.result
    return out


def adoption_stats():
    """How saved advice was used (2026-11-08). Savings are the model's own estimates for the accepted plans,
    against the all-on and fixed-order practices computed in the same run; nothing is checked against meters."""
    now = timezone.now()
    rows = list(Recommendation.objects.values('status', 'valid_until', 'decision_reason', 'fuel_optimized', 'fuel_reference', 'result'))
    accepted = [row for row in rows if row['status'] == Recommendation.Status.ACCEPTED]
    rejected = [row for row in rows if row['status'] == Recommendation.Status.REJECTED]
    expired = sum(1 for row in rows if row['status'] == Recommendation.Status.PENDING and row['valid_until'] <= now)
    closed = len(accepted) + len(rejected) + expired
    reasons = {}
    for row in rejected:
        reasons[row['decision_reason'] or 'other'] = reasons.get(row['decision_reason'] or 'other', 0) + 1
    fixed = [row['result'].get('baselines', {}).get('fixed_order', {}).get('fuel_total') for row in accepted]
    return {'closed': closed, 'accepted': len(accepted), 'rejected': len(rejected), 'expired_without_decision': expired,
            'adoption_rate': round(len(accepted) / closed, 4) if closed else None, 'rejection_reasons': reasons,
            'estimated_saving_vs_all_on': round(sum(row['fuel_reference'] - row['fuel_optimized'] for row in accepted), 3),
            'estimated_saving_vs_fixed_order': round(sum(f - row['fuel_optimized'] for f, row in zip(fixed, accepted) if isinstance(f, (int, float))), 3),
            'saving_basis': 'model_estimate_of_accepted_plans_not_metered',
            'measured': _measured_stats()}


def _measured_stats():
    """Implementation and measured-savings counts (3.3). Kept apart from the model estimates above and never summed with
    them; verdicts are counted per implementation from its latest assessment."""
    rows = list(Implementation.objects.prefetch_related('assessments'))
    verdicts = {}
    for row in rows:
        latest = row.assessments.all()[:1]
        key = latest[0].verdict + ('_interim' if latest[0].interim else '') if latest else 'not_assessed'
        verdicts[key] = verdicts.get(key, 0) + 1
    return {'implemented': len(rows), 'withdrawn': sum(r.status == Implementation.Status.WITHDRAWN for r in rows), 'latest_verdicts': verdicts}


@require_http_methods(['GET'])
@require_roles('viewer', 'operator', 'admin')
@_respond
def recommendations(request):
    try:
        limit = int(request.GET.get('limit', 20))
    except ValueError:
        limit = 0
    if not 1 <= limit <= 100:
        raise InputError('invalid_pagination')
    # One query per relation, not per row (2026-11-23: 100 records took 210 queries and 1.7 s).
    rows = list(Recommendation.objects.select_related('created_by', 'decided_by', 'implementation', 'implementation__implemented_by',
                                                      'implementation__withdrawn_by')
                .prefetch_related('implementation__assessments__computed_by')[:limit])
    counts = {status: Recommendation.objects.filter(status=status).count() for status in Recommendation.Status.values}
    return JsonResponse({'recommendations': [_recommendation(row) for row in rows], 'counts': counts, 'adoption': adoption_stats(), **ADVISORY})


@require_http_methods(['GET'])
@require_roles('viewer', 'operator', 'admin')
@_respond
def recommendation_detail(request, rec_id):
    row = Recommendation.objects.select_related('created_by', 'decided_by').filter(pk=rec_id).first()
    if row is None:
        raise InputError('not_found', 404)
    return JsonResponse(_recommendation(row, full=True))


@require_http_methods(['POST'])
@require_roles('operator', 'admin')
@_respond
def decide(request, rec_id):
    data = _body(request, 4096)
    decision, reason, note = data.get('decision'), data.get('reason', ''), str(data.get('note', ''))[:500].strip()
    if decision not in ('accept', 'reject'):
        raise InputError('invalid_decision')
    if decision == 'reject' and reason not in REJECT_REASONS:
        raise InputError('reason_required')
    if reason == 'other' and not note:
        raise InputError('note_required')
    with transaction.atomic():
        row = Recommendation.objects.select_for_update().filter(pk=rec_id).first()
        if row is None:
            raise InputError('not_found', 404)
        if row.status != Recommendation.Status.PENDING:
            raise InputError('already_decided', 409)
        if row.valid_until <= timezone.now():
            raise InputError('expired', 409)
        row.status = Recommendation.Status.ACCEPTED if decision == 'accept' else Recommendation.Status.REJECTED
        row.decided_by, row.decided_at = request.user, timezone.now()
        row.decision_reason, row.decision_note = (reason if decision == 'reject' else '')[:40], note
        row.save(update_fields=['status', 'decided_by', 'decided_at', 'decision_reason', 'decision_note'])
    record_event(request.user, 'optimization.recommendation_' + row.status, str(row.pk), {'reason': row.decision_reason})
    return JsonResponse(_recommendation(row))


@lru_cache(maxsize=2)
def _report(signature):
    data = json.loads(REPORT.read_text(encoding='utf-8'))
    data.pop('controller_model', None)  # weights stay in the file; the page needs results only
    if SUPERVISED.exists():
        extra = json.loads(SUPERVISED.read_text(encoding='utf-8'))
        plants = {row['plant'] for row in data['closed_loop']['runs']}
        rows = [row for row in extra['runs'] if row['controller'] == 'mpc_supervised' and row['plant'] in plants]
        data['closed_loop']['runs'] += rows
        data['supervisor'] = {'watchdog': extra['watchdog'], 'fallback_s': {row['plant']: row.get('fallback_s') for row in rows},
                              'source': 'data/models/steamgen_mpc_supervised_v1.json'}
    return data


@require_http_methods(['GET'])
def steamgen_report(request):
    if not REPORT.exists():
        return JsonResponse({'status': 'not_generated', 'command': 'scripts/identify_steamgen.py'}, status=404)
    return JsonResponse(_report(REPORT.stat().st_mtime_ns))


# ---------------------------------------------------------------- steam demand forecast (2026-11-11)

def _series_row(key):
    spec = steam_demand.SERIES[key]
    row = {'key': key, 'kind': spec['kind'], 'unit': spec['unit'], 'nature': spec['nature'], 'license': spec['license'], 'note': spec['note']}
    try:
        row['available'] = bool(steam_demand.marker(key)[1])
    except Exception:  # a missing table or file only means the series is not offered here
        row['available'] = False
    return row


@require_http_methods(['GET'])
@_respond
def demand_series(request):
    return JsonResponse({'series': [_series_row(key) for key in steam_demand.SERIES], 'horizon_h': steam_demand.HORIZON,
                         'interval': steam_demand.INTERVAL, **ADVISORY})


def _stamp(fitted, o):
    return fitted.times[o].strftime('%Y-%m-%dT%H:00')


@require_http_methods(['GET'])
@_respond
def demand_forecast(request, key):
    if key not in steam_demand.SERIES:
        raise InputError('series_not_found', 404)
    try:
        fitted = steam_demand.model(key)
    except steam_demand.DemandError as exc:
        raise InputError(exc.code, exc.status) from None
    if fitted is None:
        raise InputError('series_unavailable', 409)
    days = fitted.day_ahead_origins()
    latest = fitted.latest_origin()
    choices = [{'time': _stamp(fitted, o), 'kind': 'test_day'} for o in days]
    if latest is not None and latest not in days:
        choices.append({'time': _stamp(fitted, latest), 'kind': 'latest'})
    by_time = {_stamp(fitted, o): o for o in days + ([latest] if latest is not None else [])}
    wanted = request.GET.get('origin')
    if wanted:
        if wanted not in by_time:
            raise InputError('invalid_origin')
        origin = by_time[wanted]
    else:
        complete = [o for o in days if o + steam_demand.HORIZON < len(fitted.y)]
        origin = complete[-1] if complete else latest
    if origin is None:
        raise InputError('series_unavailable', 409)
    rows = fitted.forecast(origin)
    rolling = bool(fitted.last_rolling)
    config_key = request.GET.get('config', 'teaching-3')
    config, version = _resolve(config_key, None, request)
    capacity = sum(b['capacity_tph'] for b in config['boilers'])
    factor, point = steam_demand.scale([r['value'] for r in rows], fitted, capacity)
    _, upper = steam_demand.scale([r['high'] for r in rows], fitted, capacity)
    actual = None
    if all(r['actual'] is not None for r in rows):
        _, actual = steam_demand.scale([r['actual'] for r in rows], fitted, capacity)
    spec = steam_demand.SERIES[key]
    return JsonResponse({
        'series': _series_row(key), 'origin': _stamp(fitted, origin), 'origins': choices, 'rolling_interval': rolling,
        'history': fitted.history(origin), 'forecast': rows, 'model': fitted.card(), 'fingerprint': fitted.fingerprint,
        'time_basis': spec.get('time_basis', 'source_local_unknown_timezone'),
        'planning': {'config_key': config_key, 'config_version': version, 'capacity_tph': capacity, 'factor': factor,
                     'peak_share': steam_demand.PLANNING_PEAK_SHARE, 'unit': spec['unit'], 'demand': point, 'upper': upper, 'actual': actual},
        **ADVISORY})



# --------------------------------------------------------------------------------------------- energy-saving accounting

def _accounting_args(source):
    """Shared options of the accounting endpoints; source is request.GET or a JSON body."""
    def text(name, default):
        value = source.get(name, default)
        return value if isinstance(value, str) else default
    def number(name, default, cast):
        value = source.get(name, default)
        try:
            return cast(value)
        except (TypeError, ValueError):
            raise InputError('invalid_request', detail=[f'{name} must be a number']) from None
    base, rep = accounting.EXAMPLE_WINDOWS['baseline'], accounting.EXAMPLE_WINDOWS['reporting']
    return {'baseline': (text('baseline_start', base[0]), text('baseline_end', base[1])),
            'reporting': (text('reporting_start', rep[0]), text('reporting_end', rep[1])),
            'model': text('model', 'service_outdoor'), 'min_valid_hours': number('min_valid_hours', 22, int),
            'synthetic_reduction': number('synthetic_reduction', 0.0, float)}


ACCOUNTING_NOTE = {'opportunity_layer': 'Model estimates of recommendations (advice log) are opportunity estimates, not measured savings.',
                   **ADVISORY}


@require_http_methods(['GET'])
@_respond
def accounting_example(request):
    """Measured-savings method on public metered data (Dryad building 127); read-only, nothing saved."""
    try:
        result = accounting.example(**_accounting_args(request.GET))
    except accounting.AccountingError as exc:
        raise InputError('invalid_request', detail=[str(exc)]) from None
    return JsonResponse({**result, **ACCOUNTING_NOTE})


@require_http_methods(['POST'])
@_respond
def run_accounting(request):
    """Measured savings on the caller's own daily meter rows; nothing is saved."""
    data = _body(request, limit=1048576)
    try:
        rows = accounting.validate_rows(data.get('rows'))
        result = accounting.evaluate(rows, **_accounting_args(data), metadata={'source_id': 'user_supplied_rows'})
    except accounting.AccountingError as exc:
        raise InputError('invalid_request', detail=[str(exc)]) from None
    return JsonResponse({**result, **ACCOUNTING_NOTE})


# --------------------------------------------------------------------------------------------- implementation records (3.3)

def _implementation_view(action):
    @require_http_methods(['POST'])
    @require_roles('operator', 'admin')
    @_respond
    def view(request, rec_id):
        data = _body(request, limit=1048576 if action == 'assess' else 16384)
        try:
            if action == 'implement':
                implementation.record(request.user, rec_id, data)
            elif action == 'withdraw':
                implementation.withdraw(request.user, rec_id, data)
            else:
                saved = implementation.assess(request.user, rec_id, data)
                return JsonResponse({'assessment': implementation.assessment_json(saved), **ACCOUNTING_NOTE})
        except implementation.ImplementationError as exc:
            body = {'error': exc.code}
            if exc.detail:  # also as field_errors, which the shared request helper passes to the page
                body.update(detail=exc.detail, field_errors={'request': exc.detail})
            return JsonResponse(body, status=exc.status)
        row = Recommendation.objects.select_related('created_by', 'decided_by').get(pk=rec_id)
        return JsonResponse(_recommendation(row, full=True))
    view.__name__ = action + '_recommendation'
    return view


implement = _implementation_view('implement')
withdraw = _implementation_view('withdraw')
assess = _implementation_view('assess')


# --------------------------------------------------------------------------------------------- heat-loss efficiency

HEATLOSS_NOTE = {'method': 'indirect_heat_loss', 'basis': 'lower heating value (GB/T 10184 basis, as the plant fuel model)',
                 'stated_inputs': 'q4, q5 and q6 are entered values, not measured here', **ADVISORY}


def _heatloss_fuel(source):
    text = source.get('fuel_json')
    if text:
        if len(text) > 2000:
            raise InputError('invalid_request', detail=['fuel_json is too long'])
        try:
            return json.loads(text)
        except ValueError:
            raise InputError('invalid_request', detail=['fuel_json is not valid JSON']) from None
    return source.get('fuel', 'natural_gas')


@require_http_methods(['GET'])
@_respond
def heatloss_point(request):
    """Efficiency of one operating point from flue-gas temperature and O2; a calculation only, nothing is saved."""
    q = request.GET

    def number(name, default=None):
        value = q.get(name)
        if value in (None, ''):
            return default
        try:
            return float(value)
        except ValueError:
            raise InputError('invalid_request', detail=[f'{name} must be a number']) from None
    try:
        result = heatloss.calculate(_heatloss_fuel(q), number('flue_temp_c'), number('o2_dry_pct'), number('air_temp_c', 20.0),
                                    number('co_ppm', 0.0), number('q4_pct', 0.0), number('q5_rated_pct'), number('load_ratio', 1.0),
                                    number('q6_pct', 0.0))
    except heatloss.HeatLossError as exc:
        raise InputError('invalid_request', detail=[str(exc)]) from None
    return JsonResponse({'result': result, **HEATLOSS_NOTE})


@require_http_methods(['POST'])
@_respond
def heatloss_batch(request):
    """Efficiency for many measured points and a part-load curve per boiler; nothing is saved to a configuration."""
    data = _body(request, limit=4 * 1048576)
    try:
        result = heatloss.batch(data.get('rows'), data.get('fuel', 'natural_gas'), data.get('q4_pct', 0.0), data.get('q5_rated_pct'),
                                data.get('q6_pct', 0.0), data.get('min_samples', 10))
    except heatloss.HeatLossError as exc:
        raise InputError('invalid_request', detail=[str(exc)]) from None
    return JsonResponse({**result, **HEATLOSS_NOTE})
