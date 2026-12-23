"""The image cache fetches URLs that strangers put into listings and logs."""

import tempfile
import urllib.request
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from geocaches.models import CachedImage
from geocaches.services import image_cache


def _resolves_to(ip):
    return patch.object(image_cache.socket, "getaddrinfo", return_value=[(0, 0, 0, "", (ip, 80))])


class PublicHostTest(SimpleTestCase):
    def test_local_targets_are_refused(self):
        for ip in ("127.0.0.1", "192.168.1.1", "10.0.0.1", "169.254.169.254", "::1", "fe80::1%4"):
            with self.subTest(ip), _resolves_to(ip), self.assertRaises(ValueError):
                image_cache._require_public_host("http://example.org/a.png")

    def test_only_web_schemes(self):
        for url in ("file:///C:/secret.png", "ftp://example.org/a.png", "nonsense"):
            with self.subTest(url), self.assertRaises(ValueError):
                image_cache._require_public_host(url)

    def test_public_address_is_fine(self):
        with _resolves_to("93.184.216.34"):
            image_cache._require_public_host("https://example.org/a.png")

    def test_redirect_to_a_local_address_is_refused(self):
        req = urllib.request.Request("http://example.org/a.png")
        with _resolves_to("127.0.0.1"), self.assertRaises(ValueError):
            image_cache._PublicRedirectHandler().redirect_request(req, None, 302, "", {}, "http://router/")


class ProxyResponseTest(TestCase):
    def _serve(self, filename, mime):
        url = "https://example.org/" + filename
        with tempfile.TemporaryDirectory() as d, patch.object(image_cache, "CACHE_ROOT", Path(d)):
            (Path(d) / "tb_icon").mkdir()
            (Path(d) / "tb_icon" / filename).write_bytes(b"GIF89a<svg/>")
            CachedImage.objects.create(category="tb_icon", source_url=url, filename=filename, mime_type=mime, bytes=1)
            response = self.client.get(reverse("geocaches:cached_image_proxy"), {"u": url, "c": "tb_icon"})
            response.close()
        return response

    def test_svg_is_sandboxed(self):
        response = self._serve("a.svg", "image/svg+xml")
        self.assertIn("sandbox", response["Content-Security-Policy"])
        self.assertIn("default-src 'none'", response["Content-Security-Policy"])

    def test_non_image_type_from_the_server_is_not_passed_on(self):
        self.assertEqual(self._serve("a.gif", "text/html")["Content-Type"], "image/gif")
