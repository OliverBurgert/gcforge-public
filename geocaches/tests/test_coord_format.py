from django.test import SimpleTestCase

from geocaches.geo.coords import format_dmm, format_dms


class CoordFormatTest(SimpleTestCase):
    def test_minutes_and_seconds_carry_over(self):
        self.assertEqual(format_dmm(48.99999999, -9.5), ("N 49° 00.000'", "W 09° 30.000'"))
        self.assertEqual(format_dms(48.99999, 9.0166), ("N 49° 00' 00.0\"", "E 09° 00' 59.8\""))
