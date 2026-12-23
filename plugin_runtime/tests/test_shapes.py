"""Views for every plugin shape, background runs, file reports, copying."""
import tempfile
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from geocaches.models import Geocache, Tag, Waypoint
from plugin_runtime import PluginRegistrationError, bulk_action, cache_action, export_format, importer, registry, tool
from plugin_runtime.runner import load_last_result

from .helpers import FIXTURES, isolated_registry, make_cache

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


class DecoratorOptionTests(TestCase):
    def test_shape_options(self):
        with isolated_registry():
            with self.assertRaises(PluginRegistrationError):
                export_format(name="no-filename")
            with self.assertRaises(PluginRegistrationError):
                export_format(name="x", filename="a.csv", async_run=True)
            with self.assertRaises(PluginRegistrationError):
                importer(name="x", sources=("ftp",))
            with self.assertRaises(PluginRegistrationError):
                tool(name="x", filename="a.csv")


class ShapeViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        make_cache("GCS1", "Alpha", cache_type="Traditional")
        make_cache("GCS2", "Beta", cache_type="Mystery", lat=48.1)

    def test_cache_action(self):
        with isolated_registry():
            @cache_action(name="wp", cache_types=["Traditional"], params=[{"name": "n", "type": "str", "default": "W"}])
            def wp(cache, params, ctx):
                ctx.add_waypoint(cache["code"], lat=cache["latitude"], lon=cache["longitude"], name=params["n"])
                ctx.log("added")

            r = self.client.get(reverse("geocaches:detail", args=["GCS1"]))
            self.assertContains(r, reverse("plugins:cache_action", args=["wp", "GCS1"]))
            r = self.client.get(reverse("geocaches:detail", args=["GCS2"]))
            self.assertNotContains(r, reverse("plugins:cache_action", args=["wp", "GCS2"]))
            self.assertEqual(self.client.get(reverse("plugins:cache_action", args=["wp", "GCS2"])).status_code, 404)

            r = self.client.post(reverse("plugins:cache_action", args=["wp", "GCS1"]), {"n": "Parking"})
            self.assertRedirects(r, reverse("geocaches:detail", args=["GCS1"]), fetch_redirect_response=False)
            self.assertEqual(Waypoint.objects.get().name, "Parking")

    def test_bulk_action_uses_current_filter(self):
        with isolated_registry():
            @bulk_action(name="tagger")
            def tagger(codes, params, ctx):
                ctx.add_tag(codes, "bulk")
                ctx.report_markdown(f"{len(codes)} tagged")

            r = self.client.get(reverse("geocaches:list"))
            self.assertContains(r, reverse("plugins:bulk_action", args=["tagger"]))
            url = reverse("plugins:bulk_action", args=["tagger"]) + "?q=Alpha"
            self.assertContains(self.client.get(url), "1 caches")
            r = self.client.post(url)
            self.assertContains(r, "1 tagged")
            self.assertEqual(list(Tag.objects.get(name="bulk").geocaches.values_list("gc_code", flat=True)), ["GCS1"])

    def test_export(self):
        with isolated_registry():
            @export_format(name="codes", filename="codes.txt", content_type="text/plain")
            def codes_export(codes, params, ctx):
                return "\n".join(sorted(codes))

            r = self.client.get(reverse("geocaches:list"))
            self.assertContains(r, reverse("plugins:export", args=["codes"]))
            r = self.client.get(reverse("plugins:export", args=["codes"]))
            self.assertEqual(r["Content-Disposition"], 'attachment; filename="codes.txt"')
            self.assertEqual(r.content, b"GCS1\nGCS2")

    def test_export_with_params_and_error(self):
        with isolated_registry():
            @export_format(name="sep", filename="x.txt", params=[{"name": "s", "type": "str", "default": ","}])
            def sep(codes, params, ctx):
                if params["s"] == "!":
                    raise ValueError("bad separator")
                return params["s"].join(sorted(codes)).encode()

            url = reverse("plugins:export", args=["sep"])
            self.assertContains(self.client.get(url), 'name="s"')
            self.assertEqual(self.client.post(url, {"s": "|"}).content, b"GCS1|GCS2")
            with self.assertLogs("plugin_runtime.runner", "ERROR"):
                self.assertContains(self.client.post(url, {"s": "!"}), "bad separator")

    def test_importer(self):
        with isolated_registry():
            @importer(name="codes-in", sources=("file", "text"), accept=".txt")
            def codes_in(source, params, ctx):
                text = source.decode() if isinstance(source, bytes) else source
                for line in text.split():
                    ctx.import_cache(line, name=f"Imported {line}", latitude=1, longitude=2)
                ctx.report_filter(codes=text.split(), label="Imported")

            r = self.client.get(reverse("geocaches:list"))
            self.assertContains(r, reverse("plugins:importer", args=["codes-in"]))
            url = reverse("plugins:importer", args=["codes-in"])
            self.assertContains(self.client.get(url), 'accept=".txt"')
            self.assertContains(self.client.post(url, {}), "Choose a file")
            r = self.client.post(url, {"source_file": SimpleUploadedFile("c.txt", b"GCI1 GCI2")})
            self.assertEqual(r.status_code, 302)
            self.assertEqual(Geocache.objects.filter(name__startswith="Imported").count(), 2)
            self.client.post(url, {"source_text": "GCI3"})
            self.assertTrue(Geocache.objects.filter(gc_code="GCI3").exists())

    def test_background_run_stores_result(self):
        with isolated_registry():
            @tool(name="slow", async_run=True)
            def slow(params, ctx):
                ctx.progress(1, 2, phase="half")
                ctx.report_table([{"Code": "GCS1"}])

            r = self.client.post(reverse("plugins:tool", args=["slow"]))
            self.assertContains(r, 'id="plugin-task"')
            entry = registry.get("tool", "slow")
            result, _subject = load_last_result(entry)
            self.assertEqual(result.reports[0].rows, [["GCS1"]])
            r = self.client.get(reverse("plugins:result", args=["tool", "slow"]))
            self.assertContains(r, "GCS1")
            self.assertContains(r, "Result of the background run")

    def test_background_failure_is_stored(self):
        with isolated_registry():
            @tool(name="fails", async_run=True)
            def fails(params, ctx):
                raise ValueError("kaputt")

            with self.assertLogs("plugin_runtime.runner", "ERROR"), self.assertLogs("geocaches.tasks", "ERROR"):
                self.client.post(reverse("plugins:tool", args=["fails"]))
            self.assertContains(self.client.get(reverse("plugins:result", args=["tool", "fails"])), "kaputt")

    def test_file_and_html_reports(self):
        with tempfile.TemporaryDirectory() as d, override_settings(DATA_DIR=Path(d)), isolated_registry():
            @tool(name="files")
            def files(params, ctx):
                ctx.report_html("<b>bold</b>", title="H")
                ctx.report_file("a;b\n", filename="../evil/out.csv", content_type="text/csv")

            r = self.client.post(reverse("plugins:tool", args=["files"]))
            self.assertContains(r, "<b>bold</b>", html=True)
            report = r.context["result"].reports[1]
            self.assertEqual(report.filename, "out.csv")
            dl = self.client.get(report.url)
            self.assertEqual(b"".join(dl.streaming_content), b"a;b\n")
            self.assertEqual(self.client.get(reverse("plugins:file", args=["bad-token!", "out.csv"])).status_code, 404)


class ApiReferenceTests(TestCase):
    def test_page_lists_context_methods(self):
        r = self.client.get(reverse("plugins:api"))
        self.assertContains(r, "add_waypoint(")
        self.assertContains(r, "report_filter(")
        self.assertContains(r, "distance_km(")


class CopyTests(TestCase):
    def test_copy_bundled_and_example(self):
        with tempfile.TemporaryDirectory() as d, override_settings(PLUGIN_USER_DIR=Path(d)), \
                isolated_registry(bundled=True):
            r = self.client.get(reverse("plugins:admin"))
            self.assertContains(r, "example_projection.py")
            self.client.post(reverse("plugins:copy", args=["tool", "name-twins-report"]))
            self.assertTrue((Path(d) / "name_twins.py").is_file())
            self.client.post(reverse("plugins:example_copy", args=["example_stats.py"]))
            self.assertTrue((Path(d) / "example_stats.py").is_file())
            r = self.client.post(reverse("plugins:example_copy", args=["example_stats.py"]), follow=True)
            self.assertContains(r, "already exists")
            self.assertEqual(self.client.post(reverse("plugins:example_copy", args=["nope.py"])).status_code, 404)


class ExampleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        make_cache("GCE1", "Alpha", found=True, found_date="2021-03-04")
        make_cache("GCE2", "Beta")

    def test_examples_load_and_run(self):
        with isolated_registry(user_dir=EXAMPLES):
            self.assertEqual(registry.errors(), [])
            r = self.client.post(reverse("plugins:tool", args=["example-finds-per-type"]))
            self.assertContains(r, "2021")
            r = self.client.post(reverse("plugins:export", args=["example-csv"]), {"separator": ","})
            text = r.content.decode("utf-8-sig")
            self.assertTrue(text.startswith("code,name,"))
            self.assertIn("GCE2,Beta", text)
            self.client.post(reverse("plugins:cache_action", args=["example-projection", "GCE1"]),
                             {"bearing": "90", "distance_m": "1000", "name": "East"})
            wp = Waypoint.objects.get(name="East")
            self.assertAlmostEqual(wp.latitude, 48.0, places=3)
            self.assertGreater(wp.longitude, 9.01)

    def test_fixture_dir_still_loads(self):
        with isolated_registry(bundled=True, user_dir=FIXTURES / "user_plugins"):
            self.assertIsNotNone(registry.get("tool", "gc4eh58"))
