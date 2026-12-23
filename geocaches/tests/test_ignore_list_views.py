"""Ignore list page: only report, and only do, what really happened."""

from unittest.mock import patch

from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from geocaches.models import IgnoreListEntry, IgnoreSource


class IgnoreListViewTest(TestCase):
    def _post(self, name, data, **kwargs):
        r = self.client.post(reverse(f"geocaches:{name}", **kwargs), data)
        return [m.level_tag for m in get_messages(r.wsgi_request)]

    def test_failed_add_is_not_reported_as_success(self):
        with patch("geocaches.views.ignore_lists.add_gc", side_effect=RuntimeError("offline")):
            self.assertEqual(self._post("ignore_lists_add", {"code": "GC1", "targets": ["gc"]}), ["error"])

    def test_move_also_removes_the_entry_on_the_website(self):
        IgnoreListEntry.objects.create(code="GC1", source=IgnoreSource.GC)
        with patch("geocaches.views.ignore_lists.remove_gc") as remove:
            self._post("ignore_lists_bulk_transfer", {"action": "move:internal"})
        remove.assert_called_once_with("GC1")
        self.assertTrue(IgnoreListEntry.objects.filter(source=IgnoreSource.INTERNAL).exists())
