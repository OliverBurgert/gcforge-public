"""GC log ids: gc_ref conversion, id-based dedup, and the numeric-id migration."""

import importlib
from datetime import date

from django.apps import apps
from django.test import TestCase

from geocaches.gc_ref import canonical_gc_log_id, id_to_ref, ref_to_id
from geocaches.models import CacheSize, CacheStatus, CacheType, Geocache, Log, LogType
from geocaches.sync.log_fetch import _dedup_gc_logs, _save_logs


class RefConversionTest(TestCase):
    def test_known_log_ids_round_trip(self):
        for numeric, ref in [(823851374, "GLXRG59P"), (833928163, "GLY4DD1D"), (793473147, "GLWPKE7X")]:
            self.assertEqual(id_to_ref(numeric), ref)
            self.assertEqual(ref_to_id(ref), numeric)

    def test_small_ids_are_hex(self):
        self.assertEqual(id_to_ref(0x1A2B, "GC"), "GC1A2B")
        self.assertEqual(ref_to_id("GC1A2B"), 0x1A2B)

    def test_canonical_converts_gl_only(self):
        self.assertEqual(canonical_gc_log_id("GLXRG59P"), "823851374")
        self.assertEqual(canonical_gc_log_id("823851374"), "823851374")
        self.assertEqual(canonical_gc_log_id(""), "")

    def test_malformed_ref_is_left_alone(self):
        self.assertEqual(canonical_gc_log_id("GLIOU!"), "GLIOU!")


def _cache():
    return Geocache.objects.create(
        gc_code="GC1TEST", name="T", cache_type=CacheType.TRADITIONAL, size=CacheSize.SMALL,
        status=CacheStatus.ACTIVE, latitude=48.5, longitude=9.1,
    )


def _api_log(source_id, log_type=LogType.FOUND, text="x", day="2026-09-30", user="me"):
    return {
        "log_type": log_type, "logged_date": day, "user_name": user,
        "user_id": "1", "text": text, "source_id": source_id, "source": "gc",
    }


class DedupGcLogsTest(TestCase):
    def setUp(self):
        self.cache = _cache()

    def _existing(self):
        return set(self.cache.logs.filter(source="gc").values_list("source_id", flat=True))

    def test_api_ref_matches_stored_numeric_id_even_when_type_and_date_changed(self):
        Log.objects.create(
            geocache=self.cache, source="gc", source_id="823851374", user_name="me",
            log_type=LogType.DNF, logged_date=date(2026, 9, 1), text="old",
        )
        new = _dedup_gc_logs(
            self.cache,
            [_api_log("GLXRG59P", LogType.FOUND, text="new", day="2026-09-30")],
            self._existing(),
        )
        self.assertEqual(new, [])
        row = Log.objects.get(geocache=self.cache)
        self.assertEqual((row.log_type, row.text, row.source_id), (LogType.FOUND, "new", "823851374"))

    def test_new_log_is_stored_under_numeric_id_and_not_added_twice(self):
        existing = self._existing()
        batch = [_api_log("GLXRG59P")]
        first = _dedup_gc_logs(self.cache, batch, existing)
        second = _dedup_gc_logs(self.cache, batch, existing)
        self.assertEqual([log["source_id"] for log in first], ["823851374"])
        self.assertEqual(second, [])

    def test_two_logs_same_user_and_day_stay_separate(self):
        Log.objects.create(
            geocache=self.cache, source="gc", source_id="629550817", user_name="w",
            log_type=LogType.NOTE, logged_date=date(2016, 8, 18),
        )
        Log.objects.create(
            geocache=self.cache, source="gc", source_id="629540171", user_name="w",
            log_type=LogType.WEBCAM_PHOTO, logged_date=date(2016, 8, 18),
        )
        batch = [
            _api_log(id_to_ref(629550817), LogType.NOTE, day="2016-08-18", user="w"),
            _api_log(id_to_ref(629540171), LogType.WEBCAM_PHOTO, day="2016-08-18", user="w"),
        ]
        self.assertEqual(_dedup_gc_logs(self.cache, batch, self._existing()), [])
        self.assertEqual(Log.objects.filter(geocache=self.cache).count(), 2)

    def test_saved_batch_does_not_violate_unique_constraint(self):
        new = _dedup_gc_logs(self.cache, [_api_log("GLXRG59P")], self._existing())
        self.assertEqual(_save_logs(self.cache, new), 1)


class NumericIdMigrationTest(TestCase):
    def test_gl_rows_are_converted_and_twins_merged(self):
        cache = _cache()
        # GL row with a numeric twin (true duplicate)
        Log.objects.create(
            geocache=cache, source="gc", source_id="GLXRG59P", user_name="a",
            log_type=LogType.FOUND, logged_date=date(2026, 1, 2), text="api",
        )
        Log.objects.create(
            geocache=cache, source="gc", source_id="823851374", user_name="a",
            log_type=LogType.DNF, logged_date=date(2026, 1, 1), text="gpx",
        )
        # GL row without a twin, local
        Log.objects.create(
            geocache=cache, source="gc", source_id="GLY4DD1D", user_name="b",
            log_type=LogType.NOTE, logged_date=date(2026, 1, 3), is_local=True,
        )
        # already numeric, untouched
        Log.objects.create(
            geocache=cache, source="gc", source_id="42", user_name="c",
            log_type=LogType.NOTE, logged_date=date(2026, 1, 4),
        )

        mig = importlib.import_module("geocaches.migrations.0050_gc_log_ids_numeric")
        mig.gc_log_ids_to_numeric(apps, None)

        rows = {r.source_id: r for r in Log.objects.filter(geocache=cache)}
        self.assertEqual(set(rows), {"823851374", "833928163", "42"})
        self.assertEqual(rows["823851374"].text, "api")
        self.assertEqual(rows["823851374"].log_type, LogType.FOUND)
        self.assertTrue(rows["833928163"].is_local)

        mig.gc_log_ids_to_numeric(apps, None)  # idempotent
        self.assertEqual(Log.objects.filter(geocache=cache).count(), 3)
