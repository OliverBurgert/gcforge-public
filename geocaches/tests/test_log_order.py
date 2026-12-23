"""Logs written in GCForge have a time, imported ones only a day."""

from datetime import date, datetime, timezone

from django.test import TestCase

from geocaches.filtering.filter_expr import _logs_last_log_type_in, _logs_last_n_are_dnf
from geocaches.models import Geocache, Log


class NewestLogTest(TestCase):
    def setUp(self):
        self.cache = Geocache.objects.create(
            gc_code="GC1", name="n", cache_type="Traditional", latitude=48, longitude=9,
        )
        Log.objects.create(geocache=self.cache, log_type="Found it", logged_date=date(2020, 1, 1),
                           logged_at=datetime(2020, 1, 1, 12, tzinfo=timezone.utc), is_local=True)
        Log.objects.create(geocache=self.cache, log_type="Didn't find it", logged_date=date(2026, 1, 1))

    def test_newest_day_comes_first(self):
        self.assertEqual(self.cache.logs.first().logged_date, date(2026, 1, 1))

    def test_filters_agree(self):
        for q in (_logs_last_log_type_in(["Didn't find it"]), _logs_last_n_are_dnf(1)):
            self.assertEqual(Geocache.objects.filter(q).count(), 1)
            self.assertEqual(Geocache.objects.exclude(q).count(), 0)
