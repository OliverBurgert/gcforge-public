"""Notes keep their time when they are saved again."""

import re
from datetime import datetime, timezone

from django.test import TestCase
from django.urls import reverse

from geocaches.models import Geocache, Note


class NoteTimeRoundTripTest(TestCase):
    def test_saving_the_unchanged_form_keeps_the_time(self):
        cache = Geocache.objects.create(gc_code="GC1", name="n", cache_type="Traditional", latitude=48, longitude=9)
        when = datetime(2026, 5, 1, 22, 30, tzinfo=timezone.utc)
        note = Note.objects.create(geocache=cache, note_type="field_note", body="b", logged_at=when)
        html = self.client.get(reverse("geocaches:detail", args=["GC1"])).content.decode()
        shown = re.findall(r'name="logged_at"[^>]*value="([^"]+)"', html)
        self.assertIn("2026-05-02T00:30", shown)
        self.client.post(reverse("geocaches:note_update", args=[note.pk]), {"body": "b", "logged_at": "2026-05-02T00:30"})
        note.refresh_from_db()
        self.assertEqual(note.logged_at, when)
