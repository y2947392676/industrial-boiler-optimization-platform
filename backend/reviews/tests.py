import json
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import Client, TestCase
from api.models import Experiment
from .models import EventReview, ReviewEntry


class EventReviewTests(TestCase):
    def setUp(self):
        self.operator = get_user_model().objects.create_user("review-operator", password="fixture-password")
        self.operator.groups.add(Group.objects.get_or_create(name="operator")[0])
        self.viewer = get_user_model().objects.create_user("review-viewer")
        self.experiment = Experiment.objects.create(configuration={}, kpis={}, metadata={}, result={"timesteps": [
            {"minute": 1, "events": []}, {"minute": 2, "events": ["pressure_low"]},
            {"minute": 3, "events": ["pressure_low"]}, {"minute": 4, "events": []},
        ]})
        self.payload = {"experiment_id": self.experiment.pk, "event_key": "pressure_low:1", "event_code": "pressure_low", "event_minute": 2, "action": "acknowledge", "note": "", "expected_revision": 0}

    def post(self, **changes):
        return self.client.post("/api/reviews/", json.dumps({**self.payload, **changes}), content_type="application/json")

    def test_guest_and_viewer_cannot_write(self):
        self.assertEqual(self.post().status_code, 401)
        self.client.force_login(self.viewer)
        self.assertEqual(self.post().status_code, 403)
        self.assertFalse(EventReview.objects.exists())

    def test_acknowledge_note_resolve_reopen_retains_history(self):
        self.client.force_login(self.operator)
        self.assertEqual(self.post().json()["revision"], 1)
        self.assertEqual(self.post(action="note", note="Checked stored pressure bounds", expected_revision=1).json()["revision"], 2)
        closed = self.post(action="resolve", note="Inspected subsequent recorded frames", expected_revision=2).json()
        self.assertEqual(closed["status"], "resolved")
        self.assertEqual(len(closed["notes"]), 3)
        self.assertEqual(closed["notes"][0]["actor"], self.operator.username)
        reopened = self.post(action="reopen", note="Additional evidence needed", expected_revision=3).json()
        self.assertEqual(reopened["status"], "acknowledged")
        self.assertEqual(reopened["revision"], 4)
        self.experiment.refresh_from_db()
        self.assertEqual(self.experiment.result["timesteps"][1]["events"], ["pressure_low"])

    def test_stale_revision_does_not_overwrite(self):
        self.client.force_login(self.operator)
        self.post()
        self.assertEqual(self.post(action="resolve", note="stale write", expected_revision=0).status_code, 409)
        self.assertEqual(ReviewEntry.objects.count(), 1)

    def test_repeated_creation_does_not_duplicate(self):
        self.client.force_login(self.operator)
        self.post()
        self.assertEqual(self.post().status_code, 409)
        self.assertEqual(EventReview.objects.count(), 1)

    def test_event_identity_must_match_immutable_record(self):
        self.client.force_login(self.operator)
        for changes in ({"event_minute": 3}, {"event_key": "pressure_low:2", "event_minute": 3}, {"event_key": "pressure_high:1", "event_code": "pressure_high"}, {"event_key": "pressure_low:99"}, {"event_minute": True}):
            with self.subTest(changes=changes):
                self.assertEqual(self.post(**changes).status_code, 400)
        self.assertFalse(EventReview.objects.exists())

    def test_ambiguous_time_is_not_reviewable(self):
        self.client.force_login(self.operator)
        self.experiment.result["timesteps"][2]["minute"] = 2
        self.experiment.save()
        self.assertEqual(self.post().status_code, 400)

    def test_reason_and_transition_required(self):
        self.client.force_login(self.operator)
        self.assertEqual(self.post(action="resolve", note="reason").status_code, 409)
        self.post()
        self.assertEqual(self.post(action="resolve", expected_revision=1).status_code, 400)
        self.assertEqual(self.post(action="reopen", note="reason", expected_revision=1).status_code, 409)

    def test_public_read_separated_from_physical_event_state(self):
        self.client.force_login(self.operator)
        self.post()
        self.client.logout()
        result = self.client.get(f"/api/reviews/?experiment_id={self.experiment.pk}").json()
        self.assertEqual(result["scope"], "recorded_simulation_review")
        self.assertEqual(result["reviews"][0]["status"], "acknowledged")

    def test_csrf_is_enforced_on_mutation(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.operator)
        self.assertEqual(client.post("/api/reviews/", json.dumps(self.payload), content_type="application/json").status_code, 403)

    def test_review_and_audit_commit_atomically(self):
        self.client.force_login(self.operator)
        with patch("reviews.views.record_event", side_effect=RuntimeError("audit storage failure")):
            with self.assertRaises(RuntimeError):
                self.post()
        self.assertFalse(EventReview.objects.exists())
        self.assertFalse(ReviewEntry.objects.exists())
