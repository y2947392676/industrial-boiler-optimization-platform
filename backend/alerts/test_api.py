"""Real permission, conflict and source-isolation checks; no production data."""
import json
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.utils import timezone

from industrial.models import Asset, DataSource, MeasurementPoint
from operations.models import AuditEvent
from .models import AlertAction, AlertEpisode, WarningRule


class WarningApiTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.admin = get_user_model().objects.create_user("warning-admin", is_superuser=True, is_staff=True)
        self.operator = get_user_model().objects.create_user("warning-operator", is_staff=True)
        self.viewer = get_user_model().objects.create_user("warning-viewer")
        self.source = DataSource.objects.create(key="public-boiler", name="Public boiler record", nature="public_measured")
        self.live = DataSource.objects.create(key="private-live", name="Private factory source", nature="live", token_hash="never-serialize-this")
        self.asset = Asset.objects.create(source=self.source, key="boiler-a", name="Boiler A")
        self.live_asset = Asset.objects.create(source=self.live, key="boiler-b", name="Boiler B")
        self.point = MeasurementPoint.objects.create(source=self.source, asset=self.asset, key="feed", name="Feed", unit="unknown")
        self.live_point = MeasurementPoint.objects.create(source=self.live, asset=self.live_asset, key="pressure", name="Pressure", unit="bar")
        self.rule = WarningRule.objects.create(point=self.point, name="Missing feed record", kind="missing")
        self.live_rule = WarningRule.objects.create(point=self.live_point, name="High pressure", kind="above", threshold=10, severity="critical")
        self.episode = self.make_episode(self.rule)
        self.live_episode = self.make_episode(self.live_rule)
        self.runtime_patch = patch("alerts.runtime.monitor_snapshot", return_value={"status": "ready", "heartbeat_at": None, "error_code": None})
        self.runtime_patch.start()
        self.addCleanup(self.runtime_patch.stop)

    def make_episode(self, rule, **values):
        arguments = {"rule": rule, "source": rule.point.source, "asset": rule.point.asset, "point": rule.point,
                     "scope": "live" if rule.point.source.nature == "live" else "historical", "trigger_key": "sample:1",
                     "rule_snapshot": {"name": rule.name, "kind": rule.kind, "severity": rule.severity, "threshold": rule.threshold},
                     "location_snapshot": {}, "trigger_position": {"sample_index": 1}, "last_position": {"sample_index": 1},
                     "evidence": {"quality": "missing"}, "trigger_value": None}
        arguments.update(values)
        return AlertEpisode.objects.create(**arguments)

    def post(self, path, data, csrf=True):
        headers = {}
        if csrf:
            headers["HTTP_X_CSRFTOKEN"] = self.client.get("/api/ops/session/").json()["csrf_token"]
        return self.client.post(path, json.dumps(data), content_type="application/json", **headers)

    def new_rule(self, **overrides):
        payload = {"name": "Review high value", "source_key": self.source.key, "point_key": self.point.key,
                   "kind": "above", "threshold": 8.5, "clear_threshold": 8, "min_consecutive": 3, "severity": "warning"}
        payload.update(overrides)
        return payload

    def test_guest_summary_never_counts_or_identifies_live_data(self):
        response = self.client.get("/api/alerts/summary/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["counts"], {"total": 1, "active": 1, "unacknowledged": 1})
        self.assertIsNone(data["scopes"]["live"])
        self.assertEqual(data["rules"], {"total": 1, "enabled": 1})
        self.assertEqual(data["sources"], [{"key": self.source.key, "name": self.source.name, "nature": "public_measured"}])
        self.assertNotIn(self.live.key, response.content.decode())
        self.assertNotIn("never-serialize-this", response.content.decode())
        self.assertFalse(data["permissions"]["can_view_live"])

    def test_guest_lists_and_direct_id_protect_live_sources(self):
        for route, key in (("episodes", "episodes"), ("rules", "rules")):
            data = self.client.get(f"/api/alerts/{route}/").json()
            self.assertEqual(data["total"], 1)
            self.assertEqual(len(data[key]), 1)
            self.assertEqual(self.client.get(f"/api/alerts/{route}/?scope=live").json()["total"], 0)
            self.assertEqual(self.client.get(f"/api/alerts/{route}/?source={self.live.key}").json()["total"], 0)
        self.assertEqual(self.client.get(f"/api/alerts/episodes/{self.live_episode.pk}/").status_code, 404)

    def test_authenticated_viewer_can_read_live_but_not_write(self):
        self.client.force_login(self.viewer)
        data = self.client.get("/api/alerts/summary/").json()
        self.assertEqual(data["counts"]["total"], 2)
        self.assertEqual(data["scopes"]["live"]["total"], 1)
        self.assertFalse(data["permissions"]["can_acknowledge"])
        self.assertEqual(self.client.get(f"/api/alerts/episodes/{self.live_episode.pk}/").status_code, 200)
        self.assertEqual(self.post("/api/alerts/rules/", self.new_rule()).status_code, 403)
        self.assertEqual(self.post(f"/api/alerts/episodes/{self.live_episode.pk}/actions/", {"action": "acknowledge", "expected_revision": 1}).status_code, 403)

    def test_episode_location_evidence_and_guidance_are_explicit(self):
        data = self.client.get(f"/api/alerts/episodes/{self.episode.pk}/").json()
        self.assertEqual(data["asset_key"], "boiler-a")
        self.assertEqual(data["point_key"], "feed")
        self.assertEqual(data["scope"], "historical")
        self.assertEqual(data["trigger_position"]["sample_index"], 1)
        self.assertFalse(data["guidance"]["diagnosis_confirmed"])
        self.assertEqual(data["status"], "active_unacknowledged")

    def test_list_filter_and_pagination_apply_before_counting(self):
        self.client.force_login(self.viewer)
        self.make_episode(self.rule, trigger_key="sample:5", condition_active=False, acknowledged=True)
        query = "scope=history&source=public-boiler&asset=boiler-a&point=feed&condition_active=false&acknowledged=true&severity=warning"
        data = self.client.get("/api/alerts/episodes/?" + query).json()
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["episodes"][0]["status"], "cleared_acknowledged")
        data = self.client.get("/api/alerts/episodes/?limit=1&offset=1").json()
        self.assertEqual(data["total"], 3)
        self.assertEqual(len(data["episodes"]), 1)
        self.assertEqual(self.client.get("/api/alerts/episodes/?status=active_acknowledged").json()["total"], 0)

    def test_invalid_query_is_rejected(self):
        for query in ("limit=0", "limit=201", "offset=-1", "offset=1000001", "limit=no", "scope=secret", "severity=fatal", "condition_active=maybe", "acknowledged=1", "status=bad"):
            with self.subTest(query=query):
                self.assertEqual(self.client.get("/api/alerts/episodes/?" + query).status_code, 400)
        self.assertEqual(self.client.get("/api/alerts/rules/?enabled=1").status_code, 400)

    def test_anonymous_mutations_denied(self):
        self.assertEqual(self.post("/api/alerts/rules/", self.new_rule()).status_code, 401)
        self.assertEqual(self.post(f"/api/alerts/episodes/{self.episode.pk}/actions/", {"action": "acknowledge", "expected_revision": 1}).status_code, 401)

    def test_csrf_enforced_even_for_admin_and_operator(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.post("/api/alerts/rules/", self.new_rule(), csrf=False).status_code, 403)
        self.client.force_login(self.operator)
        self.assertEqual(self.post(f"/api/alerts/episodes/{self.episode.pk}/actions/", {"action": "acknowledge", "expected_revision": 1}, csrf=False).status_code, 403)

    def test_only_admin_can_configure_rules(self):
        self.client.force_login(self.operator)
        self.assertEqual(self.post("/api/alerts/rules/", self.new_rule()).status_code, 403)
        self.client.force_login(self.admin)
        response = self.post("/api/alerts/rules/", self.new_rule())
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["revision"], 1)
        self.assertEqual(response.json()["point_key"], self.point.key)
        self.assertTrue(AuditEvent.objects.filter(action="alert.rule.create").exists())

    def test_cross_source_point_and_asset_relations_rejected(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.post("/api/alerts/rules/", self.new_rule(point_key=self.live_point.key)).status_code, 400)
        inconsistent = MeasurementPoint.objects.create(source=self.source, asset=self.live_asset, key="wrong", name="Wrong", unit="")
        self.assertEqual(self.post("/api/alerts/rules/", self.new_rule(point_key=inconsistent.key)).status_code, 400)

    def test_rule_input_is_bounded_and_strict(self):
        self.client.force_login(self.admin)
        changes = [{"threshold": True}, {"threshold": "8"}, {"threshold": float("nan")}, {"threshold": float("inf")}, {"threshold": 10**400},
                   {"min_consecutive": True}, {"min_consecutive": 0}, {"min_consecutive": 10001}, {"clear_threshold": 9},
                   {"enabled": 1}, {"name": ""}, {"name": "x"*201}, {"description": "x"*2001}, {"kind": "damage"}, {"unexpected": "field"}, {"source_key": []}]
        for change in changes:
            with self.subTest(change=change):
                response = self.post("/api/alerts/rules/", self.new_rule(**change))
                self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(self.post("/api/alerts/rules/", []).status_code, 400)
        self.assertEqual(self.post("/api/alerts/rules/", self.new_rule(description="x"*33000)).status_code, 413)

    def test_stale_rule_requires_live_source(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.post("/api/alerts/rules/", self.new_rule(kind="stale", threshold=60, clear_threshold=None, min_consecutive=1)).status_code, 400)
        response = self.post("/api/alerts/rules/", self.new_rule(source_key=self.live.key, point_key=self.live_point.key, kind="stale", threshold=60, clear_threshold=None, min_consecutive=1))
        self.assertEqual(response.status_code, 201, response.content)

    def test_rule_update_requires_current_revision_and_records_audit(self):
        self.client.force_login(self.admin)
        path = f"/api/alerts/rules/{self.rule.pk}/"
        response = self.post(path, {"enabled": False, "expected_revision": 1})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["revision"], 2)
        self.assertTrue(self.episode.condition_active)
        self.assertEqual(self.post(path, {"enabled": True, "expected_revision": 1}).status_code, 409)
        self.assertEqual(self.post(path, {"enabled": True}).status_code, 400)
        self.assertEqual(AuditEvent.objects.filter(action="alert.rule.update").count(), 1)

    def test_rule_change_reason_is_validated_and_kept_in_audit_only(self):
        self.client.force_login(self.admin)
        path = f"/api/alerts/rules/{self.rule.pk}/"
        for bad in (5, ["x"], "x" * 201):
            with self.subTest(reason=bad):
                self.assertEqual(self.post(path, {"enabled": False, "expected_revision": 1, "reason": bad}).status_code, 400)
        response = self.post(path, {"enabled": False, "expected_revision": 1, "reason": "  Calibration review  "})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertNotIn("reason", response.json())
        event = AuditEvent.objects.get(action="alert.rule.update")
        self.assertEqual(event.details["reason"], "Calibration review")
        self.assertEqual(event.details["changed_fields"], ["enabled"])

    def test_executed_rule_definition_is_immutable_and_episode_severity_frozen(self):
        self.client.force_login(self.admin)
        path = f"/api/alerts/rules/{self.live_rule.pk}/"
        response = self.post(path, {"threshold": 12, "expected_revision": 1})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "rule_definition_locked")
        self.assertEqual(self.post(path, {"severity": "warning", "name": "Revised name", "expected_revision": 1}).status_code, 200)
        detail = self.client.get(f"/api/alerts/episodes/{self.live_episode.pk}/").json()
        self.assertEqual(detail["severity"], "critical")
        self.assertEqual(detail["rule_name"], "High pressure")
        self.assertEqual(self.client.get("/api/alerts/episodes/?severity=critical").json()["total"], 1)

    def test_evaluated_stale_rule_is_immutable_even_without_episode(self):
        self.client.force_login(self.admin)
        rule = WarningRule.objects.create(point=self.live_point, name="Freshness", kind="stale", threshold=60, last_evaluated_at=timezone.now())
        response = self.post(f"/api/alerts/rules/{rule.pk}/", {"threshold": 120, "expected_revision": 1})
        self.assertEqual(response.status_code, 409)

    def test_acknowledgement_preserves_active_condition_and_audit(self):
        self.client.force_login(self.operator)
        path = f"/api/alerts/episodes/{self.episode.pk}/actions/"
        response = self.post(path, {"action": "acknowledge", "note": "Investigating collection", "expected_revision": 1})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["revision"], 2)
        self.assertTrue(response.json()["condition_active"])
        self.assertTrue(response.json()["acknowledged"])
        self.assertEqual(response.json()["actions"][0]["action"], "ack")
        self.assertEqual(response.json()["actions"][0]["actor"], self.operator.username)
        self.assertEqual(AuditEvent.objects.get(action="alert.acknowledge").details["condition_active"], True)
        self.assertEqual(self.post(path, {"action": "acknowledge", "expected_revision": 2}).status_code, 409)
        self.assertEqual(AlertAction.objects.filter(episode=self.episode).count(), 1)

    def test_note_does_not_acknowledge_or_clear_and_rejects_stale_revision(self):
        self.client.force_login(self.operator)
        path = f"/api/alerts/episodes/{self.episode.pk}/actions/"
        response = self.post(path, {"action": "note", "note": "Check sensor wiring", "expected_revision": 1})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["acknowledged"])
        self.assertTrue(response.json()["condition_active"])
        self.assertEqual(self.post(path, {"action": "note", "note": "Old screen", "expected_revision": 1}).status_code, 409)
        self.assertEqual(AlertAction.objects.filter(episode=self.episode).count(), 1)

    def test_no_manual_clear_and_no_hidden_write_fields(self):
        self.client.force_login(self.operator)
        path = f"/api/alerts/episodes/{self.episode.pk}/actions/"
        for payload in ({"action": "resolve"}, {"action": "recovered"}, {"action": "clear"}, {"action": "note", "note": " "},
                        {"action": "acknowledge", "condition_active": False}, {"action": "note", "note": "x"*2001}):
            self.assertEqual(self.post(path, {"expected_revision": 1, **payload}).status_code, 400)
        self.episode.refresh_from_db()
        self.assertTrue(self.episode.condition_active)
        self.assertEqual(self.episode.revision, 1)

    def test_detail_actions_are_bounded_and_recent(self):
        AlertAction.objects.bulk_create([AlertAction(episode=self.episode, action="note", note=str(index)) for index in range(205)])
        self.client.force_login(self.viewer)
        data = self.client.get(f"/api/alerts/episodes/{self.episode.pk}/").json()
        self.assertEqual(data["actions_total"], 205)
        self.assertEqual(len(data["actions"]), 200)
        self.assertEqual(data["actions"][0]["note"], "5")
        self.assertEqual(data["actions"][-1]["note"], "204")

    def test_operator_names_and_notes_are_hidden_from_anonymous_readers(self):
        # 2026-11-24 review: anonymous pages (and the temporary public link) showed operator usernames and note text.
        AlertAction.objects.create(episode=self.episode, action="note", note="Valve 3 checked by night shift", actor=self.operator)
        AlertEpisode.objects.filter(pk=self.episode.pk).update(shelved_until=timezone.now() + timedelta(hours=2), shelved_reason="Waiting for spare part")
        anonymous = [self.client.get(f"/api/alerts/episodes/{self.episode.pk}/").json(),
                     self.client.get("/api/alerts/shift-summary/?hours=8&lang=en").json(),
                     self.client.get(f"/api/alerts/episodes/{self.episode.pk}/root-cause/").json(),
                     self.client.get("/api/alerts/episodes/").json()]
        text = json.dumps(anonymous, default=str)
        for secret in ("warning-operator", "Valve 3", "spare part"):
            self.assertNotIn(secret, text)
        detail = anonymous[0]
        self.assertTrue(detail["operator_details_hidden"])
        self.assertEqual(detail["actions"][-1]["action"], "note")
        self.assertEqual(anonymous[1]["facts"]["notes"], 1)
        self.client.force_login(self.viewer)
        signed_in = json.dumps([self.client.get(f"/api/alerts/episodes/{self.episode.pk}/").json(),
                                self.client.get("/api/alerts/shift-summary/?hours=8&lang=en").json()], default=str)
        for secret in ("warning-operator", "Valve 3", "spare part"):
            self.assertIn(secret, signed_in)

    def test_summary_filter_is_source_scoped(self):
        self.client.force_login(self.viewer)
        data = self.client.get("/api/alerts/summary/?source=private-live").json()
        self.assertEqual(data["counts"]["total"], 1)
        self.assertEqual(data["scopes"]["history"]["total"], 0)
        self.assertEqual(data["rules"]["total"], 1)
