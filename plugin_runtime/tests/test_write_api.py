"""PluginContext write API, plugin_data, state, http (docs/plugin-architecture.md §3, §4)."""
from unittest import mock

from django.test import TestCase

from geocaches.models import CorrectedCoordinates, Geocache, Note, Tag, Waypoint
from plugin_runtime.context import PluginAPIError, PluginCancelled, PluginContext
from plugin_runtime.models import PluginState
from plugin_runtime.registry import PluginEntry

from .helpers import make_cache


def _ctx(name="p1", task_info=None):
    entry = PluginEntry(
        fn=lambda p, c: None, shape="tool", name=name, display=name, description="", params=[],
        async_run=False, api_version=1, cache_types=None, module="m", origin="user",
    )
    return PluginContext(entry, task_info=task_info)


class WriteApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.a = make_cache("GCW1", "Alpha")
        cls.b = make_cache("OCW2", "Beta")

    def test_update_cache_only_user_fields(self):
        ctx = _ctx()
        ctx.update_cache("GCW1", user_flag=True, color="red", user_sort=3)
        self.a.refresh_from_db()
        self.assertEqual((self.a.user_flag, self.a.color, self.a.user_sort), (True, "red", 3))
        with self.assertRaises(PluginAPIError):
            ctx.update_cache("GCW1", name="hacked")
        with self.assertRaises(PluginAPIError):
            ctx.update_cache("GCNOPE", user_flag=True)

    def test_bulk_update(self):
        n = _ctx().caches(filter={"codes": ["GCW1", "OCW2"]}).update(user_flag=True)
        self.assertEqual(n, 2)
        self.assertEqual(Geocache.objects.filter(user_flag=True).count(), 2)

    def test_corrected_coords(self):
        ctx = _ctx()
        self.assertTrue(ctx.set_corrected_coords("GCW1", 48.1, 9.1, note="solved"))
        cc = CorrectedCoordinates.objects.get(geocache=self.a)
        self.assertEqual((cc.latitude, cc.note), (48.1, "solved"))
        self.assertTrue(ctx.clear_corrected_coords("GCW1"))
        self.assertFalse(CorrectedCoordinates.objects.filter(geocache=self.a).exists())

    def test_waypoint_tag_note(self):
        ctx = _ctx()
        ctx.add_waypoint("GCW1", lat=48.01, lon=9.01, name="P", wp_type="Parking")
        wp = Waypoint.objects.get(geocache=self.a)
        self.assertEqual((wp.waypoint_type, wp.is_user_created), ("Parking", True))
        with self.assertRaises(PluginAPIError):
            ctx.add_waypoint("GCW1", lat=1, lon=1, name="x", wp_type="Bogus")

        self.assertEqual(ctx.add_tag(["GCW1", "OCW2"], "todo"), 2)
        self.assertEqual(Tag.objects.get(name="todo").geocaches.count(), 2)
        self.assertEqual(ctx.remove_tag("OCW2", "todo"), 1)
        self.assertEqual(ctx.remove_tag("OCW2", "no-such-tag"), 0)

        ctx.add_note("OCW2", "hello", format="md")
        self.assertEqual(Note.objects.get(geocache=self.b).body, "hello")

    def test_import_cache(self):
        ctx = _ctx()
        r = ctx.import_cache("gcnew1", name="New one", latitude=48.5, longitude=9.5,
                             cache_type="Traditional", difficulty=2.0, tags=["imported"])
        self.assertEqual((r["code"], r["created"]), ("GCNEW1", True))
        g = Geocache.objects.get(gc_code="GCNEW1")
        self.assertEqual((g.name, g.difficulty), ("New one", 2.0))
        self.assertEqual(list(g.tags.values_list("name", flat=True)), ["imported"])
        r = ctx.import_cache("OC9999", name="OC one", latitude=1, longitude=2)
        self.assertTrue(Geocache.objects.filter(oc_code="OC9999").exists())
        with self.assertRaises(PluginAPIError):
            ctx.import_cache("GCX", name="x", latitude=1, longitude=1, long_descriptionx="nope")


class PluginDataTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.a = make_cache("GCD1", "Alpha")
        make_cache("GCD2", "Beta")

    def test_scoped_read_write(self):
        mine, other = _ctx("mine"), _ctx("other")
        self.assertEqual(mine.plugin_data["GCD1"], {})
        mine.plugin_data["GCD1"] = {"solved": True}
        other.plugin_data.update("GCD1", note="x")
        mine.plugin_data.update("GCD1", n=2)
        self.assertEqual(mine.plugin_data["GCD1"], {"solved": True, "n": 2})
        self.assertEqual(other.plugin_data["GCD1"], {"note": "x"})
        self.a.refresh_from_db()
        self.assertEqual(set(self.a.plugin_data), {"mine", "other"})

        self.assertEqual(mine.plugin_data.codes(), ["GCD1"])
        row = mine.caches(filter={"has_plugin_data": True}).only("code", "plugin_data").first()
        self.assertEqual(row, {"code": "GCD1", "plugin_data": {"solved": True, "n": 2}})
        self.assertEqual(mine.get_cache("GCD2")["plugin_data"], {})

        del mine.plugin_data["GCD1"]
        self.a.refresh_from_db()
        self.assertEqual(self.a.plugin_data, {"other": {"note": "x"}})
        with self.assertRaises(PluginAPIError):
            mine.plugin_data["GCNOPE"]
        self.assertIsNone(mine.plugin_data.get("GCNOPE"))


class StateTests(TestCase):
    def test_scoped_kv(self):
        a, b = _ctx("a"), _ctx("b")
        a.state.set("route", [1, 2])
        b.state.set("route", "other")
        self.assertEqual(a.state.get("route"), [1, 2])
        self.assertEqual(b.state.get("route"), "other")
        self.assertIsNone(a.state.get("missing"))
        self.assertEqual(a.state.keys(), ["route"])
        a.state.delete("route")
        self.assertEqual(a.state.keys(), [])
        with self.assertRaises(PluginAPIError):
            a.state.set("_last_report", 1)
        self.assertEqual(PluginState.objects.count(), 1)


class HttpTests(TestCase):
    def test_throttle_and_cancel(self):
        ctx = _ctx()
        with mock.patch("requests.Session.request") as req, mock.patch("time.monotonic", side_effect=[0, 0, 0.2, 0.2]):
            ctx.http.get("https://example.org/a", throttle=0)
            self.assertEqual(req.call_args.kwargs["timeout"], 30)
            self.assertIn("p1", ctx.http._session.headers["User-Agent"])
        ctx.cancel_event.set()
        with self.assertRaises(PluginCancelled):
            ctx.http.get("https://example.org/b")
        with self.assertRaises(PluginCancelled):
            ctx.check_cancelled()
