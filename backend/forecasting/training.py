"""Train only in the trainer worker; models remain JSON numeric parameters."""
from datetime import timedelta
import json
import logging
import math
import warnings
import numpy as np
from django.db import transaction
from django.utils import timezone
from .models import ForecastTask, ModelVersion, TrainingJob
from .series import aligned_values, cadence, contiguous, exogenous_points, load_series, position

LOG = logging.getLogger('operations.forecast_training')
CONFIGURATION_FIELDS = ('horizon_samples', 'window_samples', 'lag_samples', 'anomaly_quantile', 'min_consecutive')


def configuration(task):
    return {field: getattr(task, field) for field in CONFIGURATION_FIELDS}


def request_training(task_id):
    with transaction.atomic():
        task = ForecastTask.objects.select_for_update().select_related('point__source').get(pk=task_id)
        if not task.enabled or not task.point.source.enabled:
            raise ValueError('task_disabled')
        pending = task.training_jobs.filter(revision=task.revision, status__in=('queued', 'running')).order_by('-id').first()
        if pending:
            return pending, False
        return TrainingJob.objects.create(task=task, revision=task.revision, configuration=configuration(task)), True


def metric(actual, predicted):
    error = np.asarray(predicted)-np.asarray(actual)
    return {'mae': float(np.mean(np.abs(error))), 'rmse': float(np.sqrt(np.mean(error*error))),
            'samples': len(actual), 'per_horizon_mae': np.mean(np.abs(error), axis=0).tolist()}


def dataset(rows, start, end, lag, horizon, sample_seconds):
    features, targets, target_rows = [], [], []
    for anchor in range(start+lag, end-horizon+1):
        window = rows[anchor-lag:anchor+horizon]
        if contiguous(window, sample_seconds):
            features.append([row['value'] for row in rows[anchor-lag:anchor]])
            targets.append([row['value'] for row in rows[anchor:anchor+horizon]])
            target_rows.append(rows[anchor])
    if len(features) < 12:
        raise ValueError('insufficient_contiguous_data')
    return np.asarray(features, dtype=float), np.asarray(targets, dtype=float), target_rows


# A learned model must beat persistence on the validation block by this margin
# before it replaces persistence (guards against selecting noise; 2026-10-14).
PERSISTENCE_MARGIN = .02


def conformal_quantile(values, quantile):
    """Finite-sample split-conformal quantile: the ceil((n+1)q)-th smallest value, capped at the largest.

    Replaces the interpolated empirical quantile for band widths (2026-11-08): with a few hundred
    calibration windows the interpolated 99 % quantile sat below the nominal level on held-out data."""
    ordered = np.sort(np.asarray(values, dtype=float))
    if ordered.size == 0:
        raise ValueError('empty_residual_window')
    rank = min(ordered.size, math.ceil((ordered.size+1)*quantile))
    return float(ordered[rank-1])


# Exogenous inputs (2026-11-08): recent changes of the other points of the same asset, read at the
# target's own source coordinates. Steps stay inside the lag window, so no future value is used.
EXOGENOUS_STEPS = (1, 3, 6, 11)
EXOGENOUS_MIN_SHARE = .95


def exogenous_steps(lag):
    return tuple(step for step in EXOGENOUS_STEPS if step <= lag-1)


def exogenous_row(columns, anchor, steps):
    """Feature vector for a forecast made at row index `anchor` (uses rows before it), or None if any value is missing."""
    result = []
    for column in columns:
        latest = column[anchor-1] if anchor-1 >= 0 else None
        for step in steps:
            earlier = column[anchor-1-step] if anchor-1-step >= 0 else None
            if latest is None or earlier is None:
                return None
            result.append(latest-earlier)
    return result


def exogenous_matrix(columns, anchors, steps):
    """Rows of exogenous features (NaN rows where unavailable) for the given anchors."""
    width = len(columns)*len(steps)
    matrix = np.full((len(anchors), width), np.nan)
    for i, anchor in enumerate(anchors):
        row = exogenous_row(columns, anchor, steps)
        if row is not None:
            matrix[i] = row
    return matrix


def delta_features(x):
    """Lag values relative to the last reading plus the most recent changes."""
    x = np.atleast_2d(np.asarray(x, dtype=float))
    recent = np.diff(x, axis=1)[:, -min(3, x.shape[1]-1):]
    return np.c_[x[:, :-1]-x[:, -1:], recent]


def fit_candidates(x, y, exogenous=None, exogenous_meta=None):
    # Monitoring imports numeric inference only. Estimators load exclusively in this worker function.
    from sklearn.exceptions import ConvergenceWarning
    from sklearn.linear_model import Ridge, RidgeCV
    from sklearn.neural_network import MLPRegressor
    means, scales = x.mean(axis=0), x.std(axis=0)
    scales[scales < 1e-12] = 1.
    target_mean, target_scale = y.mean(axis=0), y.std(axis=0)
    target_scale[target_scale < 1e-12] = 1.
    normalized_x, normalized_y = (x-means)/scales, (y-target_mean)/target_scale
    candidates = {'persistence': {'kind': 'persistence', 'horizon': y.shape[1]}}
    common = {'x_mean': means.tolist(), 'x_scale': scales.tolist(), 'y_mean': target_mean.tolist(), 'y_scale': target_scale.tolist()}
    ridge = Ridge(alpha=10.).fit(normalized_x, normalized_y)
    candidates['ridge'] = dict(common, kind='ridge', coef=ridge.coef_.tolist(), intercept=np.asarray(ridge.intercept_).tolist())
    # Change-from-last-reading formulation: the model only adds a correction to persistence,
    # so regularization shrinks towards persistence instead of towards the training mean.
    dx = delta_features(x)
    delta_means, delta_scales = dx.mean(axis=0), dx.std(axis=0)
    delta_scales[delta_scales < 1e-12] = 1.
    delta = RidgeCV(alphas=(1., 10., 100., 1000.)).fit((dx-delta_means)/delta_scales, y-x[:, -1:])
    candidates['ridge_delta'] = {'kind': 'ridge', 'target': 'delta', 'x_mean': delta_means.tolist(), 'x_scale': delta_scales.tolist(),
                                 'y_mean': [0.]*y.shape[1], 'y_scale': [1.]*y.shape[1], 'coef': np.atleast_2d(delta.coef_).tolist(),
                                 'intercept': np.atleast_1d(delta.intercept_).tolist(), 'alpha': float(delta.alpha_)}
    # No randomized early-stopping holdout. All fitting uses the chronological train block.
    mlp = MLPRegressor(hidden_layer_sizes=(24,), random_state=42, max_iter=150,
                       early_stopping=False, shuffle=False, batch_size=128, alpha=.01)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', ConvergenceWarning)
        mlp.fit(normalized_x, normalized_y.ravel() if y.shape[1] == 1 else normalized_y)
    candidates['mlp'] = dict(common, kind='mlp', coefs=[value.tolist() for value in mlp.coefs_],
                            intercepts=[value.tolist() for value in mlp.intercepts_],
                            converged=bool(mlp.n_iter_ < mlp.max_iter), iterations=int(mlp.n_iter_), max_iterations=int(mlp.max_iter))
    if exogenous is not None and exogenous.shape[1] and len(exogenous) == len(x):
        available = np.isfinite(exogenous).all(axis=1)
        if available.mean() >= EXOGENOUS_MIN_SHARE and available.sum() >= 12:
            # Same change-from-last-reading target, with the other points' recent changes added.
            features = np.c_[dx, exogenous][available]
            exo_means, exo_scales = features.mean(axis=0), features.std(axis=0)
            exo_scales[exo_scales < 1e-12] = 1.
            exo = RidgeCV(alphas=(1., 10., 100., 1000.)).fit((features-exo_means)/exo_scales, (y-x[:, -1:])[available])
            candidates['ridge_exo'] = {'kind': 'ridge', 'target': 'delta', 'exogenous': exogenous_meta,
                                       'x_mean': exo_means.tolist(), 'x_scale': exo_scales.tolist(),
                                       'y_mean': [0.]*y.shape[1], 'y_scale': [1.]*y.shape[1], 'coef': np.atleast_2d(exo.coef_).tolist(),
                                       'intercept': np.atleast_1d(exo.intercept_).tolist(), 'alpha': float(exo.alpha_)}
    return candidates


def predict(parameters, features, exogenous=None):
    """Forecast from own lag values. A model with exogenous inputs falls back to persistence on any row
    whose exogenous features are missing (None, or a NaN row), never to a guess."""
    x = np.atleast_2d(np.asarray(features, dtype=float))
    if parameters.get('exogenous'):
        horizon = len(parameters['y_mean'])
        result = np.repeat(x[:, -1:], horizon, axis=1)
        if exogenous is None:
            return result
        exo = np.atleast_2d(np.asarray(exogenous, dtype=float))
        available = np.isfinite(exo).all(axis=1)
        if available.any():
            inner = {key: value for key, value in parameters.items() if key != 'exogenous'}
            combined = np.c_[delta_features(x[available]), exo[available]]
            output = (combined-np.asarray(inner['x_mean']))/np.asarray(inner['x_scale'])
            output = output @ np.atleast_2d(np.asarray(inner['coef'])).T + np.asarray(inner['intercept'])
            result[available] = output+x[available][:, -1:]
        if not np.isfinite(result).all():
            raise ValueError('nonfinite_prediction')
        return result
    if parameters['kind'] == 'persistence':
        result = np.repeat(x[:, -1:], parameters['horizon'], axis=1)
    else:
        delta = parameters.get('target') == 'delta'
        output = ((delta_features(x) if delta else x)-np.asarray(parameters['x_mean']))/np.asarray(parameters['x_scale'])
        if parameters['kind'] == 'ridge':
            output = output @ np.atleast_2d(np.asarray(parameters['coef'])).T + np.asarray(parameters['intercept'])
        elif parameters['kind'] == 'mlp':
            layers = list(zip(parameters['coefs'], parameters['intercepts']))
            for index, (coef, intercept) in enumerate(layers):
                output = output @ np.asarray(coef) + np.asarray(intercept)
                if index < len(layers)-1:
                    output = np.maximum(output, 0)
        else:
            raise ValueError('invalid_model_parameters')
        result = output*np.asarray(parameters['y_scale'])+np.asarray(parameters['y_mean'])
        if delta:
            result = result + x[:, -1:]
    if not np.isfinite(result).all():
        raise ValueError('nonfinite_prediction')
    return result


def build_model(task, config):
    rows = load_series(task.point, config['window_samples'])
    if len(rows) < config['window_samples']:
        raise ValueError('insufficient_data')
    sample_seconds = cadence(task.point, rows)
    lag, horizon = config['lag_samples'], config['horizon_samples']
    boundaries = [0, int(len(rows)*.6), int(len(rows)*.75), int(len(rows)*.875), len(rows)]
    names = ['train', 'validation', 'calibration', 'test']
    blocks = {name: dataset(rows, boundaries[i], boundaries[i+1], lag, horizon, sample_seconds)
              for i,name in enumerate(names)}
    # Other points of the same asset at the same source coordinates (no interpolation).
    others = exogenous_points(task.point)
    steps = exogenous_steps(lag)
    exo = {name: None for name in names}
    exo_meta = None
    if others and steps:
        columns = aligned_values(others, rows)
        index_of = {row['id']: i for i, row in enumerate(rows)}
        exo = {name: exogenous_matrix(columns, [index_of[row['id']] for row in blocks[name][2]], steps) for name in names}
        exo_meta = {'points': [other.key for other in others], 'steps': list(steps), 'order_field': rows[0]['order_field']}
    train_x, train_y, _ = blocks['train']
    candidates = fit_candidates(train_x, train_y, exo['train'], exo_meta)
    validation_x, validation_y, _ = blocks['validation']
    candidate_metrics = {name: metric(validation_y, predict(parameters, validation_x, exo['validation'])) for name,parameters in candidates.items()}
    if 'mlp' in candidates:
        candidate_metrics['mlp'].update(converged=candidates['mlp']['converged'], iterations=candidates['mlp']['iterations'],
                                        max_iterations=candidates['mlp']['max_iterations'])
    best = min(candidate_metrics, key=lambda name: candidate_metrics[name]['mae'])
    persistence_mae = candidate_metrics['persistence']['mae']
    selected = best if best == 'persistence' or candidate_metrics[best]['mae'] <= (1-PERSISTENCE_MARGIN)*persistence_mae else 'persistence'
    calibration_x, calibration_y, _ = blocks['calibration']
    # Second held-out check (2026-11-08): a learned model must also beat persistence on the calibration
    # block, which selection never saw. A model that only won on validation (e.g. an MLP extrapolating
    # outside its training range) falls back to persistence. The test block stays untouched.
    guard = None
    if selected != 'persistence':
        chosen_mae = metric(calibration_y, predict(candidates[selected], calibration_x, exo['calibration']))['mae']
        baseline_mae = metric(calibration_y, predict(candidates['persistence'], calibration_x))['mae']
        guard = {'candidate': selected, 'calibration_mae': chosen_mae, 'persistence_calibration_mae': baseline_mae,
                 'passed': chosen_mae < baseline_mae}
        if not guard['passed']:
            selected = 'persistence'
    parameters = candidates[selected]
    deviations = np.abs(calibration_y-predict(parameters, calibration_x, exo['calibration']))
    # Empirical calibration only; a scale-aware floor avoids constant-signal roundoff alarms.
    floor = max(1e-9, float(np.std(train_y))*1e-6, float(np.mean(np.abs(train_y)))*1e-10)
    widths = np.maximum([conformal_quantile(deviations[:, step], config['anomaly_quantile']) for step in range(deviations.shape[1])], floor)
    previous_widths = np.maximum(np.quantile(deviations, config['anomaly_quantile'], axis=0), floor)
    test_x, test_y, _ = blocks['test']
    test_prediction = predict(parameters, test_x, exo['test'])
    # Share of held-out test residuals inside the calibrated band; drift can leave it below the nominal level.
    coverage = (np.abs(test_y-test_prediction) <= widths).mean(axis=0)
    previous_coverage = (np.abs(test_y-test_prediction) <= previous_widths).mean(axis=0)
    report = {
        'selection_metric': 'validation_mae', 'candidate_metrics': candidate_metrics,
        'selection_rule': f'lowest validation MAE; a learned model must beat persistence by at least {PERSISTENCE_MARGIN:.0%} on validation and also beat it on the calibration block',
        'best_validation_candidate': best,
        'calibration_guard': guard,
        'test_metrics': metric(test_y, test_prediction),
        'persistence_test_metrics': metric(test_y, predict(candidates['persistence'], test_x)),
        'splits': {name: {'start': position(rows[boundaries[i]]), 'end': position(rows[boundaries[i+1]-1]),
                         'usable_windows': len(blocks[name][0])} for i,name in enumerate(names)},
        'calibration': {'quantile': config['anomaly_quantile'], 'samples': len(calibration_y),
                        'threshold': float(widths[0]), 'method': 'heldout_absolute_residual_split_conformal',
                        'guaranteed_coverage': False,
                        'test_coverage': {'per_horizon': coverage.tolist(), 'mean': float(coverage.mean())},
                        # Same test block under the interpolated empirical quantile used before 2026-11-08.
                        'previous_method': 'heldout_absolute_residual_empirical_quantile',
                        'previous_test_coverage': {'per_horizon': previous_coverage.tolist(), 'mean': float(previous_coverage.mean())}},
        'exogenous': ({**exo_meta, 'available_share': {name: float(np.isfinite(exo[name]).all(axis=1).mean()) if len(exo[name]) else 0.
                                                       for name in names},
                       'fallback': 'persistence_when_any_exogenous_value_missing'} if exo_meta else None),
        'unit': task.point.unit, 'time_ordered': True, 'scaler_fit': 'train_only',
        'gap_policy': 'discard_windows_crossing_gaps_or_invalid_quality',
        'confirmed_equipment_fault': False,
    }
    # Verify JSON serialization before any model is installed, including finite floats.
    json.dumps({'parameters': parameters, 'report': report}, allow_nan=False)
    return dict(algorithm=selected, parameters=parameters, report=report, threshold=float(widths[0]),
                interval_widths=widths.tolist(), cadence_seconds=sample_seconds,
                training_position=position(rows[boundaries[1]-1]), data_position=position(rows[-1]))


def recover_jobs():
    # Runtime must hold the exclusive database-specific trainer lock first.
    return TrainingJob.objects.filter(status='running').update(status='failed', error_code='trainer_restarted', finished_at=timezone.now())


def claim_job(token):
    with transaction.atomic():
        job = TrainingJob.objects.select_for_update().filter(status='queued').order_by('id').first()
        if job is None:
            return None
        job.status, job.worker_token, job.started_at = 'running', token, timezone.now()
        job.save(update_fields=['status', 'worker_token', 'started_at'])
        return job


def run_pending(token):
    job = claim_job(token)
    if job is None:
        return False
    try:
        task = ForecastTask.objects.select_related('point__source', 'point__asset').get(pk=job.task_id)
        if task.revision != job.revision or not task.enabled or not task.point.source.enabled:
            raise ValueError('configuration_changed')
        model_data = build_model(task, job.configuration)
        with transaction.atomic():
            current = ForecastTask.objects.select_for_update().select_related('point__source').get(pk=task.pk)
            owned = TrainingJob.objects.select_for_update().get(pk=job.pk)
            if owned.worker_token != token or owned.status != 'running':
                return True
            if current.revision != job.revision or not current.enabled or not current.point.source.enabled:
                owned.status, owned.error_code = 'superseded', 'configuration_changed'
            else:
                model = ModelVersion.objects.create(task=current, revision=current.revision,
                    configuration=job.configuration, **model_data)
                current.current_model, current.next_check_at = model, timezone.now()
                current.candidate_count = 0
                current.save(update_fields=['current_model', 'next_check_at', 'candidate_count'])
                owned.status = 'succeeded'
            owned.finished_at = timezone.now()
            owned.save(update_fields=['status', 'error_code', 'finished_at'])
    except Exception as error:
        code = str(error) if isinstance(error, ValueError) and str(error) in (
            'insufficient_data', 'insufficient_contiguous_data', 'configuration_changed', 'nonfinite_prediction') else 'training_failed'
        TrainingJob.objects.filter(pk=job.pk, status='running', worker_token=token).update(
            status='superseded' if code == 'configuration_changed' else 'failed', error_code=code, finished_at=timezone.now())
        LOG.error('forecast_training_failed', extra={'failure_type': type(error).__name__, 'error_code': code})
    return True
