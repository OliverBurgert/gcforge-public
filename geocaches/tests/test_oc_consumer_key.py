from django.test import TestCase

from geocaches.sync.oc_client import OCClient
from preferences.models import UserPreference


class CustomConsumerKeyTest(TestCase):
    """OAuth tokens only work with the consumer key they were issued for."""

    def test_own_key_is_used(self):
        UserPreference.set("okapi_consumer_key_oc_de", "mykey")
        UserPreference.set("okapi_consumer_secret_oc_de", "mysecret")
        client = OCClient("oc_de")
        self.assertEqual((client._consumer_key, client._consumer_secret), ("mykey", "mysecret"))
