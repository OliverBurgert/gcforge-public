"""Starting a preview or sync from the map: say what could not be started."""

import json
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse


class MapFetchTest(TestCase):
    def _post(self, name, data):
        return self.client.post(reverse(f"geocaches:{name}"), json.dumps(data), content_type="application/json")

    def test_unavailable_platform_is_reported(self):
        region = {"type": "rect", "bbox": [48, 9, 49, 10]}
        with patch("geocaches.views.map._make_preview_client", side_effect=RuntimeError("no account")):
            data = self._post("map_preview", {"regions": [region, region], "platforms": ["oc_de"]}).json()
        self.assertEqual(data, {"task_ids": [], "errors": ["oc_de: no account"]})
        with patch("geocaches.views.map._make_client", side_effect=RuntimeError("no account")):
            data = self._post("map_sync", {"platforms": {"oc_de": ["OC1"]}}).json()
        self.assertEqual(data["errors"], ["oc_de: no account"])

    def test_malformed_region_is_refused(self):
        region = {"type": "rect", "bbox": ["x", 9, 49, 10]}
        self.assertEqual(self._post("map_preview", {"regions": [region], "platforms": ["oc_de"]}).status_code, 400)
