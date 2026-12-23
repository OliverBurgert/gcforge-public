import logging.config
import re
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.test import SimpleTestCase

PUBLIC = Path(settings.BASE_DIR) / "scripts" / "settings_public.py"


class LoggingConfigTest(SimpleTestCase):
    """Tracebacks of unhandled exceptions must reach gcforge.log."""

    def _check(self, config):
        self.assertIn("gcforge_file", config["root"]["handlers"])
        for name in ("django", "django.request"):
            self.assertNotIn("propagate", config["loggers"].get(name, {}))

    def test_this_build(self):
        self._check(settings.LOGGING)

    @skipUnless(PUBLIC.exists(), "public build")
    def test_public_build(self):
        source = PUBLIC.read_text(encoding="utf-8")
        block = re.search(r"^LOGGING = (\{.*?^\})", source, re.M | re.S).group(1)
        config = eval(block, {"LOG_DIR": Path("."), "DEBUG": False})  # noqa: S307
        self._check(config)
        config["handlers"]["gcforge_file"] = {"class": "logging.NullHandler"}
        logging.config.dictConfigClass(config)  # raises on malformed entries
