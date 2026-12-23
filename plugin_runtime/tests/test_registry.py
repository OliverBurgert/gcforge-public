"""Decorators, registry and loader (docs/plugin-architecture.md §5, §14)."""
import tempfile
import textwrap
import uuid
from pathlib import Path

from django.test import SimpleTestCase

from plugin_runtime import PluginRegistrationError, registry, tool
from plugin_runtime import filter as plugin_filter

from .helpers import FIXTURES, isolated_registry


def _write(directory: Path, body: str, name: str | None = None) -> str:
    mod = name or f"p_{uuid.uuid4().hex[:8]}"
    (directory / f"{mod}.py").write_text(textwrap.dedent(body), encoding="utf-8")
    return mod


class DecoratorTests(SimpleTestCase):
    def test_registers_with_metadata(self):
        with isolated_registry():
            @tool(name="t-one", display="T one", params=[{"name": "n", "type": "int", "default": 3}])
            def t_one(params, ctx):
                return None

            e = registry.get("tool", "t-one")
            self.assertIs(e.fn, t_one)
            self.assertEqual(e.display, "T one")
            self.assertEqual(e.params[0]["default"], 3)
            self.assertEqual(e.origin, "user")

    def test_invalid_metadata_is_rejected(self):
        with isolated_registry():
            with self.assertRaises(PluginRegistrationError):
                tool(name="Bad Name")
            with self.assertRaises(PluginRegistrationError):
                tool(name="ok", api_version=99)
            with self.assertRaises(PluginRegistrationError):
                tool(name="ok", params=[{"name": "x", "type": "date"}])
            with self.assertRaises(PluginRegistrationError):
                tool(name="ok", params=[{"name": "x", "type": "choice"}])
            with self.assertRaises(PluginRegistrationError):
                plugin_filter(name="ok", async_run=True)

    def test_duplicate_name_is_rejected(self):
        with isolated_registry():
            tool(name="dup")(lambda p, c: None)
            with self.assertRaises(PluginRegistrationError):
                tool(name="dup")(lambda p, c: None)
            # Same name, different shape is fine.
            plugin_filter(name="dup")(lambda p, c: [])


class LoaderTests(SimpleTestCase):
    def test_bundled_plugins_load(self):
        with isolated_registry(bundled=True):
            self.assertEqual(registry.get("filter", "name-twin").origin, "bundled")
            self.assertEqual(registry.get("tool", "name-twins-report").origin, "bundled")
            self.assertEqual(registry.errors(), [])

    def test_user_plugin_overrides_bundled(self):
        with tempfile.TemporaryDirectory() as d:
            _write(Path(d), """
                from plugin_runtime import tool

                @tool(name="name-twins-report", display="Mine")
                def mine(params, ctx):
                    pass
            """)
            with isolated_registry(bundled=True, user_dir=d):
                e = registry.get("tool", "name-twins-report")
                self.assertEqual(e.origin, "user")
                self.assertEqual(e.display, "Mine")
                self.assertEqual(e.overrides.origin, "bundled")
                self.assertEqual(registry.overridden_entries(), [e.overrides])

    def test_errors_are_recorded_and_other_plugins_still_load(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            _write(path, "import surely_not_an_installed_module\n", name="a_broken")
            _write(path, "raise RuntimeError('boom')\n", name="b_boom")
            _write(path, """
                from plugin_runtime import tool

                @tool(name="good")
                def good(params, ctx):
                    pass
            """, name="c_good")
            _write(path, """
                from plugin_runtime import tool

                @tool(name="good")
                def again(params, ctx):
                    pass
            """, name="d_dup")
            _write(path, "raise RuntimeError('never imported')\n", name="_private")
            with self.assertLogs("plugin_runtime.loader", "ERROR"), isolated_registry(user_dir=d):
                self.assertIsNotNone(registry.get("tool", "good"))
                errs = {e.module.rsplit(".", 1)[-1]: e for e in registry.errors()}
                self.assertEqual(set(errs), {"a_broken", "b_boom", "d_dup"})
                self.assertEqual(errs["a_broken"].missing_module, "surely_not_an_installed_module")
                self.assertIn("boom", errs["b_boom"].message)
                self.assertIn("Duplicate", errs["d_dup"].message)

    def test_user_plugin_can_import_bundled_library(self):
        with isolated_registry(bundled=True, user_dir=FIXTURES / "user_plugins"):
            e = registry.get("tool", "gc4eh58")
            self.assertIsNotNone(e)
            self.assertEqual(e.origin, "user")
            self.assertEqual(registry.errors(), [])

    def test_missing_directory_is_ignored(self):
        with isolated_registry(user_dir=Path(tempfile.gettempdir()) / "gcforge-no-such-dir-xyz"):
            self.assertEqual(registry.all_entries(), [])
