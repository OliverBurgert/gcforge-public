"""Malformed form values, unanswered lookups and edited accounts."""

import json
from unittest.mock import MagicMock, patch

from django.test import TestCase
from django.urls import reverse

from accounts import keyring_util
from accounts.models import UserAccount
from geocaches.importers.fieldnote import _get_or_create_placeholder
from geocaches.models import CacheType, Geocache, IgnoreListEntry, OCExtension, SavedRoute
from geocaches.models.ignore_list import IgnoreSource
from geocaches.services import ignore_list
from geocaches.services.image_cache import category_for_cache_image


class FormValueTest(TestCase):
    def test_invalid_numbers_do_not_crash(self):
        cache = Geocache.objects.create(gc_code="GC1", cache_type=CacheType.TRADITIONAL, latitude=48, longitude=9)
        r = self.client.post(reverse("geocaches:saved_route_save"), json.dumps(
            {"name": "r", "waypoints": [[1, 2]], "width_m": "wide"}), content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(SavedRoute.objects.get().width_m, 1000)
        UserAccount.objects.create(platform="gc", user_id="1", username="me")
        r = self.client.post(reverse("geocaches:tools_ftf_markers"), {"action": "apply_all", "set_pks": f"x,{cache.pk}"})
        self.assertEqual(r.status_code, 302)
        cache.refresh_from_db()
        self.assertTrue(cache.ftf)


class IgnoreListTest(TestCase):
    def test_code_without_an_answer_keeps_its_name(self):
        for code in ("GC1", "OC1"):
            IgnoreListEntry.objects.create(code=code, name="Known", status="Active")
        client = MagicMock()
        client.get_caches.return_value = []
        client._get.return_value = {"OC1": None}
        with patch("geocaches.sync.gc_access.get_gc_client", return_value=client), \
                patch("geocaches.sync.oc_client.OCClient", return_value=client):
            ignore_list.refresh_statuses(IgnoreListEntry.objects.all())
        for entry in IgnoreListEntry.objects.all():
            self.assertEqual((entry.name, entry.status), ("Known", "Active"))
            self.assertIsNotNone(entry.last_status_refresh)


class ImportTest(TestCase):
    def test_placeholder_has_a_valid_type(self):
        self.assertIn(_get_or_create_placeholder("GC9ZZZ").cache_type, CacheType.values)

    def test_ignored_oc_cache_is_skipped(self):
        from django.utils import timezone

        from geocaches.importers.gpx_oc import _save_oc_geocache

        IgnoreListEntry.objects.create(code="OC1", source=IgnoreSource.INTERNAL)
        cache, _, _ = _save_oc_geocache(
            {"oc_code": "OC1", "name": "x", "cache_type": CacheType.TRADITIONAL, "latitude": 48.0, "longitude": 9.0},
            [], [], [], {"trip_time": 1.0}, [], timezone.now(),
        )
        self.assertIsNone(cache)
        self.assertFalse(OCExtension.objects.exists())


class ImageHostTest(TestCase):
    def test_only_real_subdomains_count_as_geocaching_com(self):
        self.assertEqual(category_for_cache_image("https://img.geocaching.com/a.jpg"), "cache_listing_gc")
        self.assertEqual(category_for_cache_image("https://notgeocaching.com/a.jpg"), "cache_listing_other")


class MoveSecretsTest(TestCase):
    def setUp(self):
        store = self.store = {}
        fake = MagicMock()
        fake.set_password = lambda s, k, v: store.__setitem__(k, v)
        fake.get_password = lambda s, k: store.get(k)
        fake.delete_password = lambda s, k: store.pop(k)
        p = patch.dict("sys.modules", {"keyring": fake})
        p.start()
        self.addCleanup(p.stop)
        keyring_util.store_password("oc_de", "old", "pw")
        keyring_util.store_oauth_token("oc_de", "1", "t", "s")

    def test_renamed_account_keeps_its_secrets(self):
        keyring_util.move_secrets(("oc_de", "old", "1"), ("oc_de", "new", "1"))
        self.assertEqual(sorted(self.store), ["oauth:oc_de:1", "oc_de:new"])

    def test_secrets_are_not_carried_to_another_platform(self):
        keyring_util.move_secrets(("oc_de", "old", "1"), ("oc_pl", "old", "1"))
        self.assertEqual(self.store, {})
