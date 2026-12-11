import csv
import hashlib
import json
from pathlib import Path
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from industrial.configuration import configure_source
from industrial.models import DataSource, ImportBatch
from industrial.service import IngestionError, append_records, batch_result, canonical_hash, normalize_record


class Command(BaseCommand):
    help = "Import a provenance manifest and normalized CSV atomically; repeats are idempotent."

    def add_arguments(self, parser):
        parser.add_argument("manifest")

    def handle(self, *args, **options):
        try:
            result = self.run_import(Path(options["manifest"]).resolve())
        except (IngestionError, ValidationError, ValueError, OSError, KeyError, TypeError) as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(json.dumps(result, ensure_ascii=False))

    @transaction.atomic
    def run_import(self, path):
        manifest = json.loads(path.read_text(encoding="utf-8-sig"))
        definition = manifest["observations"]
        if definition.get("format") != "csv":
            raise IngestionError("only_csv_supported")
        csv_path = (path.parent / definition["path"]).resolve()
        if not csv_path.is_relative_to(path.parent):
            raise IngestionError("csv_path_outside_manifest_directory")
        with csv_path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != definition["sha256"]:
            raise IngestionError("csv_sha256_mismatch")
        source, points = configure_source(manifest)
        if source.nature == DataSource.Nature.LIVE:
            raise IngestionError("live_source_requires_ingest_api")
        source = DataSource.objects.select_for_update().get(pk=source.pk)
        payload_hash = canonical_hash(manifest)
        key = "file:"+payload_hash
        previous = ImportBatch.objects.filter(source=source, idempotency_key=key).first()
        if previous:
            return batch_result(previous, replayed=True)
        batch = ImportBatch.objects.create(source=source, idempotency_key=key, payload_sha256=payload_hash,
                                           file_sha256=digest, manifest=manifest, method="public_import")
        pending = []
        with csv_path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if not {"point_key", "value", "quality"}.issubset(reader.fieldnames or []):
                raise IngestionError("csv_required_columns_missing")
            for row in reader:
                row["value"] = float(row["value"]) if row["value"] != "" else None
                row["sample_index"] = int(row["sample_index"]) if row.get("sample_index") not in (None, "") else None
                pending.append(normalize_record(row, points))
                batch.rows_received += 1
                if len(pending) == 1000:
                    batch.rows_created += append_records(batch, pending)
                    pending.clear()
                    if batch.rows_received % 100000 == 0:
                        self.stderr.write(f"Validated {batch.rows_received} observations (transaction pending)")
        batch.rows_created += append_records(batch, pending)
        if not batch.rows_received:
            raise IngestionError("empty_observation_file")
        if definition.get("rows") is not None and definition["rows"] != batch.rows_received:
            raise IngestionError("csv_row_count_mismatch")
        batch.save(update_fields=["rows_received", "rows_created"])
        return batch_result(batch)
