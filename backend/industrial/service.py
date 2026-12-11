"""Validated, source-scoped and append-only observation ingestion."""
import hashlib
import json
import math
import re
from datetime import timedelta, timezone as datetime_timezone
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from .models import DataSource, ImportBatch, MeasurementPoint, Observation

MAX_RECORDS = 1000
KEY = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")


class IngestionError(Exception):
    def __init__(self, code, status=400):
        self.code, self.status = code, status
        super().__init__(code)


def canonical_hash(value):
    try:
        return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()).hexdigest()
    except (TypeError, ValueError):
        raise IngestionError("invalid_json_value") from None


def valid_key(value):
    if not isinstance(value, str) or not KEY.fullmatch(value):
        raise IngestionError("invalid_key")
    return value


def normalize_record(row, points, *, live=False):
    if not isinstance(row, dict):
        raise IngestionError("record_must_be_object")
    allowed = {"point_key", "asset_key", "source_key", "value", "quality", "observed_at", "sample_index", "raw_time"}
    if set(row) - allowed:
        raise IngestionError("unknown_record_field")
    point = points.get(row.get("point_key")) if isinstance(row.get("point_key"), str) else None
    if point is None:
        raise IngestionError("unknown_point")
    if point.source_id != point.asset.source_id:
        raise IngestionError("point_source_mismatch")
    if row.get("asset_key", point.asset.key) != point.asset.key or row.get("source_key", point.source.key) != point.source.key:
        raise IngestionError("record_source_mismatch")
    value, quality = row.get("value"), row.get("quality", "good")
    if quality not in Observation.Quality.values:
        raise IngestionError("invalid_quality")
    if value is None:
        if quality != Observation.Quality.MISSING:
            raise IngestionError("null_requires_missing_quality")
    elif isinstance(value, bool) or not isinstance(value, (float, int)):
        raise IngestionError("value_must_be_finite_number")
    elif quality == Observation.Quality.MISSING:
        raise IngestionError("missing_quality_requires_null")
    if value is not None:
        try:
            if not math.isfinite(value):
                raise IngestionError("value_must_be_finite_number")
        except OverflowError:
            raise IngestionError("value_must_be_finite_number") from None
    observed_at = row.get("observed_at")
    if observed_at not in (None, ""):
        if not isinstance(observed_at, str):
            raise IngestionError("invalid_observed_at")
        try:
            observed_at = parse_datetime(observed_at)
        except ValueError:
            observed_at = None
        if observed_at is None or timezone.is_naive(observed_at):
            raise IngestionError("timestamp_requires_timezone")
        try:
            observed_at = observed_at.astimezone(datetime_timezone.utc)
        except (OverflowError, ValueError):
            raise IngestionError("timestamp_out_of_range") from None
        # MySQL DATETIME starts at year 1000; retain the same API contract when
        # development tests use SQLite instead of the production database.
        if observed_at.year < 1000:
            raise IngestionError("timestamp_out_of_range")
        if live and observed_at > timezone.now()+timedelta(minutes=5):
            raise IngestionError("timestamp_in_future")
    else:
        observed_at = None
    if live and observed_at is None:
        raise IngestionError("live_timestamp_required")
    sample_index = row.get("sample_index")
    if sample_index is not None and (isinstance(sample_index, bool) or not isinstance(sample_index, int) or sample_index < 0 or sample_index > 9223372036854775807):
        raise IngestionError("invalid_sample_index")
    if observed_at is None and sample_index is None:
        raise IngestionError("observation_position_required")
    raw_time = row.get("raw_time", "")
    if not isinstance(raw_time, str) or len(raw_time) > 100:
        raise IngestionError("invalid_raw_time")
    identity = "t:"+observed_at.isoformat(timespec="microseconds") if observed_at else "i:"+str(sample_index)
    return {"point_id": point.pk, "identity": identity, "observed_at": observed_at,
            "sample_index": sample_index, "raw_time": raw_time, "value": float(value) if value is not None else None,
            "quality": quality}


def append_records(batch, normalized):
    """Caller locks the source inside a transaction, including public imports."""
    by_key = {}
    for row in normalized:
        key = (row["point_id"], row["identity"])
        if key in by_key and by_key[key] != row:
            raise IngestionError("conflicting_duplicate_observation", 409)
        by_key[key] = row
    if not by_key:
        return 0
    existing = Observation.objects.filter(point_id__in={k[0] for k in by_key}, identity__in={k[1] for k in by_key}).values(
        "point_id", "identity", "observed_at", "sample_index", "raw_time", "value", "quality")
    for previous in existing:
        key = (previous["point_id"], previous["identity"])
        incoming = by_key.get(key)
        if incoming is not None:
            if previous != incoming:
                raise IngestionError("existing_observation_conflict", 409)
            del by_key[key]
    Observation.objects.bulk_create([Observation(batch=batch, **row) for row in by_key.values()], batch_size=1000)
    return len(by_key)


def batch_result(batch, replayed=False):
    return {"batch_id": batch.pk, "source_key": batch.source.key, "rows_received": batch.rows_received,
            "rows_created": batch.rows_created, "duplicates": batch.rows_received-batch.rows_created,
            "payload_sha256": batch.payload_sha256, "replayed": replayed}


@transaction.atomic
def ingest_payload(source, idempotency_key, payload):
    if not isinstance(idempotency_key, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", idempotency_key):
        raise IngestionError("idempotency_key_required")
    if not isinstance(payload, dict) or set(payload) != {"records"} or not isinstance(payload.get("records"), list):
        raise IngestionError("records_array_required")
    if not 1 <= len(payload["records"]) <= MAX_RECORDS:
        raise IngestionError("batch_size_out_of_range")
    digest = canonical_hash(payload)
    source = DataSource.objects.select_for_update().get(pk=source.pk)
    if source.nature not in (DataSource.Nature.LIVE, DataSource.Nature.REPLAY) or not source.enabled:
        raise IngestionError("source_not_live", 409)
    previous = ImportBatch.objects.filter(source=source, idempotency_key=idempotency_key).first()
    if previous:
        if previous.payload_sha256 != digest:
            raise IngestionError("idempotency_conflict", 409)
        return batch_result(previous, replayed=True)
    points = {point.key: point for point in MeasurementPoint.objects.filter(source=source).select_related("asset", "source")}
    replay = source.nature == DataSource.Nature.REPLAY
    if replay:
        for row in payload['records']:
            if not isinstance(row, dict):
                raise IngestionError('record_must_be_object')
            if row.get('sample_index') is None:
                raise IngestionError('replay_requires_sample_index')
            if 'observed_at' in row:
                raise IngestionError('replay_forbids_observed_at')
    normalized = [normalize_record(row, points, live=not replay) for row in payload["records"]]
    batch = ImportBatch.objects.create(source=source, idempotency_key=idempotency_key, payload_sha256=digest, method="http", rows_received=len(normalized))
    batch.rows_created = append_records(batch, normalized)
    batch.save(update_fields=["rows_created"])
    return batch_result(batch)
