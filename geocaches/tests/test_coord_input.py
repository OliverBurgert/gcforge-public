"""Unreadable coordinates in a form must warn and must not destroy stored values."""
from datetime import date

from django.contrib.messages import WARNING, get_messages
from django.test import TestCase
from django.urls import reverse

from geocaches.models import CacheSize, CacheStatus, CacheType, Geocache, Waypoint, WaypointType
from preferences.models import ReferencePoint


def _warnings(response):
    return [m for m in get_messages(response.wsgi_request) if m.level == WARNING]


class WaypointCoordInputTests(TestCase):
    def setUp(self):
        self.cache = Geocache.objects.create(
            gc_code="GC00COORD",
            name="Coord Test",
            cache_type=CacheType.TRADITIONAL,
            size=CacheSize.SMALL,
            status=CacheStatus.ACTIVE,
            latitude=48.0,
            longitude=9.0,
            difficulty=2.0,
            terrain=2.0,
            hidden_date=date(2020, 1, 1),
            owner="testowner",
            primary_source="gc",
        )
        self.add_url = reverse("geocaches:waypoint_add", args=["GC00COORD"])

    def _existing(self):
        wp = Waypoint.objects.create(
            geocache=self.cache,
            waypoint_type=WaypointType.PARKING,
            lookup="PK00COORD",
            name="Parking",
            latitude=48.5,
            longitude=9.5,
        )
        return wp, reverse("geocaches:waypoint_edit", args=["GC00COORD", wp.pk])

    def test_create_accepts_lookalike_symbols(self):
        response = self.client.post(self.add_url, {
            "name": "P", "latitude": "N 52° 18.720′", "longitude": "E 9° 48.962´",
        })
        wp = Waypoint.objects.get(name="P")
        self.assertAlmostEqual(wp.latitude, 52.312, places=5)
        self.assertAlmostEqual(wp.longitude, 9.81603, places=4)
        self.assertEqual(_warnings(response), [])

    def test_create_unreadable_warns_and_saves_without_coords(self):
        response = self.client.post(self.add_url, {"name": "P", "latitude": "N 52 x", "longitude": "E 9 y"})
        wp = Waypoint.objects.get(name="P")
        self.assertIsNone(wp.latitude)
        self.assertEqual(len(_warnings(response)), 1)

    def test_edit_unreadable_warns_and_keeps_coords(self):
        wp, url = self._existing()
        response = self.client.post(url, {"name": "Renamed", "latitude": "N 52 x", "longitude": "E 9 y"})
        wp.refresh_from_db()
        self.assertEqual(wp.name, "Renamed")
        self.assertEqual((wp.latitude, wp.longitude), (48.5, 9.5))
        self.assertEqual(len(_warnings(response)), 1)

    def test_edit_with_only_one_field_warns_and_keeps_coords(self):
        wp, url = self._existing()
        response = self.client.post(url, {"name": "Parking", "latitude": "48.1", "longitude": ""})
        wp.refresh_from_db()
        self.assertEqual((wp.latitude, wp.longitude), (48.5, 9.5))
        self.assertEqual(len(_warnings(response)), 1)

    def test_edit_with_both_fields_empty_clears_coords_silently(self):
        wp, url = self._existing()
        response = self.client.post(url, {"name": "Parking", "latitude": "", "longitude": ""})
        wp.refresh_from_db()
        self.assertIsNone(wp.latitude)
        self.assertEqual(_warnings(response), [])


class LocationCoordInputTests(TestCase):
    def test_add_unreadable_warns_and_creates_nothing(self):
        response = self.client.post(reverse("preferences:add_refpoint"), {
            "rp_name": "Home", "rp_lat": "N 52 x", "rp_lon": "E 9 y",
        })
        self.assertFalse(ReferencePoint.objects.filter(name="Home").exists())
        self.assertEqual(len(_warnings(response)), 1)

    def test_add_accepts_lookalike_symbols(self):
        response = self.client.post(reverse("preferences:add_refpoint"), {
            "rp_name": "Home", "rp_lat": "N 52° 18.720´", "rp_lon": "E 9° 48.962′",
        })
        self.assertAlmostEqual(ReferencePoint.objects.get(name="Home").latitude, 52.312, places=5)
        self.assertEqual(_warnings(response), [])

    def test_edit_unreadable_warns_and_keeps_coords(self):
        rp = ReferencePoint.objects.create(name="Home", latitude=48.5, longitude=9.5)
        response = self.client.post(reverse("preferences:edit_refpoint"), {
            "rp_id": rp.pk, "rp_name": "Home", "rp_lat": "N 52 x", "rp_lon": "E 9 y",
        })
        rp.refresh_from_db()
        self.assertEqual((rp.latitude, rp.longitude), (48.5, 9.5))
        self.assertEqual(len(_warnings(response)), 1)
