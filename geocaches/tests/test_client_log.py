"""Client error reports (views/client_log.py) and the slow-markers warning (views/map.py)."""
import json
from unittest import mock

from django.test import TestCase
from django.urls import reverse


class ClientLogTests(TestCase):
    def test_logs_warning(self):
        with self.assertLogs("geocaches.client", "WARNING") as cm:
            r = self.client.post(
                reverse("geocaches:client_log"),
                data=json.dumps({"source": "map", "message": "Marker request timed out", "detail": "query: fx=1"}),
                content_type="application/json",
            )
        self.assertEqual(r.status_code, 204)
        self.assertIn("Browser [map]: Marker request timed out — query: fx=1", cm.output[0])

    def test_rejects_bad_input(self):
        url = reverse("geocaches:client_log")
        self.assertEqual(self.client.post(url, data="nope", content_type="application/json").status_code, 400)
        self.assertEqual(self.client.post(url, data="[]", content_type="application/json").status_code, 400)
        self.assertEqual(self.client.post(url, data="{}", content_type="application/json").status_code, 400)
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_truncates_long_fields(self):
        with self.assertLogs("geocaches.client", "WARNING") as cm:
            self.client.post(reverse("geocaches:client_log"), data=json.dumps({"message": "x" * 5000}),
                             content_type="application/json")
        self.assertLess(len(cm.output[0]), 1200)


class SlowMarkersTests(TestCase):
    def test_slow_request_is_logged(self):
        with mock.patch("geocaches.views.map.SLOW_MARKERS_S", -1), \
                self.assertLogs("geocaches.map", "WARNING") as cm:
            self.client.get(reverse("geocaches:map_markers"))
        self.assertIn("Map markers took", cm.output[0])
