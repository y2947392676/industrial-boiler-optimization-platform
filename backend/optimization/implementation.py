"""From accepted advice to measured savings (stage 3.3, 2026-11-20).

accept (existing) -> record implementation with the metering protocol fixed at that moment -> assess measured savings
under that protocol as often as needed (each assessment is kept) -> optionally withdraw (cuts later assessments at
the withdrawal day). The protocol follows IPMVP practice of agreeing the baseline window, adjustment variables and
metering boundary before results are seen; it cannot be edited afterwards.

Meter rows for an assessment come from the site and are described by whoever supplies them; the platform does not
pair a recommendation with any example data set on its own.
"""
import hashlib
import json
from datetime import datetime, timedelta, timezone as dt_timezone

from django.db import transaction
from django.utils import timezone

from operations.audit import record_event
from . import accounting
from .models import Implementation, Recommendation, SavingsAssessment

MAX_WINDOW_DAYS = 3 * 366
PROTOCOL_TEXT = {'metering_boundary': (1, 300), 'service_conditions': (0, 500), 'data_plan': (0, 300)}


class ImplementationError(ValueError):
    def __init__(self, code, status=400, detail=None):
        self.code, self.status, self.detail = code, status, detail
        super().__init__(code)


def _time(text, field):
    try:
        value = datetime.fromisoformat(str(text))
    except ValueError:
        raise ImplementationError('invalid_request', detail=[f'{field} must be an ISO date-time']) from None
    if value.tzinfo is None:
        raise ImplementationError('invalid_request', detail=[f'{field} must carry a time zone'])
    return value


def _text(data, field, low, high):
    value = data.get(field, '')
    if not isinstance(value, str) or not low <= len(value.strip()) <= high:
        raise ImplementationError('invalid_request', detail=[f'{field} must be text of {low}..{high} characters'])
    return value.strip()


def validate_protocol(data, implemented_at):
    """Baseline before the change, reporting from the change on, adjustment model, metering boundary.

    Dates are calendar days in the time zone the implementation time was entered with (the site's), the same days
    the site's daily meter rows are expected to use."""
    if not isinstance(data, dict):
        raise ImplementationError('invalid_request', detail=['protocol must be an object'])
    try:
        b0, b1, r0, r1 = (accounting._day(data.get(k), k) for k in ('baseline_start', 'baseline_end', 'reporting_start', 'reporting_end'))
    except accounting.AccountingError as exc:
        raise ImplementationError('invalid_request', detail=[str(exc)]) from None
    model, hours = data.get('model', 'service_outdoor'), data.get('min_valid_hours', 22)
    problems = []
    if model not in accounting.MODELS:
        problems.append('model must be service or service_outdoor')
    if isinstance(hours, bool) or not isinstance(hours, int) or not 12 <= hours <= 24:
        problems.append('min_valid_hours must be an integer 12..24')
    day = implemented_at.date()
    if not b1 < day:
        problems.append('the baseline must end before the day of the change')
    if r0 < day:
        problems.append('the reporting window cannot start before the day of the change')
    if (b1 - b0).days + 1 < accounting.MIN_BASELINE_DAYS:
        problems.append(f'the baseline window must span at least {accounting.MIN_BASELINE_DAYS} days')
    if (r1 - r0).days + 1 < accounting.MIN_REPORTING_DAYS:
        problems.append(f'the reporting window must span at least {accounting.MIN_REPORTING_DAYS} days')
    if (b1 - b0).days >= MAX_WINDOW_DAYS or (r1 - r0).days >= MAX_WINDOW_DAYS:
        problems.append('a window may span at most three years')
    if problems:
        raise ImplementationError('invalid_protocol', detail=problems)
    text = {k: _text(data, k, *limits) for k, limits in PROTOCOL_TEXT.items()}
    return {'baseline_start': b0.isoformat(), 'baseline_end': b1.isoformat(), 'reporting_start': r0.isoformat(),
            'reporting_end': r1.isoformat(), 'model': model, 'min_valid_hours': hours, **text,
            'site_utc_offset_minutes': int(implemented_at.utcoffset().total_seconds() // 60),
            'thresholds': {'min_baseline_days': accounting.MIN_BASELINE_DAYS, 'max_cv_rmse_pct': accounting.MAX_CV_RMSE_PCT,
                           'max_abs_nmbe_pct': accounting.MAX_ABS_NMBE_PCT, 'confidence': accounting.CONFIDENCE}}


def record(user, rec_id, data, now=None):
    now = now or timezone.now()
    implemented_at = _time(data.get('implemented_at'), 'implemented_at')
    followed = data.get('followed')
    if followed not in Implementation.Followed.values:
        raise ImplementationError('invalid_request', detail=['followed must be as_recommended, partial or different'])
    actual_state = _text(data, 'actual_state', 1, 1000)
    change_note = _text(data, 'change_note', 0, 1000)
    if followed != Implementation.Followed.AS_RECOMMENDED and not change_note:
        raise ImplementationError('note_required')
    if implemented_at > now + timedelta(minutes=5):
        raise ImplementationError('invalid_request', detail=['implemented_at cannot be in the future'])
    protocol = validate_protocol(data.get('protocol'), implemented_at)
    with transaction.atomic():
        rec = Recommendation.objects.select_for_update().filter(pk=rec_id).first()
        if rec is None:
            raise ImplementationError('not_found', 404)
        if rec.status != Recommendation.Status.ACCEPTED:
            raise ImplementationError('not_accepted', 409)
        if Implementation.objects.filter(recommendation=rec).exists():
            raise ImplementationError('already_recorded', 409)
        # Minute-precision time fields: allow the minute in which the advice was created.
        if implemented_at < rec.created_at.replace(second=0, microsecond=0):
            raise ImplementationError('invalid_request', detail=['implemented_at is before the recommendation was made'])
        row = Implementation.objects.create(recommendation=rec, implemented_at=implemented_at, implemented_by=user, followed=followed,
                                            actual_state=actual_state, change_note=change_note, protocol=protocol,
                                            method_version=accounting.METHOD_VERSION)
    record_event(user, 'optimization.implementation_recorded', str(rec.pk),
                 {'followed': followed, 'implemented_at': implemented_at.isoformat(), 'method_version': row.method_version})
    return row


def withdraw(user, rec_id, data, now=None):
    now = now or timezone.now()
    withdrawn_at = _time(data.get('withdrawn_at'), 'withdrawn_at')
    reason = _text(data, 'reason', 1, 500)
    with transaction.atomic():
        row = Implementation.objects.select_for_update().filter(recommendation_id=rec_id).first()
        if row is None:
            raise ImplementationError('not_found', 404)
        if row.status == Implementation.Status.WITHDRAWN:
            raise ImplementationError('already_withdrawn', 409)
        if not row.implemented_at < withdrawn_at <= now + timedelta(minutes=5):
            raise ImplementationError('invalid_request', detail=['withdrawn_at must lie after the change and not in the future'])
        row.status, row.withdrawn_at, row.withdrawn_by, row.withdraw_reason = Implementation.Status.WITHDRAWN, withdrawn_at, user, reason
        row.save(update_fields=['status', 'withdrawn_at', 'withdrawn_by', 'withdraw_reason'])
    record_event(user, 'optimization.implementation_withdrawn', str(rec_id), {'withdrawn_at': withdrawn_at.isoformat()})
    return row


def _fingerprint(rows):
    canonical = [{**r, 'date': r['date'].isoformat()} for r in rows]
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def assess(user, rec_id, data):
    """Measured savings under the fixed protocol on meter rows the caller supplies; the assessment is stored."""
    source = _text(data, 'data_source', 1, 200)
    try:
        rows = accounting.validate_rows(data.get('rows'))
    except accounting.AccountingError as exc:
        raise ImplementationError('invalid_request', detail=[str(exc)]) from None
    row = Implementation.objects.filter(recommendation_id=rec_id).first()
    if row is None:
        raise ImplementationError('not_found', 404)
    p = row.protocol
    end = datetime.fromisoformat(p['reporting_end']).date()
    cut_by_withdrawal = False
    if row.status == Implementation.Status.WITHDRAWN:
        site = dt_timezone(timedelta(minutes=p.get('site_utc_offset_minutes', 0)))
        last_effective = row.withdrawn_at.astimezone(site).date() - timedelta(days=1)
        if last_effective < end:
            end, cut_by_withdrawal = last_effective, True
    start = datetime.fromisoformat(p['reporting_start']).date()
    metered = [r['date'] for r in rows if start <= r['date'] <= end]
    if not metered:
        raise ImplementationError('no_reporting_data')
    end_used = min(end, max(metered))
    interim = end_used < datetime.fromisoformat(p['reporting_end']).date() and not cut_by_withdrawal
    used = [r for r in rows if datetime.fromisoformat(p['baseline_start']).date() <= r['date'] <= end_used]
    try:
        result = accounting.evaluate(used, (p['baseline_start'], p['baseline_end']), (p['reporting_start'], end_used.isoformat()),
                                     p['model'], p['min_valid_hours'], 0.0, {'source_id': 'site_meter_rows', 'description': source})
    except accounting.AccountingError as exc:
        raise ImplementationError('invalid_request', detail=[str(exc)]) from None
    if result.get('baseline_model'):
        result['baseline_model'].pop('xtx_inv', None)
    result.update(interim=interim, cut_by_withdrawal=cut_by_withdrawal)
    saved = SavingsAssessment.objects.create(implementation=row, computed_by=user, method_version=accounting.METHOD_VERSION,
                                             data_source=source, data_sha256=_fingerprint(used), data_rows=len(used),
                                             reporting_end_used=end_used, interim=interim, verdict=result['verdict'], result=result)
    record_event(user, 'optimization.savings_assessed', str(rec_id),
                 {'assessment': saved.pk, 'verdict': saved.verdict, 'interim': interim, 'data_sha256': saved.data_sha256})
    return saved


def implementation_json(row, full=False):
    if row is None:
        return None
    assessments = list(row.assessments.all())     # newest first (Meta ordering); uses a prefetch when there is one
    latest = assessments[0] if assessments else None
    out = {'status': row.status, 'implemented_at': row.implemented_at.isoformat(),
           'implemented_by': row.implemented_by.username if row.implemented_by else None, 'followed': row.followed,
           'actual_state': row.actual_state, 'change_note': row.change_note, 'protocol': row.protocol, 'method_version': row.method_version,
           'recorded_at': row.recorded_at.isoformat(), 'withdrawn_at': row.withdrawn_at.isoformat() if row.withdrawn_at else None,
           'withdrawn_by': row.withdrawn_by.username if row.withdrawn_by else None, 'withdraw_reason': row.withdraw_reason,
           'assessments': len(assessments), 'latest_assessment': assessment_json(latest) if latest else None}
    if full:
        out['assessment_history'] = [assessment_json(a, brief=True) for a in assessments[:50]]
    return out


def assessment_json(a, brief=False):
    r = a.result.get('result') or {}
    out = {'id': a.pk, 'computed_at': a.computed_at.isoformat(), 'computed_by': a.computed_by.username if a.computed_by else None,
           'method_version': a.method_version, 'data_source': a.data_source, 'data_sha256': a.data_sha256, 'data_rows': a.data_rows,
           'reporting_end_used': a.reporting_end_used.isoformat(), 'interim': a.interim, 'verdict': a.verdict,
           'saving_pct': r.get('saving_pct'), 'uncertainty_pct': r.get('uncertainty_pct'), 'saving': r.get('saving'), 'uncertainty': r.get('uncertainty')}
    if not brief:
        out['result'] = a.result
    return out
