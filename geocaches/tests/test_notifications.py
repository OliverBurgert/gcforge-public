"""GC instant notifications: syncing with the website."""

from unittest.mock import patch

from bs4 import BeautifulSoup
from django.test import SimpleTestCase, TestCase

from geocaches.models import GCNotification
from geocaches.services import notifications as svc
from geocaches.sync.gc_web import notify


class SyncTest(TestCase):
    def setUp(self):
        self.detail = {
            "nid": "1", "name": "Home", "latitude": 48.0, "longitude": 9.0, "radius_km": 20,
            "cache_type_id": 2, "log_event_ids": [9], "recipient_email": "a@example.org", "enabled": True,
        }
        self.n = svc._create_local_from_detail(self.detail)

    def _sync(self):
        row = {"nid": "1", "name": self.detail["name"], "type_id": 2, "enabled": self.detail["enabled"]}
        with patch.object(notify, "list_notifications", return_value=[row]), \
                patch.object(notify, "fetch_notification_detail", return_value=self.detail):
            return svc.sync_with_server()

    def test_edit_that_could_not_be_sent_stays_marked(self):
        with patch.object(notify, "update_notification", side_effect=RuntimeError("offline")), \
                self.assertRaises(RuntimeError):
            svc.update_notification(self.n.pk, radius_km=50, name="New name")
        self.assertEqual(self._sync()["unsent"], 1)
        self.n.refresh_from_db()
        self.assertEqual((self.n.radius_km, self.n.name), (50, "New name"))
        self.assertTrue(svc.is_out_of_sync(self.n))

    def test_edit_that_did_arrive_is_recognised(self):
        GCNotification.objects.update(radius_km=50)
        self.detail["radius_km"] = 50
        self.assertEqual(self._sync()["matched"], 1)
        self.n.refresh_from_db()
        self.assertFalse(svc.is_out_of_sync(self.n))

    def test_change_on_the_website_is_taken_over(self):
        self.detail["name"] = "Renamed there"
        self.assertEqual(self._sync()["auto_updated"], 1)
        self.n.refresh_from_db()
        self.assertEqual(self.n.name, "Renamed there")

    def test_disabling_does_not_enable_one_already_disabled_there(self):
        with patch.object(notify, "list_notifications", return_value=[{"nid": "1", "enabled": False}]), \
                patch.object(notify, "toggle_notification") as toggle:
            self.assertFalse(svc.toggle_enabled(self.n.pk))
        toggle.assert_not_called()

    def test_failures_are_not_counted_as_done(self):
        with patch.object(notify, "delete_notification", side_effect=RuntimeError("x")):
            self.assertEqual(svc.delete_by_location(None), (0, 1))
        self.assertTrue(GCNotification.objects.exists())


class NotifyPageTest(SimpleTestCase):
    def test_minutes_never_round_up_to_sixty(self):
        self.assertEqual(notify._decimal_to_mindec(-48.9999999), (49, "0.000", -1))
        self.assertEqual(notify._decimal_to_mindec(9.5), (9, "30.000", 1))

    def test_page_without_the_form_is_an_error(self):
        with patch.object(notify, "_get", return_value=BeautifulSoup("<html></html>", "html.parser")):
            with self.assertRaises(RuntimeError):
                notify.fetch_notification_detail("1")
