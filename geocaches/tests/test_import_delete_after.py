"""The GPX import page's "delete file after import" option."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from geocaches.importers import ImportStats


class DeleteAfterImportTest(TestCase):
    def _import(self, stats):
        with tempfile.TemporaryDirectory() as d:
            gpx = Path(d) / "pq.gpx"
            gpx.write_text("<gpx/>", encoding="utf-8")
            with patch("geocaches.services.import_and_enrich", return_value=stats):
                response = self.client.post(reverse("geocaches:import_gpx"), {
                    "gpx_path": str(gpx), "delete_after_import": "1",
                })
            self.assertEqual(response.status_code, 200)
            return gpx.exists(), response

    def test_deleted_after_clean_import(self):
        exists, _ = self._import(ImportStats(created=2))
        self.assertFalse(exists)

    def test_kept_when_a_cache_failed(self):
        exists, response = self._import(ImportStats(created=2, errors=["GC1: boom"]))
        self.assertTrue(exists)
        self.assertContains(response, "pq.gpx was kept")

    def test_kept_when_nothing_was_imported(self):
        exists, _ = self._import(ImportStats())
        self.assertTrue(exists)
