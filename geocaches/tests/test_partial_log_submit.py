"""One of two platforms refuses a log: a retry must only reach that one."""

from datetime import datetime, timezone
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from geocaches.models import Geocache, Note
from geocaches.services.bulk_logging import submit_field_note
from geocaches.sync import gc_access
from geocaches.sync.gc_web import log_client

WHEN = datetime(2026, 5, 1, 10, 0, tzinfo=timezone.utc)


class PartialSubmitTest(TestCase):
    def setUp(self):
        self.cache = Geocache.objects.create(
            gc_code="GC1", oc_code="OC1", name="n", cache_type="Traditional", latitude=48, longitude=9,
        )
        self.note = Note.objects.create(geocache=self.cache, note_type="field_note", log_type="Found it")
        gc = patch("geocaches.sync.gc_access.submit_gc_log", return_value=("gc_web", {"referenceCode": "GL1"}))
        oc = patch("geocaches.sync.oc_client.OCClient")
        self.gc_submit = gc.start()
        self.oc_submit = oc.start().return_value.submit_log
        self.addCleanup(patch.stopall)
        self.oc_submit.side_effect = RuntimeError("wrong password")

    def _submit(self):
        return submit_field_note(
            self.note, log_type="Found it", logged_at_utc=WHEN, text="t", sequence_number=7,
            platforms=["gc", "oc_de"], passphrase="", images=[], give_favourite=False, recommend=False,
        )

    def test_retry_skips_the_platform_that_took_the_log(self):
        self.assertFalse(self._submit().success)
        self.note.refresh_from_db()
        self.assertIsNone(self.note.submitted_at)
        self.assertEqual(self.note.submitted_platforms, ["gc"])

        self.oc_submit.side_effect = None
        self.oc_submit.return_value = {"log_uuid": "u"}
        self.assertTrue(self._submit().success)
        self.assertEqual(self.gc_submit.call_count, 1)
        self.assertEqual(self.oc_submit.call_count, 2)
        self.assertEqual(self.cache.logs.count(), 1)
        self.note.refresh_from_db()
        self.assertIsNotNone(self.note.submitted_at)

    def test_detail_page_offers_only_the_missing_platform(self):
        response = self.client.post(reverse("geocaches:log_submit", args=["GC1"]), {
            "log_type": "Found it", "logged_at": "2026-05-01T12:00", "text": "tftc", "platforms": ["gc", "oc_de"],
        })
        self.assertIn("?log_retry=", response.url)
        context = self.client.get(response.url).context
        done = {p["id"]: p["done"] for p in context["submit_platforms"]}
        self.assertEqual(done, {"gc": True, "oc_de": False})
        self.assertEqual(context["log_text_value"], "tftc")
        self.assertEqual(context["logged_at_value"], "2026-05-01T12:00")


class NoSecondLogTest(SimpleTestCase):
    def test_failed_favourite_point_still_reports_the_log(self):
        with patch.object(log_client, "create_log", return_value={"logReferenceCode": "GL1"}), \
                patch.object(log_client, "update_log", side_effect=RuntimeError("no points left")):
            result = log_client.submit_log("GC1", "Found it", "2026-05-01", "t", use_favourite_point=True)
        self.assertEqual(result, {"referenceCode": "GL1", "favourite_error": "no points left"})

    @patch("geocaches.feature_flags.gc_api_available", return_value=True)
    @patch("geocaches.sync.gc_access.gc_access_mode", return_value="api_preferred")
    def test_missing_answer_does_not_trigger_a_second_submission(self, *_):
        with patch.object(gc_access, "get_gc_client") as client, patch.object(gc_access, "_web_log_client") as web:
            client.return_value.submit_log.side_effect = TimeoutError()
            with self.assertRaisesMessage(RuntimeError, "may have been posted"):
                gc_access.submit_gc_log("GC1", "Found it", "2026-05-01", "t")
        web.assert_not_called()
