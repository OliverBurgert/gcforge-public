"""PluginContext read API (docs/plugin-architecture.md §3)."""
from datetime import date

from django.test import TestCase

from geocaches.models import Tag
from plugin_runtime.context import GeoHelpers, PluginAPIError, PluginContext
from plugin_runtime.registry import PluginEntry

from .helpers import make_cache


def _ctx():
    entry = PluginEntry(
        fn=lambda p, c: None, shape="tool", name="t", display="t", description="", params=[],
        async_run=False, api_version=1, cache_types=None, module="m", origin="user",
    )
    return PluginContext(entry)


class CacheIterableTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.a = make_cache("GCAAA1", "Alpha", found=True, found_date=date(2020, 1, 2), owner="x")
        cls.b = make_cache("GCAAA2", "Beta", found=False, owner="y")
        cls.c = make_cache("OCAAA3", "Gamma", found=True, found_date=date(2021, 5, 6))
        cls.lab = make_cache("", "Lab stage", al_code="LCAAA4", found=True)
        tag = Tag.objects.create(name="t1")
        cls.a.tags.add(tag)

    def test_dict_shape(self):
        row = _ctx().caches(filter={"codes": ["GCAAA1"]}).first()
        self.assertEqual(row["code"], "GCAAA1")
        self.assertEqual(row["name"], "Alpha")
        self.assertEqual(row["found_date"], date(2020, 1, 2))
        self.assertIn("owner_gc_id", row)
        self.assertNotIn("tags", row)

    def test_filters(self):
        ctx = _ctx()
        codes = lambda it: sorted(r["code"] for r in it)
        self.assertEqual(codes(ctx.caches(filter={"found": True})), ["GCAAA1", "LCAAA4", "OCAAA3"])
        self.assertEqual(codes(ctx.caches(filter={"found": True, "is_alc": False})), ["GCAAA1", "OCAAA3"])
        self.assertEqual(codes(ctx.caches(filter={"has_gc_code": True})), ["GCAAA1", "GCAAA2"])
        self.assertEqual(codes(ctx.caches(filter={"name": ["Beta", "Gamma"]})), ["GCAAA2", "OCAAA3"])
        self.assertEqual(codes(ctx.caches().filter(owner="x")), ["GCAAA1"])
        fx = {"g": "and", "c": [{"f": "found", "op": "is_false", "v": True}]}
        self.assertEqual(codes(ctx.caches(filter={"fx": fx})), ["GCAAA2"])
        with self.assertRaises(PluginAPIError):
            ctx.caches(filter={"nope": 1})

    def test_order_only_count_group(self):
        ctx = _ctx()
        found = ctx.caches(filter={"found": True, "is_alc": False})
        self.assertEqual([r["code"] for r in found.order_by("-found_date")], ["OCAAA3", "GCAAA1"])
        self.assertEqual(list(found.order_by("found_date").only("name")), [{"name": "Alpha"}, {"name": "Gamma"}])
        self.assertEqual(found.count(), 2)
        self.assertEqual(ctx.caches().group_by("found"), {True: 3, False: 1})
        with self.assertRaises(PluginAPIError):
            found.order_by("long_description")
        with self.assertRaises(PluginAPIError):
            found.only("long_description")

    def test_get_cache_includes_related(self):
        row = _ctx().get_cache("GCAAA1")
        self.assertEqual(row["tags"], ["t1"])
        self.assertEqual(row["waypoints"], [])
        self.assertIsNone(_ctx().get_cache("GCNOPE"))


class GeoTests(TestCase):
    def test_project_round_trip(self):
        geo = GeoHelpers()
        lat, lon = geo.project(48.0, 9.0, 90, 1000)
        self.assertAlmostEqual(geo.distance_km(48.0, 9.0, lat, lon), 1.0, places=3)
        self.assertAlmostEqual(geo.bearing_deg(48.0, 9.0, lat, lon), 90, delta=0.1)


class ReportTests(TestCase):
    def test_reports_stack(self):
        ctx = _ctx()
        ctx.report_markdown("**hi**", title="M")
        ctx.report_table([{"Code": "GC1", "n": 1}, {"Code": "GC2", "extra": "x"}])
        ctx.report_filter(codes=["GC2", "GC1", "GC1"], label="Pick")
        md, table, flt = ctx.reports
        self.assertIn("<strong>hi</strong>", md.html)
        self.assertEqual(table.columns, ["Code", "n", "extra"])
        self.assertEqual(table.code_column, 0)
        self.assertEqual(flt.count, 2)
        self.assertEqual(flt.tree["c"][0], {"f": "code", "op": "in_list", "v": ["GC1", "GC2"]})
        self.assertIn("f=Plugin", flt.list_url)

    def test_markdown_escapes_html(self):
        ctx = _ctx()
        ctx.report_markdown("<script>alert(1)</script>")
        self.assertNotIn("<script>", ctx.reports[0].html)
