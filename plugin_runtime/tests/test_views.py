"""Admin page, tool runs and the filter-dialog Plugins tab."""
from urllib.parse import parse_qs, urlparse

from django.test import TestCase
from django.urls import reverse

from geocaches.models import SavedFilter
from plugin_runtime import registry, tool

from .helpers import isolated_registry, make_cache


class PluginViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        make_cache("GCV1", "Twin", owner="a", owner_gc_id=1, found=True)
        make_cache("GCV2", "Twin", lat=48.1, owner="b", owner_gc_id=2, found=True)

    def test_admin_page_lists_plugins(self):
        with isolated_registry(bundled=True):
            r = self.client.get(reverse("plugins:admin"))
            self.assertContains(r, "Name twins report")
            self.assertContains(r, "bundled_plugins.name_twins")

    def test_tool_form_and_run(self):
        with isolated_registry(bundled=True):
            url = reverse("plugins:tool", args=["name-twins-report"])
            r = self.client.get(url)
            self.assertContains(r, 'name="min_km"')
            r = self.client.post(url, {"min_km": "1"})
            self.assertContains(r, "GCV2")
            self.assertContains(r, "Show in list / map")

    def test_invalid_param_rerenders_form(self):
        with isolated_registry(bundled=True):
            r = self.client.post(reverse("plugins:tool", args=["name-twins-report"]), {"min_km": "abc"})
            self.assertEqual(r.status_code, 200)
            self.assertIsNone(r.context["result"])

    def test_filter_only_output_redirects_to_list(self):
        with isolated_registry():
            @tool(name="just-filter")
            def just_filter(params, ctx):
                ctx.report_filter(codes=["GCV1"], label="One cache")

            r = self.client.post(reverse("plugins:tool", args=["just-filter"]))
            self.assertEqual(r.status_code, 302)
            name = parse_qs(urlparse(r["Location"]).query)["f"][0]
            self.assertEqual(name, "Plugin: One cache")
            self.assertTrue(SavedFilter.objects.filter(name=name).exists())

            r = self.client.post(reverse("plugins:save_filter"), {"snapshot": name, "name": "My one"})
            self.assertEqual(r.status_code, 302)
            self.assertEqual(SavedFilter.objects.get(name="My one").tree, SavedFilter.objects.get(name=name).tree)

    def test_failing_tool_shows_error(self):
        with isolated_registry():
            @tool(name="boom")
            def boom(params, ctx):
                raise ValueError("kaputt")

            with self.assertLogs("plugin_runtime.runner", "ERROR"):
                r = self.client.post(reverse("plugins:tool", args=["boom"]))
            self.assertContains(r, "kaputt")

    def test_disabled_tool_is_hidden(self):
        with isolated_registry(bundled=True):
            entry = registry.get("tool", "name-twins-report")
            url = reverse("plugins:tool", args=[entry.name])
            self.client.post(reverse("plugins:toggle", args=[entry.shape, entry.name]), {"enabled": "0"})
            self.assertEqual(self.client.get(url).status_code, 404)
            self.client.post(reverse("plugins:toggle", args=[entry.shape, entry.name]), {"enabled": "1"})
            self.assertEqual(self.client.get(url).status_code, 200)

    def test_filter_dialog_has_plugins_tab(self):
        with isolated_registry(bundled=True):
            r = self.client.get(reverse("geocaches:filter_dialog_options"))
            self.assertContains(r, 'data-field="plugin.name-twin"')

    def test_list_with_plugin_filter(self):
        with isolated_registry(bundled=True):
            make_cache("GCV3", "Twin", lat=48.2, owner="c", owner_gc_id=3)
            from geocaches.filtering.filter_expr import Group, to_url_param
            fx = to_url_param(Group.from_dict(
                {"g": "and", "c": [{"f": "plugin.name-twin", "op": "match", "v": {"mode": "completes"}}]}
            ))
            r = self.client.get(reverse("geocaches:list") + "?fx=" + fx)
            self.assertContains(r, "GCV3")
            self.assertNotContains(r, "GCV1")
