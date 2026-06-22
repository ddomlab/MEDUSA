"""
Tests for the pth -> ELN reporting added to MedusaYAMLInterpreter:
_pth_stats, _log_pth, and _eln_patch_extra_fields.

Run with: python3 -m unittest discover -s tests
"""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import experimentrunner as er


def make_interpreter(eln_exp_id=55, api_key="test-key"):
    """Build a MedusaYAMLInterpreter without running its heavy __init__."""
    instance = er.MedusaYAMLInterpreter.__new__(er.MedusaYAMLInterpreter)
    instance.logger = MagicMock()
    instance.eln_exp_id = eln_exp_id
    instance._load_eln_api_key = lambda: api_key
    return instance


def mock_response(json_data=None, status_code=200):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data
    resp.raise_for_status.return_value = None
    return resp


SAMPLE_READINGS = [
    {
        "time": 1,
        "device_id": "lab-1",
        "MS5611 Pressure": 100840.8,
        "SHT31 Temperature": 20.58,
        "SHT31 Relative Humidity": 31.26,
    },
    {
        "time": 2,
        "device_id": "lab-1",
        "MS5611 Pressure": 100850.2,
        "SHT31 Temperature": 20.60,
        "SHT31 Relative Humidity": 31.30,
    },
]


class PthStatsTests(unittest.TestCase):
    def test_mean_and_stdev_per_channel(self):
        stats = er.MedusaYAMLInterpreter._pth_stats(None, SAMPLE_READINGS)
        self.assertAlmostEqual(stats["pressure"]["mean"], 100845.5)
        self.assertAlmostEqual(stats["temperature"]["mean"], 20.59)
        self.assertAlmostEqual(stats["humidity"]["mean"], 31.28)
        self.assertIsNotNone(stats["pressure"]["stdev"])
        self.assertIsNotNone(stats["temperature"]["stdev"])
        self.assertIsNotNone(stats["humidity"]["stdev"])

    def test_single_reading_has_no_stdev(self):
        stats = er.MedusaYAMLInterpreter._pth_stats(None, [SAMPLE_READINGS[0]])
        self.assertEqual(stats["pressure"]["mean"], 100840.8)
        self.assertIsNone(stats["pressure"]["stdev"])

    def test_ignores_non_numeric_and_unmatched_keys(self):
        readings = [{"time": 1, "device_id": "lab-1", "note": "calibration run"}]
        stats = er.MedusaYAMLInterpreter._pth_stats(None, readings)
        for category in ("pressure", "temperature", "humidity"):
            self.assertIsNone(stats[category]["mean"])
            self.assertIsNone(stats[category]["stdev"])


class LogPthTests(unittest.TestCase):
    def setUp(self):
        self.instance = make_interpreter()
        self.start = er.datetime(2026, 6, 20, 10, 0)
        self.end = er.datetime(2026, 6, 22, 10, 17)

    @patch("experimentrunner.requests.patch")
    @patch("experimentrunner.requests.post")
    @patch("experimentrunner.requests.get")
    def test_uploads_raw_json_and_patches_extra_fields(self, mock_get, mock_post, mock_patch):
        captured_upload = {}

        def capture_post(url, headers=None, files=None):
            name, file_obj, mime = files["file"]
            captured_upload["name"] = name
            captured_upload["mime"] = mime
            captured_upload["content"] = json.loads(file_obj.read())
            return mock_response({"status": "success"})

        mock_get.side_effect = [
            mock_response(SAMPLE_READINGS),  # GET /pth/api/range
            mock_response({"metadata": json.dumps({"extra_fields": {}})}),  # GET experiment
        ]
        mock_post.side_effect = capture_post
        mock_patch.return_value = mock_response({})

        self.instance._log_pth(start=self.start, end=self.end)

        # Raw readings uploaded as a json file, not yaml
        self.assertEqual(captured_upload["name"], "pth.json")
        self.assertEqual(captured_upload["mime"], "application/json")
        self.assertEqual(captured_upload["content"], SAMPLE_READINGS)

        # Metadata PATCH payload
        self.assertEqual(mock_patch.call_count, 1)
        _, patch_kwargs = mock_patch.call_args
        sent_metadata = json.loads(patch_kwargs["json"]["metadata"])
        extra_fields = sent_metadata["extra_fields"]

        # PTH Data Request field removed; dashboard link kept
        self.assertNotIn("PTH Data Request", extra_fields)
        self.assertIn("PTH Dashboard View", extra_fields)
        self.assertTrue(extra_fields["PTH Dashboard View"]["value"].startswith(
            "https://eln.ddomlab.org:5000/pth/dashboard?"
        ))

        # Time window fields
        self.assertEqual(extra_fields["Start Time"]["value"], "2026-06-20T10:00")
        self.assertEqual(extra_fields["End Time"]["value"], "2026-06-22T10:17")

        # Averages + standard deviations for each physical channel
        self.assertEqual(extra_fields["Average Pressure"]["value"], "100845.50")
        self.assertNotEqual(extra_fields["Pressure Std Dev"]["value"], "")
        self.assertEqual(extra_fields["Average Temperature"]["value"], "20.59")
        self.assertNotEqual(extra_fields["Temperature Std Dev"]["value"], "")
        self.assertEqual(extra_fields["Average Humidity"]["value"], "31.28")
        self.assertNotEqual(extra_fields["Humidity Std Dev"]["value"], "")

        # Explicit ordering via position (eLabFTW ignores JSON key order)
        expected_positions = {
            "Start Time": 1,
            "End Time": 2,
            "Average Pressure": 3,
            "Pressure Std Dev": 4,
            "Average Temperature": 5,
            "Temperature Std Dev": 6,
            "Average Humidity": 7,
            "Humidity Std Dev": 8,
            "PTH Dashboard View": 9,
        }
        for name, position in expected_positions.items():
            self.assertEqual(extra_fields[name]["position"], position)
        self.assertEqual(set(extra_fields), set(expected_positions))

    @patch("experimentrunner.requests.get")
    def test_skips_when_api_key_missing(self, mock_get):
        self.instance._load_eln_api_key = lambda: None
        self.instance._log_pth(start=self.start, end=self.end)
        mock_get.assert_not_called()

    @patch("experimentrunner.requests.get", side_effect=er.requests.exceptions.ConnectionError("down"))
    @patch("experimentrunner.requests.patch")
    def test_skips_metadata_update_when_fetch_fails(self, mock_patch, mock_get):
        self.instance._log_pth(start=self.start, end=self.end)
        mock_patch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
