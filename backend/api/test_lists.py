"""List contracts: true paging, local-day filters, bounded queries and visibility."""
from datetime import datetime, timezone
from unittest.mock import patch
import uuid
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from jobs.models import Job
from operations.permissions import role_for
from .models import Experiment


class PaginatedListsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user("list-operator", is_staff=True)
        cls.other = get_user_model().objects.create_user("list-other", is_staff=True)
        cls.viewer = get_user_model().objects.create_user("list-viewer")
        cls.admin = get_user_model().objects.create_user("list-admin", is_staff=True, is_superuser=True)
        cls.stamp = datetime(2026, 10, 4, 9, tzinfo=timezone.utc)
        Experiment.objects.bulk_create([Experiment(configuration={"scenario": "surge" if i % 2 else "steady"}, kpis={"fuel_kg": i}, metadata={"fixture": True}, result={"expensive": "x" * 5000}) for i in range(55)])
        # MySQL does not populate auto-increment IDs on bulk-created instances.
        # Read the saved rows so boundary tests update actual persisted records.
        cls.records = list(Experiment.objects.order_by("id"))
        Experiment.objects.all().update(created_at=cls.stamp)
        Job.objects.bulk_create([Job(id=uuid.UUID(int=i+1), owner=cls.other, kind="simulation", status="succeeded",
                                    configuration={"scenario": "surge" if i % 2 else "steady"}, idempotency_key=str(i), payload_sha256="f"*64,
                                    result={"expensive": "x" * 5000}) for i in range(55)])
        cls.own_active = Job.objects.create(owner=cls.owner, kind="simulation", status="queued", configuration={"scenario": "surge"}, idempotency_key="own-active", payload_sha256="e"*64)
        cls.other_active = Job.objects.create(owner=cls.other, kind="optimization", status="running", configuration={"demand": 46}, idempotency_key="other-active", payload_sha256="d"*64)
        Job.objects.all().update(created_at=cls.stamp)

    def test_defaults_preserve_array_fields_and_page_metadata(self):
        for endpoint, key in (("experiments", "experiments"), ("jobs", "jobs")):
            value = self.client.get(f"/api/{endpoint}/").json()
            self.assertEqual(len(value[key]), 20)
            self.assertEqual((value["page"], value["page_size"], value["total"], value["total_pages"]), (1, 20, 55, 3))
            self.assertTrue(value["has_next"])
            self.assertFalse(value["has_previous"])
            self.assertTrue(all("result" not in item for item in value[key]))

    def test_old_records_are_reachable_with_stable_tie_break_order(self):
        expected = list(Experiment.objects.order_by("-created_at", "-id").values_list("id", flat=True))
        actual = []
        for page in range(1, 4):
            value = self.client.get(f"/api/experiments/?page={page}").json()
            actual.extend(row["id"] for row in value["experiments"])
        self.assertEqual(actual, expected)
        self.assertEqual(len(set(actual)), 55)
        value = self.client.get("/api/experiments/?page=999999&page_size=20").json()
        self.assertEqual(value["page"], 3)
        self.assertEqual(len(value["experiments"]), 15)
        self.assertFalse(value["has_next"])
        self.assertTrue(value["has_previous"])

    def test_filters_include_whole_project_timezone_day(self):
        before, boundary, ending, after = self.records[:4]
        for record, stamp in [(before, datetime(2026, 10, 3, 20, 59, 59, tzinfo=timezone.utc)),
                              (boundary, datetime(2026, 10, 3, 21, tzinfo=timezone.utc)),
                              (ending, datetime(2026, 10, 4, 20, 59, 59, tzinfo=timezone.utc)),
                              (after, datetime(2026, 10, 4, 21, tzinfo=timezone.utc))]:
            Experiment.objects.filter(pk=record.pk).update(created_at=stamp)
        value = self.client.get("/api/experiments/?date_from=2026-10-04&date_to=2026-10-04&page_size=100").json()
        identities = {row["id"] for row in value["experiments"]}
        self.assertIn(boundary.pk, identities)
        self.assertIn(ending.pk, identities)
        self.assertNotIn(before.pk, identities)
        self.assertNotIn(after.pk, identities)
        filtered = self.client.get("/api/experiments/?scenario=surge&page_size=100").json()
        self.assertEqual(filtered["total"], 27)
        self.assertTrue(all(row["configuration"]["scenario"] == "surge" for row in filtered["experiments"]))

    def test_invalid_and_duplicate_list_parameters_fail_instead_of_being_ignored(self):
        bad = ["page=0", "page=-1", "page=1.2", "page_size=0", "page_size=101", "page=1&page=2",
               "date_from=2026-02-30", "date_to=2026-10-04T12:00:00", "date_from=2026-10-05&date_to=2026-10-04",
               "date_to=9999-12-31", "scenario=unknown", "other=1"]
        for endpoint in ("experiments", "jobs"):
            for query in bad:
                with self.subTest(endpoint=endpoint, query=query):
                    self.assertEqual(self.client.get(f"/api/{endpoint}/?{query}").status_code, 400)
        for query in ("status=unknown", "kind=unknown"):
            self.assertEqual(self.client.get("/api/jobs/?"+query).status_code, 400)

    def test_empty_result_has_a_valid_single_page(self):
        value = self.client.get("/api/experiments/?date_from=2027-01-01&page=9").json()
        self.assertEqual(value["experiments"], [])
        self.assertEqual((value["page"], value["total"], value["total_pages"]), (1, 0, 1))
        self.assertFalse(value["has_next"])
        self.assertFalse(value["has_previous"])

    def test_job_filters_and_counts_preserve_permission_boundaries(self):
        self.assertEqual(self.client.get("/api/jobs/?status=active").json()["total"], 0)
        self.client.force_login(self.owner)
        owned = self.client.get("/api/jobs/?status=active&page_size=1").json()
        self.assertEqual(owned["total"], 1)
        self.assertEqual(owned["jobs"][0]["id"], str(self.own_active.pk))
        self.assertTrue(owned["jobs"][0]["can_cancel"])
        self.assertEqual(self.client.get("/api/jobs/?kind=optimization").json()["total"], 0)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get("/api/jobs/?status=active").json()["total"], 2)
        other = self.client.get("/api/jobs/?status=running&kind=optimization").json()["jobs"][0]
        self.assertEqual(other["id"], str(self.other_active.pk))
        self.assertTrue(other["can_cancel"])
        self.assertEqual(self.client.get("/api/jobs/?scenario=steady&status=succeeded").json()["total"], 28)

    def test_summary_sql_never_loads_result_and_viewer_role_is_computed_once(self):
        self.client.force_login(self.viewer)
        with patch("operations.permissions.role_for", wraps=role_for) as roles, CaptureQueriesContext(connection) as queries:
            result = self.client.get("/api/jobs/?page_size=100")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(roles.call_count, 1)
        self.assertTrue(all(not row["can_cancel"] and not row["can_retry"] for row in result.json()["jobs"]))
        self.assertFalse(any('"jobs_job"."result"' in item["sql"] for item in queries))
        self.assertLessEqual(len(queries), 5, "list queries must not grow per displayed job")
        with CaptureQueriesContext(connection) as queries:
            self.client.get("/api/experiments/?page_size=100")
        self.assertFalse(any('"api_experiment"."result"' in item["sql"] for item in queries))
