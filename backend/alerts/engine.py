"""Deterministic, incremental warning evaluation of source-scoped observations.

Rule row locks serialize evaluators. Acknowledgement and measured recovery are
independent. Evidence retains original positions instead of inventing timestamps
for public records whose timezone is unknown.
"""
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from industrial.models import DataSource, MeasurementPoint, Observation, scope_for
from . import detectors
from .models import AlertAction, AlertEpisode, DETECTOR_KINDS, WarningRule

DETECTOR_CAUSES = {
    "frozen": ["sensor_or_transmitter_stuck", "acquisition_repeating_last_value"],
    "volatility": ["sensor_noise_or_interference", "control_loop_oscillation", "unstable_operating_condition"],
    "jump": ["sudden_sensor_offset_or_recalibration", "abrupt_operating_change"],
    "pair": ["one_of_two_coupled_sensors_drifted", "changed_operating_relationship"],
}


def position(observation):
    return {
        "observation_id": observation.pk,
        "observed_at": observation.observed_at.isoformat() if observation.observed_at else None,
        "sample_index": observation.sample_index,
        "raw_time": observation.raw_time,
        "value": observation.value,
        "quality": observation.quality,
    }


def _rule_snapshot(rule):
    return {"name": rule.name, "kind": rule.kind, "severity": rule.severity,
            "threshold": rule.threshold, "clear_threshold": rule.clear_threshold,
            "min_consecutive": rule.min_consecutive, "description": rule.description,
            "revision": rule.revision}


def _create_episode(rule, start, last, *, evidence_extra=None):
    point = rule.point
    scope = scope_for(point.source.nature)
    trigger_key = str(start.get("observation_id") or "stale:" + start["evaluated_at"])
    evidence = {
        "type": ("data_quality" if rule.kind in ("missing", "stale") else
                 "relationship_pattern" if rule.kind == "pair" else
                 "signal_pattern" if rule.kind in DETECTOR_KINDS else "configured_threshold"),
        "confirmed_equipment_fault": False,
        "cause_status": "unconfirmed",
        "possible_causes": (["source_data_gap", "sensor_or_acquisition_issue"] if rule.kind == "missing" else
                            ["gateway_or_network_interruption", "sensor_sampling_stopped"] if rule.kind == "stale" else
                            DETECTOR_CAUSES[rule.kind] if rule.kind in DETECTOR_CAUSES else
                            ["process_deviation", "sensor_or_configuration_issue"]),
        "assessment": "Check the measurement, acquisition path and equipment before diagnosing a fault.",
        "rule_revision": rule.revision,
    }
    if evidence_extra:
        evidence.update(evidence_extra)
    return AlertEpisode.objects.create(
        rule=rule, source=point.source, asset=point.asset, point=point,
        location_snapshot={"source_key": point.source.key, "source_name": point.source.name,
                           "source_nature": point.source.nature, "asset_key": point.asset.key,
                           "asset_name": point.asset.name, "point_key": point.key,
                           "point_name": point.name, "unit": point.unit},
        rule_snapshot=_rule_snapshot(rule), scope=scope, trigger_key=trigger_key,
        trigger_position=start, last_position=last,
        trigger_value=start.get("value"), peak_value=last.get("value"), evidence=evidence,
    )


def _recover(episode, at, now):
    episode.condition_active = False
    episode.recovered_position = at
    episode.last_position = at
    # This is the platform processing time; original event time is in position.
    episode.recovered_at = now
    episode.revision += 1
    episode.save()
    AlertAction.objects.create(episode=episode, action=AlertAction.Action.RECOVERED)


def _classify(rule, observation):
    """Return trigger/clear/hold. Bad or uncertain data never proves recovery."""
    if rule.kind == WarningRule.Kind.MISSING:
        if observation.quality == Observation.Quality.MISSING and observation.value is None:
            return "trigger"
        return "clear" if observation.quality == Observation.Quality.GOOD and observation.value is not None else "hold"
    if observation.quality != Observation.Quality.GOOD or observation.value is None:
        return "hold"
    clear = rule.clear_threshold if rule.clear_threshold is not None else rule.threshold
    if rule.kind == WarningRule.Kind.ABOVE:
        return "trigger" if observation.value > rule.threshold else "clear" if observation.value <= clear else "hold"
    if rule.kind == WarningRule.Kind.BELOW:
        return "trigger" if observation.value < rule.threshold else "clear" if observation.value >= clear else "hold"
    return "hold"


def _late(rule, observation):
    if observation.observed_at is not None:
        return rule.last_observed_at is not None and observation.observed_at <= rule.last_observed_at
    return (observation.sample_index is not None and rule.last_sample_index is not None
            and observation.sample_index <= rule.last_sample_index)


def evaluate_pending(source_id=None, batch_size=2000):
    """Process at most batch_size new rows per enabled rule, in primary-key order.

    Repeated calls resume the saved cursor. Late observations remain in storage
    but cannot rewind episode state. Caller may loop until processed == 0.
    """
    batch_size = max(1, min(int(batch_size), 10000))
    rules = WarningRule.objects.filter(enabled=True, point__source__enabled=True).exclude(kind=WarningRule.Kind.STALE)
    if source_id is not None:
        rules = rules.filter(point__source_id=source_id)
    result = {"rules": 0, "processed": 0, "late_skipped": 0, "created": 0, "recovered": 0}
    for rule_id in list(rules.values_list("id", flat=True).order_by("id")):
        with transaction.atomic():
            # Lock the mutable rule only. Locking joined point/source parents
            # reverses HTTP ingestion's source -> point FK order on MySQL.
            rule = WarningRule.objects.select_for_update(of=('self',)).select_related("point__source", "point__asset").get(pk=rule_id)
            if not rule.enabled or not rule.point.source.enabled:
                continue
            # Touch the lock row before reads also serializes SQLite test writers.
            WarningRule.objects.filter(pk=rule.pk).update(last_processed_id=rule.last_processed_id)
            rows = list(Observation.objects.filter(point_id=rule.point_id, id__gt=rule.last_processed_id).order_by("id")[:batch_size])
            if not rows:
                WarningRule.objects.filter(pk=rule.pk).update(last_evaluated_at=timezone.now())
                continue
            result["rules"] += 1
            episode = AlertEpisode.objects.select_for_update().filter(rule=rule, condition_active=True).first()
            now = timezone.now()
            if rule.kind in DETECTOR_KINDS:
                _detector_batch(rule, rows, episode, now, result)
                continue
            episode_dirty = False
            for observation in rows:
                result["processed"] += 1
                rule.last_processed_id = observation.pk
                if _late(rule, observation):
                    result["late_skipped"] += 1
                    rule.late_skipped_count += 1
                    continue
                if observation.observed_at is not None:
                    rule.last_observed_at = observation.observed_at
                if observation.sample_index is not None:
                    rule.last_sample_index = observation.sample_index
                at = position(observation)
                state = _classify(rule, observation)
                if state == "trigger":
                    if episode is None:
                        if not rule.candidate_count:
                            rule.candidate_start = at
                            rule.candidate_peak = observation.value
                        elif observation.value is not None:
                            values = [v for v in (rule.candidate_peak, observation.value) if v is not None]
                            rule.candidate_peak = min(values) if rule.kind == "below" else max(values)
                        rule.candidate_count += 1
                        if rule.candidate_count >= rule.min_consecutive:
                            episode = _create_episode(rule, rule.candidate_start, at)
                            episode.peak_value = rule.candidate_peak
                            episode_dirty = True
                            result["created"] += 1
                            rule.candidate_count, rule.candidate_start, rule.candidate_peak = 0, {}, None
                    else:
                        episode.last_position = at
                        if observation.value is not None:
                            values = [v for v in (episode.peak_value, observation.value) if v is not None]
                            episode.peak_value = min(values) if rule.kind == "below" else max(values)
                        episode_dirty = True
                elif state == "clear":
                    rule.candidate_count, rule.candidate_start, rule.candidate_peak = 0, {}, None
                    if episode is not None:
                        _recover(episode, at, now)
                        result["recovered"] += 1
                        episode = None
                        episode_dirty = False
                else:
                    # Invalid quality or values in the hysteresis band cannot
                    # count as consecutive threshold exceedances or clear one.
                    rule.candidate_count, rule.candidate_start, rule.candidate_peak = 0, {}, None
            if episode is not None and episode_dirty:
                episode.save(update_fields=["last_position", "peak_value", "updated_at"])
            rule.last_evaluated_at = now
            rule.save(update_fields=["last_processed_id", "candidate_count", "candidate_start", "candidate_peak", "last_observed_at", "last_sample_index", "late_skipped_count", "last_evaluated_at", "updated_at"])
    return result


def _detector_batch(rule, rows, episode, now, result):
    """Calibrated detector rules: shared decisions and on/off delays from alerts/detectors.py."""
    state = rule.detector_state if rule.detector_state.get("episode") else detectors.new_state(rule.kind)
    # A restart must not leave an open episode the tracker no longer knows about, or the reverse.
    state["episode"]["active"] = episode is not None
    # Pair readings align on the sample index, or on the timestamp for live sources (one gateway
    # read cycle shares one timestamp across its points).
    partner, newest_partner, field = {}, None, "sample_index"
    if rule.kind == "pair":
        if rows and rows[0].sample_index is None:
            field = "observed_at"
        positions = [getattr(row, field) for row in rows if getattr(row, field) is not None]
        if positions:
            partner = {getattr(item, field): item for item in Observation.objects.filter(
                point_id=rule.partner_id, **{field + "__gte": min(positions), field + "__lte": max(positions)})}
        newest_partner = Observation.objects.filter(point_id=rule.partner_id).aggregate(value=Max(field))["value"]
    clear_consecutive = int(rule.config.get("clear_consecutive", detectors.WINDOW))
    episode_dirty = False
    for observation in rows:
        position_value = getattr(observation, field)
        if rule.kind == "pair" and position_value is not None and (newest_partner is None or position_value > newest_partner):
            # The partner reading for this position has not arrived yet; resume here next cycle.
            break
        result["processed"] += 1
        rule.last_processed_id = observation.pk
        if _late(rule, observation):
            result["late_skipped"] += 1
            rule.late_skipped_count += 1
            continue
        if observation.observed_at is not None:
            rule.last_observed_at = observation.observed_at
        if observation.sample_index is not None:
            rule.last_sample_index = observation.sample_index
        value = observation.value if observation.quality == Observation.Quality.GOOD else None
        other = None
        if rule.kind == "pair":
            match = partner.get(position_value)
            other = match.value if match is not None and match.quality == Observation.Quality.GOOD else None
        decision, score = detectors.step(rule.kind, rule.config, state, value, other)
        at = position(observation)
        if decision == "trigger" and not state["episode"]["active"] and state["episode"]["candidates"] == 0:
            state["candidate_start"] = at
        event = detectors.track(state["episode"], decision, rule.min_consecutive, clear_consecutive)
        if event == "open":
            episode = _create_episode(rule, state.pop("candidate_start", None) or at, at, evidence_extra={
                "detector": rule.kind, "score": score, "peak_score": score,
                "threshold": rule.config.get("threshold", rule.config.get("min_run")),
                "natural_max": rule.config.get("natural_max", rule.config.get("natural_max_run")),
                "calibration": rule.config.get("calibration", {}),
                **({"partner_key": rule.partner.key, "partner_name": rule.partner.name} if rule.kind == "pair" else {})})
            episode.peak_value = observation.value
            episode_dirty = True
            result["created"] += 1
        elif event == "close" and episode is not None:
            _recover(episode, at, now)
            result["recovered"] += 1
            episode, episode_dirty = None, False
        elif episode is not None and decision == "trigger":
            episode.last_position = at
            if score is not None and abs(score) > abs(episode.evidence.get("peak_score") or 0):
                episode.evidence = dict(episode.evidence, peak_score=score)
            episode_dirty = True
    if episode is not None and episode_dirty:
        episode.save(update_fields=["last_position", "peak_value", "evidence", "updated_at"])
    rule.detector_state = state
    rule.last_evaluated_at = now
    rule.save(update_fields=["last_processed_id", "detector_state", "last_observed_at", "last_sample_index",
                             "late_skipped_count", "last_evaluated_at", "updated_at"])


def evaluate_stale(now=None, source_id=None):
    """Wall-clock freshness is meaningful only for explicitly configured live sources."""
    now = now or timezone.now()
    result = {"rules": 0, "created": 0, "recovered": 0}
    rules = WarningRule.objects.filter(enabled=True, kind="stale", point__source__nature="live", point__source__enabled=True)
    if source_id is not None:
        rules = rules.filter(point__source_id=source_id)
    rule_ids = list(rules.values_list("id", flat=True))
    for rule_id in rule_ids:
        with transaction.atomic():
            rule = WarningRule.objects.select_for_update(of=('self',)).select_related("point__source", "point__asset").get(pk=rule_id)
            if not rule.enabled or not rule.point.source.enabled:
                continue
            WarningRule.objects.filter(pk=rule.pk).update(last_processed_id=rule.last_processed_id)
            observation = Observation.objects.filter(point_id=rule.point_id, observed_at__isnull=False).order_by("-observed_at", "-id").first()
            since = observation.observed_at if observation else rule.created_at
            seconds = max(0, (now - since).total_seconds())
            episode = AlertEpisode.objects.select_for_update().filter(rule=rule, condition_active=True).first()
            result["rules"] += 1
            WarningRule.objects.filter(pk=rule.pk).update(last_evaluated_at=now)
            if seconds > rule.threshold and episode is None:
                at = {"observation_id": None, "observed_at": None, "sample_index": None,
                      "raw_time": "", "value": None, "quality": "stale", "evaluated_at": now.isoformat()}
                _create_episode(rule, at, at, evidence_extra={"elapsed_seconds": seconds,
                                "reason": "no_data_received" if observation is None else "no_fresh_observation",
                                "last_observation": position(observation) if observation else None})
                result["created"] += 1
            elif seconds <= rule.threshold and episode is not None and observation is not None:
                _recover(episode, position(observation), now)
                result["recovered"] += 1
    return result


def seed_missing_rules(source_id=None):
    """Opt-in safe defaults: detect explicit missing values; never invent safety limits."""
    sources = DataSource.objects.filter(enabled=True)
    if source_id is not None:
        sources = sources.filter(pk=source_id)
    created = 0
    for source_id in list(sources.values_list("pk", flat=True)):
        with transaction.atomic():
            DataSource.objects.select_for_update().get(pk=source_id)
            for point in MeasurementPoint.objects.filter(source_id=source_id):
                if not WarningRule.objects.filter(point=point, kind="missing").exists():
                    WarningRule.objects.create(name=point.name, point=point, kind="missing",
                                               description="Explicit missing source measurements; equipment fault is not confirmed.")
                    created += 1
    return created
