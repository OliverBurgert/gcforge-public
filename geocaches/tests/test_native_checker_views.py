"""Tests for the GC-native solution checker views: probing whether a checker
exists, and checking a candidate coordinate against it.
"""
from datetime import date, datetime, timezone
from unittest.mock import patch

from django.contrib.messages.storage.fallback import FallbackStorage
from django.test import RequestFactory, TestCase

from geocaches.models import CacheSize, CacheStatus, CacheType, Geocache, NativeCheckerStatus
from geocaches.sync.gc_access import NativeCheckerRateLimited
from geocaches.views.cache_actions import native_checker_check, native_checker_probe


def _make_cache(gc_code="GC00001", **overrides):
    defaults = dict(
        gc_code=gc_code, name="Test",
        cache_type=CacheType.MYSTERY, size=CacheSize.SMALL,
        status=CacheStatus.ACTIVE, latitude=48.0, longitude=9.0,
        difficulty=2.0, terrain=2.0, hidden_date=date(2020, 1, 1),
        owner="test",
    )
    defaults.update(overrides)
    return Geocache.objects.create(**defaults)


def _post(factory, data):
    req = factory.post("/", data)
    req.session = "session"
    req._messages = FallbackStorage(req)
    return req


def _rate_limited(used=9, total=9):
    return NativeCheckerRateLimited(used, total, datetime(2026, 9, 23, 23, 12, tzinfo=timezone.utc))


class NativeCheckerProbeTest(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.cache = _make_cache()

    def test_non_gc_cache_rejected(self):
        oc_cache = _make_cache(gc_code="", oc_code="OC1234")
        req = _post(self.factory, {})
        resp = native_checker_probe(req, "OC1234")
        self.assertEqual(resp.status_code, 302)
        msgs = list(req._messages)
        self.assertEqual(len(msgs), 1)
        self.assertIn("only available for geocaching.com", str(msgs[0]))

    def test_available_shows_success_message(self):
        req = _post(self.factory, {})
        with patch(
            "geocaches.services.coords.probe_native_checker",
            return_value=NativeCheckerStatus.AVAILABLE,
        ):
            resp = native_checker_probe(req, "GC00001")
        self.assertEqual(resp.status_code, 302)
        msgs = list(req._messages)
        self.assertEqual(len(msgs), 1)
        self.assertIn("has a GC-native solution checker", str(msgs[0]))

    def test_unavailable_shows_info_message(self):
        req = _post(self.factory, {})
        with patch(
            "geocaches.services.coords.probe_native_checker",
            return_value=NativeCheckerStatus.UNAVAILABLE,
        ):
            resp = native_checker_probe(req, "GC00001")
        msgs = list(req._messages)
        self.assertEqual(len(msgs), 1)
        self.assertIn("has no GC-native solution checker", str(msgs[0]))

    def test_rate_limited_shows_burst_status(self):
        req = _post(self.factory, {})
        with patch(
            "geocaches.services.coords.probe_native_checker",
            side_effect=_rate_limited(3, 9),
        ):
            resp = native_checker_probe(req, "GC00001")
        self.assertEqual(resp.status_code, 302)
        msgs = list(req._messages)
        self.assertEqual(len(msgs), 1)
        self.assertIn("3/9", str(msgs[0]))

    def test_generic_error_shows_message(self):
        req = _post(self.factory, {})
        with patch(
            "geocaches.services.coords.probe_native_checker",
            side_effect=RuntimeError("boom"),
        ):
            resp = native_checker_probe(req, "GC00001")
        msgs = list(req._messages)
        self.assertEqual(len(msgs), 1)
        self.assertIn("boom", str(msgs[0]))


class NativeCheckerCheckTest(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.cache = _make_cache()

    def test_unparsable_coords_shows_error(self):
        req = _post(self.factory, {"latitude": "nope", "longitude": "nope"})
        resp = native_checker_check(req, "GC00001")
        self.assertEqual(resp.status_code, 302)
        msgs = list(req._messages)
        self.assertEqual(len(msgs), 1)
        self.assertIn("Could not parse", str(msgs[0]))

    def test_correct_redirects_with_query_params_for_save(self):
        req = _post(self.factory, {"latitude": "48.30315", "longitude": "9.12345"})
        with patch("geocaches.services.coords.check_candidate_coordinates", return_value=True):
            resp = native_checker_check(req, "GC00001")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("checker_correct=1", resp.url)
        self.assertIn("clat=48.30315", resp.url)
        msgs = list(req._messages)
        self.assertIn("Correct!", str(msgs[0]))

    def test_incorrect_redirects_without_query_params(self):
        req = _post(self.factory, {"latitude": "48.30315", "longitude": "9.12345"})
        with patch("geocaches.services.coords.check_candidate_coordinates", return_value=False):
            resp = native_checker_check(req, "GC00001")
        self.assertNotIn("checker_correct", resp.url)
        msgs = list(req._messages)
        self.assertIn("Not correct", str(msgs[0]))

    def test_rate_limited_shows_burst_status(self):
        req = _post(self.factory, {"latitude": "48.30315", "longitude": "9.12345"})
        with patch(
            "geocaches.services.coords.check_candidate_coordinates",
            side_effect=_rate_limited(9, 9),
        ):
            resp = native_checker_check(req, "GC00001")
        msgs = list(req._messages)
        self.assertIn("9/9", str(msgs[0]))
