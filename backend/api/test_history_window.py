"""Source-window and display-gap checks; no process/controller model changes."""
from copy import deepcopy
from unittest.mock import patch
from django.test import SimpleTestCase


class HistoryWindowTests(SimpleTestCase):
    def dataset(self):
        return {"metadata": {"units": {"x": None, "y": "kPa"}, "sampling_interval_s": 5},
                "rows": [{"time_s": i * 5, "x": None if i == 2 else float(i), "y": float(i + 10),
                          "segment_id": 1 if i == 3 else 0} for i in range(6)]}

    def query(self, dataset, **parameters):
        with patch("api.views.data.dataset", return_value=dataset):
            return self.client.get("/api/history/", parameters)

    def test_sparse_display_keeps_skipped_missing_and_segment_breaks(self):
        source = self.dataset()
        before = deepcopy(source)
        result = self.query(source, limit=2).json()
        self.assertEqual(result["row_indices"], [0, 5])
        self.assertEqual(result["breaks_by_field"], {"x": [1], "y": []})
        self.assertEqual(result["segment_breaks"], [1])  # Endpoints share ID 0; an intervening segment still breaks the line.
        self.assertEqual(result["rows"], [source["rows"][0], source["rows"][5]])
        self.assertIsNone(result["metadata"]["units"]["x"])
        self.assertEqual(source, before)

    def test_inclusive_window_returns_exact_dense_rows_and_original_indices(self):
        source = self.dataset()
        result = self.query(source, start_index=1, end_index=4, limit=20).json()
        self.assertEqual(result["rows"], source["rows"][1:5])
        self.assertEqual(result["row_indices"], [1, 2, 3, 4])
        self.assertEqual((result["window_start"], result["window_end"], result["total_rows"], result["returned_rows"]), (1, 4, 6, 4))
        self.assertEqual(result["breaks_by_field"]["x"], [])  # Null remains an actual chart point.
        self.assertEqual(result["segment_breaks"], [2, 3])

    def test_single_row_and_empty_source_are_not_fabricated(self):
        single = self.query(self.dataset(), start_index=2, end_index=2).json()
        self.assertEqual(single["row_indices"], [2])
        self.assertIsNone(single["rows"][0]["x"])
        empty = self.query({"metadata": {}, "rows": []}).json()
        self.assertEqual(empty["rows"], [])
        self.assertEqual(empty["row_indices"], [])
        self.assertEqual((empty["window_start"], empty["window_end"]), (0, -1))
        self.assertEqual(empty["breaks_by_field"], {})

    def test_invalid_intervals_and_numeric_inputs_are_rejected(self):
        for params in ({"start_index": -1}, {"end_index": 6}, {"start_index": 4, "end_index": 3},
                       {"start_index": "1.5"}, {"limit": "NaN"}):
            with self.subTest(params=params):
                result = self.query(self.dataset(), **params)
                self.assertEqual(result.status_code, 400)
                self.assertIn("error", result.json())
        self.assertEqual(self.query({"rows": []}, end_index=0).status_code, 400)
        self.assertEqual(self.client.get("/api/history/", {"source": "unknown"}).status_code, 400)

    def test_display_cap_retains_both_window_endpoints(self):
        source = {"rows": [{"time_s": i, "x": float(i)} for i in range(6000)]}
        result = self.query(source, start_index=10, end_index=5000, limit=9999).json()
        self.assertEqual(result["returned_rows"], 2000)
        self.assertEqual((result["row_indices"][0], result["row_indices"][-1]), (10, 5000))
        self.assertEqual(len(set(result["row_indices"])), 2000)
        self.assertEqual(result["breaks_by_field"]["x"], [])

    def test_time_validation_checks_source_rows_hidden_by_display_sampling(self):
        for value, reason in ((None, "invalid_or_missing_time"), (-10, "non_increasing_time")):
            with self.subTest(value=value):
                source = self.dataset()
                source["rows"][2]["time_s"] = value
                result = self.query(source, limit=2).json()
                self.assertEqual(result["row_indices"], [0, 5])
                self.assertEqual(result["time_axis"]["mode"], "index")
                self.assertEqual(result["time_axis"]["checked_rows"], 6)
                self.assertIn(reason, result["time_axis"]["reason_codes"])
                # A later, valid interval does not inherit earlier defects.
                valid = self.query(source, start_index=3, end_index=5).json()
                self.assertEqual(valid["time_axis"]["mode"], "elapsed")

    def test_calendar_time_preserves_local_basis_and_rejects_invalid_dates(self):
        source = {"rows": [{"time": time, "x": i} for i, time in enumerate([
            "2021-02-28T23:00:00", "2021-03-01T00:00:00", "2021-03-01T01:00:00"])]}
        valid = self.query(source, limit=2).json()["time_axis"]
        self.assertEqual((valid["mode"], valid["calendar_basis"]), ("calendar", "source_local"))
        source["rows"][1]["time"] = "2021-02-31T00:00:00"
        invalid = self.query(source, limit=2).json()["time_axis"]
        self.assertEqual(invalid["mode"], "index")
        self.assertIn("invalid_or_missing_time", invalid["reason_codes"])

    def test_mixed_clock_bases_are_not_silently_combined(self):
        for rows in ([{"time_s": 0}, {"time": "2021-01-01T00:00:00"}],
                     [{"time": "2021-01-01T00:00:00"}, {"time": "2021-01-01T01:00:00Z"}]):
            with self.subTest(rows=rows):
                axis = self.query({"rows": rows}).json()["time_axis"]
                self.assertEqual(axis["mode"], "index")
                self.assertIn("mixed_time_basis", axis["reason_codes"])
        explicit = self.query({"rows": [{"time": "2021-01-01T01:00:00+03:00"},
                                          {"time": "2020-12-31T23:00:00Z"}]}).json()["time_axis"]
        self.assertEqual((explicit["mode"], explicit["calendar_basis"]), ("calendar", "utc"))
