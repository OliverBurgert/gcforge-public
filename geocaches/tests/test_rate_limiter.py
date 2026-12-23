import threading
import time

from django.test import SimpleTestCase

from geocaches.sync.rate_limiter import RateLimiter


class RateLimiterTest(SimpleTestCase):
    def test_interval_is_kept(self):
        limiter = RateLimiter(20)
        start = time.monotonic()
        for _ in range(4):
            self.assertTrue(limiter.wait())
        self.assertGreaterEqual(time.monotonic() - start, 0.14)

    def test_cancelling_does_not_wait_for_another_thread(self):
        limiter = RateLimiter(0.5)
        limiter.wait()
        other = threading.Thread(target=limiter.wait)
        other.start()
        time.sleep(0.05)
        cancelled = threading.Event()
        cancelled.set()
        start = time.monotonic()
        self.assertFalse(limiter.wait(cancelled))
        self.assertLess(time.monotonic() - start, 0.5)
        other.join()
