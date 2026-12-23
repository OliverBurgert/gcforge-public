"""Downloading, replacing and serving offline map areas."""

import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from django.test import TestCase
from django.urls import reverse

from preferences.models import OfflineMapArea, UserPreference
from preferences.services import offline_maps, offline_task


class OfflineMapsTest(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        UserPreference.set("offline_maps_dir", tmp.name)
        self.area = OfflineMapArea.objects.create(
            name="A", bbox_min_lon=9, bbox_min_lat=48, bbox_max_lon=9.1, bbox_max_lat=48.1, source_url="https://x/",
        )
        self.file = self.dir / f"area_{self.area.pk}.pmtiles"

    def _download(self, content=b"new", error=None):
        def extract(dest_path, **kwargs):
            Path(dest_path).write_bytes(content)
            if error:
                raise error

        with patch.object(offline_maps, "_extract_pmtiles", side_effect=extract):
            offline_maps.download_area(self.area.pk)

    def test_failed_update_keeps_the_previous_file(self):
        self._download(b"old")
        with self.assertRaises(RuntimeError):
            self._download(b"half", RuntimeError("offline"))
        self.assertEqual(self.file.read_bytes(), b"old")
        self.assertEqual([p.name for p in self.dir.iterdir()], [self.file.name])
        self.area.refresh_from_db()
        self.assertEqual((self.area.status, self.area.error_message), ("ready", "offline"))

    def test_area_deleted_during_the_download_leaves_no_file(self):
        def extract(dest_path, **kwargs):
            Path(dest_path).write_bytes(b"x")
            OfflineMapArea.objects.all().delete()

        with patch.object(offline_maps, "_extract_pmtiles", side_effect=extract):
            offline_maps.download_area(self.area.pk)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_download_can_be_started_again_after_a_crash(self):
        OfflineMapArea.objects.update(status="downloading")
        with patch.object(offline_task, "run_offline_download", return_value="t") as run:
            self.client.post(reverse("preferences:offline_start_download", args=[self.area.pk]))
        run.assert_called_once()
        self.assertNotContains(self.client.get(reverse("preferences:offline_areas_partial")), "disabled")

    def test_tiles_are_spooled_and_read_back(self):
        source = bytes(range(200))

        def get(url, headers, **kwargs):
            start, end = (int(n) for n in headers["Range"][6:].split("-"))
            response = MagicMock(status_code=206, content=source[start:end + 1])
            response.__enter__.return_value = response
            return response

        ranges = {7: (150, 20), 3: (10, 5), 5: (15, 5)}
        with tempfile.TemporaryFile() as spool, patch("requests.Session.get", side_effect=get):
            positions = offline_maps._fetch_ranges_parallel("https://x/", ranges, spool, max_gap=0)
            for tile, (offset, length) in ranges.items():
                position, size = positions[tile]
                spool.seek(position)
                self.assertEqual(spool.read(size), source[offset:offset + length])

    def test_server_ignoring_the_range_is_refused(self):
        session = MagicMock()
        session.get.return_value.status_code = 200
        with self.assertRaises(RuntimeError):
            offline_maps._range_get(session, "https://x/", 0, 10, 5)

    def test_serving_ranges(self):
        self._download(b"0123456789")
        url = reverse("preferences:serve_pmtiles", args=[self.area.pk])

        def fetch(value):
            r = self.client.get(url, HTTP_RANGE=value)
            return r.status_code, b"".join(r.streaming_content) if r.streaming else b""

        self.assertEqual(fetch("bytes=2-4"), (206, b"234"))
        self.assertEqual(fetch("bytes=-3"), (206, b"789"))
        self.assertEqual(fetch("bytes=50-60"), (416, b""))
        self.assertEqual(fetch("nonsense"), (416, b""))
