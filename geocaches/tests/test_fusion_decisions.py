"""A GC/OC pair the user keeps apart must stay apart, whatever the listings say."""

from unittest.mock import MagicMock, patch

from django.test import TestCase

from geocaches.models import CacheFusionRecord, Geocache, Log, OCExtension
from geocaches.services import save_geocache, set_fusion_decision
from geocaches.services.defuse import defuse_cache

FIELDS = {"name": "n", "cache_type": "Traditional Cache", "latitude": 48.0, "longitude": 9.0}


def _save_oc(oc_code="OC1", gc_code="GC1", **kw):
    return save_geocache(
        oc_code=oc_code, gc_code=gc_code, fields={**FIELDS, "gc_code": gc_code, "oc_code": oc_code},
        update_source="oc", **kw,
    ).geocache


class KeepSeparateTest(TestCase):
    def setUp(self):
        self.gc = Geocache.objects.create(gc_code="GC1", **FIELDS)

    def test_cross_reference_fuses_by_default(self):
        self.assertEqual(_save_oc().pk, self.gc.pk)

    def test_dont_fuse_wins_over_the_cross_reference(self):
        set_fusion_decision("GC1", "OC1", "dont_fuse")
        oc = _save_oc()
        self.assertNotEqual(oc.pk, self.gc.pk)
        self.assertEqual((oc.gc_code, oc.oc_code), ("", "OC1"))
        self.gc.refresh_from_db()
        self.assertEqual(self.gc.oc_code, "")

    def test_gc_side_import_does_not_absorb_the_oc_record_either(self):
        set_fusion_decision("GC1", "OC1", "dont_fuse")
        oc = _save_oc()
        save_geocache(gc_code="GC1", oc_code="OC1", fields={**FIELDS, "oc_code": "OC1"})
        self.assertTrue(Geocache.objects.filter(pk=oc.pk).exists())
        self.gc.refresh_from_db()
        self.assertEqual(self.gc.oc_code, "")

    def test_second_oc_listing_becomes_its_own_record(self):
        _save_oc()
        polish = _save_oc("OP1")
        self.assertNotEqual(polish.pk, self.gc.pk)
        self.gc.refresh_from_db()
        self.assertEqual(self.gc.oc_code, "OC1")


class DefuseTest(TestCase):
    def setUp(self):
        self.cache = Geocache.objects.create(gc_code="GC1", oc_code="OC1", **FIELDS)
        OCExtension.objects.create(geocache=self.cache, passphrase="sesame")
        Log.objects.create(geocache=self.cache, source="oc_de", source_id="old", log_type="Found it",
                           logged_date="2020-01-01")
        Log.objects.create(geocache=self.cache, source="gc", source_id="1", log_type="Found it",
                           logged_date="2020-01-01")
        self.oc_client = MagicMock()
        self.oc_client.get_cache.return_value = {
            "oc_code": "OC1", "gc_code": "GC1", "update_source": "oc",
            "fields": dict(FIELDS), "oc_ext": {"related_gc_code": "GC1"},
        }
        self.gc_client = MagicMock()
        self.gc_client.get_cache.return_value = {"gc_code": "GC1", "fields": dict(FIELDS), "update_source": "gc"}

    def test_records_are_separated_and_oc_data_moves(self):
        with patch("geocaches.sync.gc_access.ensure_my_gc_logs"):
            result = defuse_cache(self.cache, self.gc_client, self.oc_client)
        self.assertFalse(result.has_errors)
        oc = Geocache.objects.get(oc_code="OC1")
        self.assertEqual(oc.gc_code, "")
        self.assertEqual(oc.logs.get().source_id, "old")
        self.assertEqual(oc.oc_extension.passphrase, "sesame")
        self.assertEqual(Geocache.objects.get(gc_code="GC1").logs.get().source_id, "1")
        self.assertEqual(CacheFusionRecord.objects.get().user_decision, "dont_fuse")

    def test_nothing_changes_when_the_oc_listing_cannot_be_fetched(self):
        self.oc_client.get_cache.side_effect = RuntimeError("offline")
        with self.assertRaises(RuntimeError):
            defuse_cache(self.cache, self.gc_client, self.oc_client)
        self.cache.refresh_from_db()
        self.assertEqual(self.cache.oc_code, "OC1")
        self.assertEqual(self.cache.logs.count(), 2)
