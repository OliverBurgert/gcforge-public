"""An action must never run on every cache because its filter was broken."""

from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from geocaches.models import CacheType, Geocache
from preferences.models import ReferencePoint

BROKEN = {
    "malformed fx": {"fx": "garbage"},
    "renamed saved filter": {"f": "gone"},
    "missing saved where clause": {"where_name": "gone"},
    "bad sql": {"where_sql": "nope("},
    "viewport without box": {"target": "viewport"},
    "viewport with bad box": {"target": "viewport", "vbox": "1,2,x,4"},
    "unknown target": {"target": "everything"},
    "bad geo": {"geo": "rect:bad"},
    "one bad geo region of two": {"geo": "rect:0,0,2,2|circle:bad"},
    "radius without reference point": {"radius": "5"},
    "bearing without reference point": {"bearing": "N"},
    "unknown elevation band": {"elevation": "42"},
    "unknown flag": {"flag": "nope"},
}


class ActionFilterScopeTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        for i in range(1, 4):
            Geocache.objects.create(
                gc_code=f"GC1000{i}", name=str(i), cache_type=CacheType.TRADITIONAL,
                latitude=float(i), longitude=float(i),
            )

    def test_broken_filter_deletes_nothing(self):
        url = reverse("geocaches:delete_filtered")
        for label, params in BROKEN.items():
            with self.subTest(label):
                query = "&".join(f"{k}={v}" for k, v in params.items())
                response = self.client.post(f"{url}?{query}")
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response["Location"].startswith(reverse("geocaches:list")))
                self.assertEqual(Geocache.objects.count(), 3)

    def test_user_is_told_why(self):
        response = self.client.get(reverse("geocaches:delete_filtered"), {"f": "gone"})
        text = [str(m) for m in get_messages(response.wsgi_request)]
        self.assertEqual(len(text), 1)
        self.assertIn("gone", text[0])

    def test_fetch_callers_get_json(self):
        response = self.client.get(
            reverse("geocaches:export_gpx"), {"fx": "garbage"}, headers={"Sec-Fetch-Mode": "cors"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json())

    def test_radius_works_with_a_reference_point(self):
        ReferencePoint.objects.create(name="Home", latitude=1.0, longitude=1.0, is_default=True)
        response = self.client.get(reverse("geocaches:delete_filtered"), {"radius": "5"})
        self.assertEqual(response.context["count"], 1)

    def test_list_still_opens_with_a_broken_filter(self):
        for label, params in BROKEN.items():
            with self.subTest(label):
                self.assertEqual(self.client.get(reverse("geocaches:list"), params).status_code, 200)
