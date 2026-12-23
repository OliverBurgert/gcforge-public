"""Bundled name-twin plugin and the GC4EH58 user plugin (docs/plugin-architecture.md §17)."""
from datetime import date

from django.test import TestCase

from bundled_plugins.name_twins import (
    MODE_COMPLETES, MODE_UNFOUND_PAIR, _unfound_pair_gain, find_twin_clusters, planner_codes, planner_hits,
)
from geocaches.filtering.filter_expr import Group, compile_tree
from geocaches.models import Geocache
from plugin_runtime import registry
from plugin_runtime.runner import run_tool

from .helpers import FIXTURES, isolated_registry, make_cache

FAR = 0.1      # ~11 km in latitude
NEAR = 0.003   # ~330 m
SAME = 0.0001  # ~11 m — an unfused duplicate


def c(code, name="Twin", lat=48.0, owner="o", owner_gc_id=None, found=True, found_date=None, oc_code=""):
    gc = code if code.startswith("GC") else ""
    oc = code if code.startswith("OC") else oc_code
    return {
        "code": code, "gc_code": gc, "oc_code": oc, "name": name, "owner": owner,
        "owner_gc_id": owner_gc_id, "cache_type": "Traditional", "latitude": lat, "longitude": 9.0,
        "found": found, "found_date": found_date,
    }


class TwinLogicTests(TestCase):
    def test_pair_rules(self):
        r = find_twin_clusters([c("GC1", owner="a"), c("GC2", lat=48 + FAR, owner="b")])
        self.assertEqual(r.pair_count, 1)
        # too close
        r = find_twin_clusters([c("GC1", owner="a"), c("GC2", lat=48 + NEAR, owner="b")])
        self.assertEqual((r.pair_count, r.excluded[0].reasons), (0, ["distance"]))
        # same owner by id, despite different names
        r = find_twin_clusters([c("GC1", owner="a", owner_gc_id=7), c("GC2", lat=48 + FAR, owner="b", owner_gc_id=7)])
        self.assertEqual(r.pair_count, 0)
        # name fallback is flagged
        r = find_twin_clusters([c("GC1", owner="a", owner_gc_id=7), c("GC2", lat=48 + FAR, owner="b")])
        self.assertTrue(r.clusters[0].owner_by_name)
        # names must match exactly
        r = find_twin_clusters([c("GC1", owner="a"), c("GC2", name="twin", lat=48 + FAR, owner="b")])
        self.assertEqual(r.pair_count, 0)

    def test_cluster_counts_n_minus_one(self):
        triplet = [c("GC1", owner="a"), c("GC2", lat=48 + FAR, owner="b"), c("GC3", lat=48 + 2 * FAR, owner="c")]
        self.assertEqual(find_twin_clusters(triplet).pair_count, 2)
        # A and B share an owner but both pair with C: still one cluster of 3
        linked = [c("GC1", owner="x"), c("GC2", lat=48 + FAR, owner="x"), c("GC3", lat=48 + 2 * FAR, owner="y")]
        r = find_twin_clusters(linked)
        self.assertEqual((r.pair_count, len(r.clusters), len(r.excluded)), (2, 1, 1))

    def test_unfused_duplicate_does_not_pair_twice(self):
        caches = [
            c("GC1", owner="a"), c("OC1", lat=48 + SAME, owner="a-oc"),
            c("GC2", lat=48 + FAR, owner="b"),
        ]
        r = find_twin_clusters(caches)
        self.assertEqual(r.pair_count, 1)
        node = r.clusters[0].nodes[0] if r.clusters[0].nodes[0].code == "GC1" else r.clusters[0].nodes[1]
        self.assertEqual(node.merged_codes, ["OC1"])

    def test_anchor_is_earliest_find(self):
        r = find_twin_clusters([
            c("GC1", owner="a", found_date=date(2022, 1, 1)),
            c("GC2", lat=48 + FAR, owner="b", found_date=date(2020, 1, 1)),
        ])
        self.assertEqual([n.code for n in r.clusters[0].nodes], ["GC2", "GC1"])

    def test_planner_modes(self):
        found = [c("GC1", owner="a")]
        unfound = [
            c("GC2", lat=48 + FAR, owner="b", found=False),          # completes GC1
            c("GC3", lat=48 + NEAR, owner="c", found=False),         # too close to GC1 …
            c("GC4", lat=48 + 3 * FAR, owner="a", found=False),      # same owner as GC1 …
            c("OC9", lat=48 + SAME, owner="z", found=False),         # unfused copy of GC1 — never suggested
            c("GC5", name="Pair", owner="p", found=False),
            c("GC6", name="Pair", lat=48 + FAR, owner="q", found=False),
        ]
        self.assertEqual(planner_codes(found, unfound, mode=MODE_COMPLETES), {"GC2"})
        # GC3 and GC4 have no partner among finds but pair with each other (≥1 km, different owner)
        self.assertEqual(planner_codes(found, unfound, mode=MODE_UNFOUND_PAIR), {"GC3", "GC4", "GC5", "GC6"})
        hit = planner_hits(found, unfound, mode=MODE_COMPLETES)[0]
        self.assertEqual((hit.node.code, [p.b.code for p in hit.partners]), ("GC2", ["GC1"]))
        self.assertEqual(_unfound_pair_gain(planner_hits(found, unfound, mode=MODE_UNFOUND_PAIR), 1.0), 2)


class TwinPluginTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        make_cache("GCT1", "Twin", owner="a", owner_gc_id=1, found=True, found_date=date(2020, 1, 1))
        make_cache("GCT2", "Twin", lat=48 + FAR, owner="b", owner_gc_id=2, found=True, found_date=date(2021, 1, 1))
        make_cache("GCT3", "Twin", lat=48 + 2 * FAR, owner="c", owner_gc_id=3)
        make_cache("GCU1", "Solo", owner="a", owner_gc_id=1, found=True)
        make_cache("GCU2", "Solo", lat=48 + FAR, owner="d", owner_gc_id=4)
        make_cache("", "Twin", lat=48 + 3 * FAR, al_code="LCT9")
        make_cache("OCT8", "Twin", lat=48 + 4 * FAR, owner="e", found=True)

    def test_filter_condition(self):
        with isolated_registry(bundled=True):
            def codes(v):
                tree = Group.from_dict({"g": "and", "c": [{"f": "plugin.name-twin", "op": "match", "v": v}]})
                return sorted(Geocache.objects.filter(compile_tree(tree)).values_list("gc_code", "al_code"))

            self.assertEqual(codes({"mode": "completes"}), [("GCT3", ""), ("GCU2", "")])
            self.assertEqual(codes({"mode": "unfound_pair"}), [])

    def test_report_tool(self):
        with isolated_registry(bundled=True):
            result = run_tool(registry.get("tool", "name-twins-report"), {"min_km": 1.0, "include_oc": False})
            self.assertEqual(result.error, "")
            summary, table, flt = result.reports
            self.assertIn("**1** twin pairs", summary.source)
            self.assertEqual([r[1] for r in table.rows], ["GCT1", "GCT2"])
            self.assertEqual(flt.count, 2)

            with_oc = run_tool(registry.get("tool", "name-twins-report"), {"min_km": 1.0, "include_oc": True})
            self.assertIn("**2** twin pairs", with_oc.reports[0].source)

    def test_planner_tool(self):
        with isolated_registry(bundled=True):
            entry = registry.get("tool", "name-twin-planner")
            result = run_tool(entry, {"mode": "completes", "min_km": 1.0, "include_oc": False})
            self.assertEqual(result.error, "")
            summary, table, flt = result.reports
            self.assertIn("**2**", summary.source)
            self.assertEqual([(r[0], r[4]) for r in table.rows], [("GCU2", "GCU1"), ("GCT3", "GCT2, GCT1")])
            self.assertEqual(flt.count, 2)

    def test_gc4eh58_user_plugin(self):
        with isolated_registry(bundled=True, user_dir=FIXTURES / "user_plugins"):
            result = run_tool(registry.get("tool", "gc4eh58"), {"include_oc": False})
            self.assertEqual(result.error, "")
            progress, log_md, table, flt = result.reports
            self.assertIn("1 / 50", progress.source)
            self.assertIn("| Nummer | Code | Name |", log_md.source)
            self.assertIn("| 1 | GCT2 | Twin |", log_md.source)
            self.assertEqual(table.rows[0][:2], ["", "GCT1"])
