"""Adventure Lab API fields: storage, cache detail display, stage video in
GPX export and text search."""
from django.test import TestCase
from django.urls import reverse

from geocaches.exporters.gpx_gc import export_gpx
from geocaches.filtering.filter_expr import Group, compile_tree
from geocaches.models import Adventure, Geocache
from geocaches.services.save_alc import save_adventure_from_api

GUID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def _data(**overrides):
    data = {
        "adventure_guid": GUID, "title": "Video Adventure", "owner": "Owner", "lat": 48.0, "lon": 9.0,
        "status": "Active", "description": "Adventure text", "stage_count": 1,
        "adventure_credit": {"isFeatured": True, "maxStages": 10, "hyperlinksAllowed": True},
        "custom_access_code": "Tierpark", "visibility": "Public", "is_archived": False,
        "completion_status": "InProgress",
        "stages": [{
            "stage_uuid": "s-1", "stage_number": 1, "lat": 48.001, "lon": 9.001, "name": "Bridge",
            "question": "How many arches?", "description": "Look closely.",
            "youtube_video_id": "dQw4w9WgXcQ",
        }],
    }
    data.update(overrides)
    return data


class AdventureFieldStorageTests(TestCase):
    def test_fields_stored_and_updated(self):
        adv, _ = save_adventure_from_api(_data())
        adv.refresh_from_db()
        self.assertEqual(adv.adventure_credit["maxStages"], 10)
        self.assertEqual((adv.custom_access_code, adv.visibility, adv.completion_status),
                         ("Tierpark", "Public", "InProgress"))
        self.assertIs(adv.is_archived, False)

        save_adventure_from_api(_data(custom_access_code="", completion_status="Completed", is_archived=True))
        adv.refresh_from_db()
        self.assertEqual((adv.custom_access_code, adv.completion_status), ("", "Completed"))
        self.assertIs(adv.is_archived, True)

    def test_payload_without_keys_keeps_values(self):
        save_adventure_from_api(_data())
        data = _data()
        for key in ("custom_access_code", "visibility", "completion_status", "adventure_credit", "is_archived"):
            data.pop(key)
        adv, _ = save_adventure_from_api(data)
        adv.refresh_from_db()
        self.assertEqual(adv.custom_access_code, "Tierpark")
        self.assertIs(adv.is_archived, False)

    def test_labels(self):
        adv = Adventure(adventure_credit={"isFeatured": True, "maxStages": 5, "feeAllowed": False},
                        completion_status="NotStarted")
        self.assertEqual(adv.credit_labels, ["featured", "up to 5 stages"])
        self.assertEqual(adv.completion_status_label, "not started")
        self.assertEqual(Adventure(completion_status="Weird").completion_status_label, "Weird")


class StageVideoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.adv, _ = save_adventure_from_api(_data())
        cls.stage = Geocache.objects.get(adventure=cls.adv, al_detail__isnull=False)
        cls.parent = Geocache.objects.get(adventure=cls.adv, is_al_parent=True)

    def test_detail_pages(self):
        r = self.client.get(reverse("geocaches:detail", args=[self.stage.display_code]))
        self.assertContains(r, 'href="https://www.youtube.com/watch?v=dQw4w9WgXcQ" target="_blank"')
        r = self.client.get(reverse("geocaches:detail", args=[self.parent.display_code]))
        self.assertContains(r, "Tierpark")
        self.assertContains(r, "in progress")
        self.assertContains(r, "featured, up to 10 stages, links allowed")

    def test_gpx_contains_video(self):
        xml = export_gpx(Geocache.objects.filter(pk=self.stage.pk)).decode()
        self.assertIn("Video: https://www.youtube.com/watch?v=dQw4w9WgXcQ", xml)
        xml = export_gpx(Geocache.objects.filter(adventure=self.adv),
                         opts={"alc_stages": "child_only"}).decode()
        self.assertIn("Video: https://www.youtube.com/watch?v=dQw4w9WgXcQ", xml)

    def test_description_search_finds_question_and_video(self):
        def match(op, v):
            tree = Group.from_dict({"g": "and", "c": [{"f": "description", "op": op, "v": v}]})
            return set(Geocache.objects.filter(compile_tree(tree)).values_list("pk", flat=True))

        self.assertEqual(match("contains", "dQw4w9"), {self.stage.pk})
        self.assertEqual(match("contains", "how many arches"), {self.stage.pk})
        self.assertNotIn(self.stage.pk, match("not_contains", "dQw4w9"))
        self.assertIn(self.parent.pk, match("not_contains", "dQw4w9"))
