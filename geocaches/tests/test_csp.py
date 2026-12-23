import json

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from accounts import okapi_client
from geocaches.views import csp_report


class CspTest(TestCase):
    def setUp(self):
        csp_report._seen.clear()

    def _report(self, **fields):
        return self.client.post(
            reverse("geocaches:csp_report"),
            json.dumps({"csp-report": fields}),
            content_type="application/csp-report",
        )

    def test_policy_is_sent_but_not_enforced(self):
        response = self.client.get(reverse("geocaches:list"))
        policy = response["Content-Security-Policy-Report-Only"]
        self.assertIn("object-src 'none'", policy)
        self.assertIn(f"report-uri {reverse('geocaches:csp_report')}", policy)
        self.assertNotIn("Content-Security-Policy", response)

    def test_oauth_sites_are_allowed_form_targets(self):
        allowed = settings.SECURE_CSP_REPORT_ONLY["form-action"]
        for url in okapi_client._OC_NODES.values():
            self.assertIn(url, allowed)

    def test_violation_is_logged_once_without_query(self):
        fields = {
            "effective-directive": "connect-src",
            "blocked-uri": "https://evil.example/x?secret=1",
            "document-uri": "http://127.0.0.1:8000/?q=home",
        }
        with self.assertLogs("geocaches.client", "WARNING") as cm:
            self.assertEqual(self._report(**fields).status_code, 204)
            self._report(**fields)
        self.assertEqual(len(cm.output), 1)
        self.assertIn("connect-src would block 'https://evil.example/x'", cm.output[0])
        self.assertNotIn("secret", cm.output[0])

    def test_addons_and_rubbish_are_ignored(self):
        with self.assertNoLogs("geocaches.client", "WARNING"):
            self._report(**{"effective-directive": "script-src", "source-file": "moz-extension://abc/x.js"})
            for body in ("nope", "[]", '{"csp-report": 1}'):
                response = self.client.post(reverse("geocaches:csp_report"), body, content_type="application/csp-report")
                self.assertEqual(response.status_code, 400)
