from django.db.models import Q
from django.test import TestCase

from geocaches.models import Geocache, Log, Waypoint


class LargeInListTest(TestCase):
    """More ids than SQLite takes variables (32766)."""

    def setUp(self):
        self.cache = Geocache.objects.create(
            gc_code="GC1", name="n", cache_type="Traditional", latitude=48, longitude=9,
        )
        Geocache.objects.create(gc_code="GC2", name="n", cache_type="Traditional", latitude=48, longitude=9)
        Waypoint.objects.create(geocache=self.cache)
        self.ids = [self.cache.pk, *range(10_000, 50_000)]

    def test_filter_exclude_and_update(self):
        self.assertEqual(Geocache.objects.filter(pk__in=self.ids).get(), self.cache)
        self.assertEqual(Geocache.objects.exclude(pk__in=self.ids).get().gc_code, "GC2")
        self.assertEqual(Geocache.objects.filter(~Q(pk__in=self.ids)).update(found=True), 1)

    def test_text_and_foreign_key_columns(self):
        codes = ["GC1", *(f"X{n}" for n in range(40_000))]
        self.assertEqual(Geocache.objects.filter(gc_code__in=codes).count(), 1)
        self.assertEqual(Waypoint.objects.filter(geocache_id__in=self.ids).count(), 1)
        self.assertEqual(Waypoint.objects.filter(geocache__in=self.ids).count(), 1)

    def test_deleting_and_prefetching_many_rows(self):
        Geocache.objects.bulk_create([
            Geocache(gc_code=f"GCX{n}", name="n", cache_type="Traditional", latitude=48, longitude=9)
            for n in range(33_000)
        ])
        self.assertEqual(len(Geocache.objects.prefetch_related("waypoints")), 33_002)
        self.assertFalse(Log.objects.filter(geocache__in=list(Geocache.objects.all())).exists())
