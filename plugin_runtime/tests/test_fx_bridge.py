"""@filter plugins as fx conditions (docs/plugin-architecture.md §2a)."""
from django.db.models import Q
from django.test import TestCase

from geocaches.filtering.filter_expr import (
    Group, compile_tree, condition_to_label, plugin_conditions,
)
from geocaches.models import Geocache
from plugin_runtime import filter as plugin_filter
from plugin_runtime import fx_bridge, registry, state

from .helpers import isolated_registry, make_cache


def _codes(tree: dict) -> list[str]:
    qs = Geocache.objects.filter(compile_tree(Group.from_dict(tree)))
    return sorted(qs.values_list("gc_code", flat=True))


def _cond(name, v=None):
    return {"f": f"plugin.{name}", "op": "match", "v": v or {}}


class FxBridgeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        make_cache("GCF1", "One", found=True)
        make_cache("GCF2", "Two")
        make_cache("GCF3", "Three")

    def _register(self):
        calls = []

        @plugin_filter(name="pick", display="Pick", params=[
            {"name": "which", "type": "choice", "choices": ["two", "q", "boom"], "default": "two"},
            {"name": "flag", "type": "bool", "label": "Flag", "default": False},
        ])
        def pick(params, ctx):
            calls.append(params)
            if params["which"] == "q":
                return Q(name="Three")
            if params["which"] == "boom":
                raise RuntimeError("bad plugin")
            return [c["code"] for c in ctx.caches(filter={"name": ["Two"]})]

        fx_bridge.sync()
        return calls

    def test_codes_and_q_results_compose_with_tree_logic(self):
        with isolated_registry():
            self._register()
            self.assertEqual(_codes({"g": "and", "c": [_cond("pick")]}), ["GCF2"])
            self.assertEqual(_codes({"g": "and", "c": [_cond("pick", {"which": "q"})]}), ["GCF3"])
            self.assertEqual(
                _codes({"g": "or", "c": [_cond("pick"), {"f": "found", "op": "is_true", "v": True}]}),
                ["GCF1", "GCF2"],
            )
            self.assertEqual(_codes({"g": "and", "c": [{"g": "not", "c": [_cond("pick")]}]}), ["GCF1", "GCF3"])

    def test_failing_plugin_matches_nothing_and_records_error(self):
        with isolated_registry():
            self._register()
            with self.assertLogs("plugin_runtime.fx_bridge", "ERROR"):
                self.assertEqual(_codes({"g": "and", "c": [_cond("pick", {"which": "boom"})]}), [])
            entry = registry.get("filter", "pick")
            self.assertIn("bad plugin", entry.last_error)
            self.assertIn("error", condition_to_label("plugin.pick", "match", {"which": "boom"}))

    def test_unknown_plugin_condition_matches_nothing(self):
        self.assertEqual(_codes({"g": "and", "c": [_cond("gone")]}), [])
        self.assertIn("unavailable", condition_to_label("plugin.gone", "match", {}))

    def test_disabled_plugin_matches_nothing_and_is_hidden(self):
        with isolated_registry():
            self._register()
            entry = registry.get("filter", "pick")
            self.assertEqual([m["field"] for m in plugin_conditions()], ["plugin.pick"])
            state.set_enabled(entry, False)
            self.assertEqual(_codes({"g": "and", "c": [_cond("pick")]}), [])
            self.assertEqual(plugin_conditions(), [])
            state.set_enabled(entry, True)
            self.assertEqual(_codes({"g": "and", "c": [_cond("pick")]}), ["GCF2"])

    def test_label(self):
        with isolated_registry():
            self._register()
            self.assertEqual(condition_to_label("plugin.pick", "match", {"flag": True}), "Pick (which: two, Flag)")

    def test_memoised_within_a_request_only(self):
        with isolated_registry():
            calls = self._register()
            tree = {"g": "and", "c": [_cond("pick")]}
            _codes(tree)
            _codes(tree)
            self.assertEqual(len(calls), 2)
            fx_bridge.begin_request()
            try:
                _codes(tree)
                _codes(tree)
            finally:
                fx_bridge.end_request()
            self.assertEqual(len(calls), 3)
