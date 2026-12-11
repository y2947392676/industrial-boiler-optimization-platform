import csv
import hashlib
import io
import json
import tempfile
from pathlib import Path
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase
from .models import Asset, DataSource, ImportBatch, MeasurementPoint, Observation


class IngestionTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.token = "isolated-test-source-token-never-a-production-secret"
        self.source = DataSource.objects.create(key="live-a", name="Isolated source", nature="live", token_hash=hashlib.sha256(self.token.encode()).hexdigest())
        self.asset = Asset.objects.create(source=self.source, key="boiler-a", name="Boiler A")
        self.point = MeasurementPoint.objects.create(source=self.source, asset=self.asset, key="pressure", name="Pressure", unit="bar")

    def record(self, **updates):
        row = {"point_key": "pressure", "observed_at": "2025-01-01T12:00:00+03:00", "value": 4.5, "quality": "good"}
        row.update(updates)
        return row

    def post(self, records=None, key="batch-1", token=None, **kwargs):
        return self.client.post("/api/industrial/ingest/live-a/", json.dumps({"records": [self.record()] if records is None else records}), content_type="application/json", HTTP_AUTHORIZATION="Bearer "+(self.token if token is None else token), HTTP_IDEMPOTENCY_KEY=key, **kwargs)

    def test_token_ingestion_without_session_or_csrf(self):
        response = self.post()
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["rows_created"], 1)
        row = Observation.objects.get()
        self.assertEqual(row.observed_at.isoformat(), "2025-01-01T09:00:00+00:00")
        self.assertEqual(row.point.source_id, self.source.pk)

    def test_idempotent_retry_and_payload_conflict(self):
        self.assertEqual(self.post().status_code, 201)
        self.assertTrue(self.post().json()["replayed"])
        self.assertEqual(self.post([self.record(value=4.6)]).status_code, 409)
        self.assertEqual(Observation.objects.count(), 1)
        self.assertEqual(ImportBatch.objects.count(), 1)

    def test_same_observation_in_new_batch_is_duplicate_and_conflicts_do_not_overwrite(self):
        self.post()
        self.assertEqual(self.post(key="retry-new-key").json()["rows_created"], 0)
        response = self.post([self.record(value=9)], key="bad-new-key")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Observation.objects.get().value, 4.5)
        self.assertEqual(ImportBatch.objects.count(), 2)

    def test_invalid_credentials_and_admin_session_cannot_replace_source_token(self):
        self.assertEqual(self.post(token="wrong").status_code, 401)
        user = get_user_model().objects.create_user("industrial-admin", is_superuser=True, is_staff=True)
        self.client.force_login(user)
        self.assertEqual(self.post(token="").status_code, 401)
        self.assertEqual(Observation.objects.count(), 0)

    def test_disabled_or_public_source_cannot_ingest(self):
        self.source.enabled = False
        self.source.save()
        self.assertEqual(self.post().status_code, 401)
        self.source.enabled, self.source.nature = True, "public_measured"
        self.source.save()
        self.assertEqual(self.post().status_code, 401)

    def test_point_and_asset_cannot_cross_source_boundary(self):
        for record in (self.record(point_key="unknown"), self.record(source_key="other"), self.record(asset_key="other")):
            self.assertEqual(self.post([record]).status_code, 400)
        self.assertEqual(Observation.objects.count(), 0)

    def test_bulk_failure_rolls_back_whole_batch(self):
        response = self.post([self.record(), self.record(point_key="unknown")])
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Observation.objects.count(), 0)
        self.assertEqual(ImportBatch.objects.count(), 0)

    def test_numeric_and_quality_validation(self):
        cases = [("9", "good"), (True, "good"), (10**400, "good"), (float("inf"), "good"), (float("nan"), "good"), (None, "good"), (4.5, "missing"), (3, "invented")]
        for value, quality in cases:
            with self.subTest(value=value, quality=quality):
                self.assertEqual(self.post([self.record(value=value, quality=quality)]).status_code, 400)
        self.assertEqual(self.post([self.record(value=None, quality="missing")]).status_code, 201)

    def test_timestamp_must_have_timezone_and_not_be_in_future(self):
        for value in (None, "", "not-time", "2025-01-01T12:00:00", "2099-01-01T00:00:00Z", "0001-01-01T00:00:00+01:00", "0999-01-01T00:00:00Z"):
            self.assertEqual(self.post([self.record(observed_at=value)]).status_code, 400)

    def test_idempotency_and_batch_limits(self):
        self.assertEqual(self.post(key="").status_code, 400)
        self.assertEqual(self.post([]).status_code, 400)
        self.assertEqual(self.post([self.record()]*1001).status_code, 400)
        response = self.client.post("/api/industrial/ingest/live-a/", "x"*262145, content_type="application/json", HTTP_AUTHORIZATION="Bearer "+self.token)
        self.assertEqual(response.status_code, 413)

    def test_regular_writes_still_require_session_and_csrf(self):
        response = self.client.post("/api/ops/settings/", "{}", content_type="application/json", HTTP_AUTHORIZATION="Bearer "+self.token)
        self.assertIn(response.status_code, (401, 403))

    def test_query_pagination_summary_and_no_token_leak(self):
        self.client.force_login(get_user_model().objects.create_user("industrial-reader"))
        self.post([self.record(), self.record(observed_at="2025-01-01T12:00:05+03:00", value=None, quality="missing")])
        response = self.client.get("/api/industrial/observations/?source=live-a&point=pressure&limit=1&offset=1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total"], 2)
        self.assertEqual(response.json()["summary"]["missing"], 1)
        self.assertIsNone(response.json()["observations"][0]["value"])
        self.assertEqual(self.client.get("/api/industrial/observations/?source=live-a&point=pressure&limit=1001").status_code, 400)
        self.assertEqual(self.client.get("/api/industrial/observations/?point=pressure").status_code, 400)
        source_data = self.client.get("/api/industrial/sources/").json()
        self.assertEqual(source_data["sources"][0]["observation_count"], 2)
        self.assertNotIn("token", json.dumps(source_data))

    def test_anonymous_users_cannot_read_live_source_data(self):
        self.post()
        self.assertEqual(self.client.get("/api/industrial/sources/").json()["sources"], [])
        self.assertEqual(self.client.get("/api/industrial/points/?source=live-a").status_code, 401)
        self.assertEqual(self.client.get("/api/industrial/observations/?source=live-a&point=pressure").status_code, 401)


class ManifestImportTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.csv_path = self.folder / "observations.csv"
        self.csv_path.write_text("point_key,sample_index,observed_at,value,quality,raw_time\npressure,0,,4.5,good,2022-01-01 12:00:00\npressure,1,,,missing,2022-01-01 12:00:05\n", encoding="utf-8")
        self.manifest = {"source": {"key": "public-a", "name": "Public sample", "nature": "public_measured", "metadata": {"timezone": None}},
                         "assets": [{"key": "boiler-a", "name": "Boiler A"}],
                         "points": [{"key": "pressure", "asset_key": "boiler-a", "name": "Pressure", "unit": "unknown"}],
                         "observations": {"path": "observations.csv", "format": "csv", "sha256": hashlib.sha256(self.csv_path.read_bytes()).hexdigest(), "rows": 2}}
        self.path = self.folder / "manifest.json"

    def run_import(self):
        self.path.write_text(json.dumps(self.manifest), encoding="utf-8")
        out = io.StringIO()
        call_command("import_industrial_data", str(self.path), stdout=out, stderr=io.StringIO())
        return json.loads(out.getvalue())

    def test_import_retains_unknown_timezone_missing_values_and_replays_idempotently(self):
        result = self.run_import()
        self.assertEqual(result["rows_created"], 2)
        row = Observation.objects.first()
        self.assertIsNone(row.observed_at)
        self.assertEqual(row.raw_time, "2022-01-01 12:00:00")
        self.assertEqual(row.sample_index, 0)
        self.assertIsNone(Observation.objects.last().value)
        self.assertTrue(self.run_import()["replayed"])
        self.assertEqual(Observation.objects.count(), 2)
        self.assertEqual(ImportBatch.objects.count(), 1)

    def test_tampered_file_rejected_before_creating_source(self):
        self.csv_path.write_text("tampered", encoding="utf-8")
        with self.assertRaises(CommandError):
            self.run_import()
        self.assertEqual(DataSource.objects.count(), 0)

    def test_incorrect_declared_row_count_rolls_back_all(self):
        self.manifest["observations"]["rows"] = 3
        with self.assertRaises(CommandError):
            self.run_import()
        self.assertEqual(Observation.objects.count(), 0)
        self.assertEqual(DataSource.objects.count(), 0)

    def test_live_configuration_keeps_secret_out_of_database_and_stdout(self):
        self.manifest["source"]["nature"] = "live"
        self.path.write_text(json.dumps(self.manifest), encoding="utf-8")
        token_path = self.folder / "gateway.token"
        out = io.StringIO()
        call_command("configure_industrial_source", str(self.path), token_output=str(token_path), stdout=out)
        token = token_path.read_text().strip()
        self.assertGreaterEqual(len(token), 32)
        self.assertEqual(DataSource.objects.get().token_hash, hashlib.sha256(token.encode()).hexdigest())
        self.assertNotIn(token, out.getvalue())
        with self.assertRaises(CommandError):
            call_command("configure_industrial_source", str(self.path), token_output=str(token_path), stdout=io.StringIO())


class DisplayNameTests(TestCase):
    """English and Russian names for the public sources (display_names.json), 2026-11-08."""

    def test_sources_api_maps_imported_names_to_translations(self):
        source = DataSource.objects.create(key="tupras_boiler_2013", name="TUPRAS 炼厂蒸汽锅炉公开历史实测", nature="public_measured")
        asset = Asset.objects.create(source=source, key="tupras_boiler_01", name="TUPRAS 公开数据锅炉")
        MeasurementPoint.objects.create(source=source, asset=asset, key="steam_flow", name="出口蒸汽流量", unit="t/h")
        MeasurementPoint.objects.create(source=source, asset=asset, key="unlisted", name="未列入的测点", unit="")
        other = DataSource.objects.create(key="other", name="其他来源", nature="replay")
        rows = {row["key"]: row for row in Client().get("/api/industrial/sources/").json()["sources"]}
        names = rows["tupras_boiler_2013"]["display_names"]
        self.assertEqual(names["出口蒸汽流量"], {"en": "Outlet steam flow", "ru": "Расход пара на выходе"})
        self.assertEqual(names["TUPRAS 公开数据锅炉"]["en"], "TUPRAS public-data boiler")
        self.assertIn("TUPRAS 炼厂蒸汽锅炉公开历史实测", names)
        self.assertNotIn("未列入的测点", names)
        self.assertEqual(rows[other.key]["display_names"], {})

    def test_every_public_manifest_name_has_english_and_russian(self):
        from .display_names import table, LANGUAGES
        root = Path(__file__).resolve().parents[2] / "data" / "public_ingestion"
        manifests = sorted(root.glob("*/manifest.json"))
        self.assertTrue(manifests)
        for path in manifests:
            manifest = json.loads(path.read_text(encoding="utf-8-sig"))
            spec = table()[manifest["source"]["key"]]
            entries = [spec["source"]] + [spec["assets"][a["key"]] for a in manifest.get("assets", [])] \
                + [spec["points"][p["key"]] for p in manifest.get("points", [])]
            for entry in entries:
                for language in LANGUAGES:
                    with self.subTest(manifest=path.parent.name, language=language):
                        self.assertTrue(entry[language].strip())
                        self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in entry[language]))
