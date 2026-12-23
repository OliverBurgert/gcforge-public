"""Tests for the background task runner — result handling around cancellation.

Regression coverage for a bug where cancel_task() flipping state to CANCELLED
caused the wrapper to silently drop whatever fn() returned if it happened to
finish (fully or partially) just after the cancel request went out — leaving
callers with no data even though the work had actually completed.
"""

import threading
import time

from django.test import TestCase, override_settings

from geocaches.tasks import runner


class CancelRaceTest(TestCase):
    def _submit_via_executor(self, fn):
        """Submit through the real background-executor path.

        The test settings force TASKS_RUN_SYNC=True (tasks run inline) so the
        in-memory test DB isn't raced by executor threads — but that also runs
        fn() to completion before submit_task() returns, making it impossible
        to call cancel_task() while a task is actually RUNNING. Override it
        for this test, which needs the real race.
        """
        with override_settings(TASKS_RUN_SYNC=False):
            return runner.submit_task("test task", fn)

    def test_result_preserved_when_fn_finishes_after_cancel(self):
        started = threading.Event()
        release = threading.Event()

        def fn(task_info=None):
            started.set()
            release.wait(timeout=5)
            return {"caches": [1, 2, 3]}

        task_id = self._submit_via_executor(fn)
        self.assertTrue(started.wait(timeout=5))
        self.assertTrue(runner.cancel_task(task_id))

        info = runner.get_task(task_id)
        self.assertEqual(info["state"], "cancelled")
        # Set immediately by cancel_task(), not left dangling until fn() exits.
        self.assertIsNotNone(info["completed_at"])

        release.set()  # let fn() finish "too late", after the cancel request
        for _ in range(50):
            info = runner.get_task(task_id)
            if info["result"] is not None:
                break
            time.sleep(0.05)

        # Cancellation intent is preserved (state stays "cancelled")...
        self.assertEqual(info["state"], "cancelled")
        # ...but the data fn() actually produced isn't discarded.
        self.assertEqual(info["result"], {"caches": [1, 2, 3]})

    def test_cancel_returns_false_for_unknown_or_finished_task(self):
        self.assertFalse(runner.cancel_task("does-not-exist"))


@override_settings(TASKS_RUN_SYNC=False)
class PendingTaskTest(TestCase):
    """Both workers are occupied, so a third task has to wait."""

    def setUp(self):
        self.release = threading.Event()
        self.blockers = [
            runner.submit_task("blocker", lambda task_info=None: self.release.wait(5)) for _ in range(2)
        ]
        self.addCleanup(self.release.set)

    def test_waiting_task_is_busy_and_can_be_cancelled(self):
        ran = threading.Event()
        task_id = runner.submit_task("waiting", lambda task_info=None: ran.set())
        self.assertTrue(runner.is_busy(task_id))
        self.assertTrue(runner.cancel_task(task_id))
        self.assertFalse(runner.is_busy(task_id))
        self.release.set()
        self.assertFalse(ran.wait(0.3))
        self.assertEqual(runner.get_task(task_id)["state"], "cancelled")

    def test_long_waits_do_not_need_a_worker(self):
        ran = threading.Event()
        runner.submit_task_in_own_thread("pq", lambda task_info=None: ran.set())
        self.assertTrue(ran.wait(2))

    def test_cancelled_task_counts_as_active_until_it_returns(self):
        deadline = time.monotonic() + 2
        while not runner._registry[self.blockers[0]].working and time.monotonic() < deadline:
            time.sleep(0.01)
        runner.cancel_task(self.blockers[0])
        self.assertIn(self.blockers[0], {t["id"] for t in runner.active_tasks()})


class QueuedEnrichmentTest(TestCase):
    def test_import_during_an_enrichment_is_enriched_too(self):
        from unittest.mock import patch

        from geocaches.models import Geocache
        from geocaches.tasks import enrich

        seen = []

        def fake(qs, fields, overwrite, **kwargs):
            seen.append(fields)
            if len(seen) == 1:
                self.assertFalse(enrich.start_enrichment(Geocache.objects.all(), {"b"}))
                self.assertTrue(enrich.start_enrichment(Geocache.objects.all(), {"c"}, queue=True))

        def submit(name, fn, *args, **kwargs):
            enrich._current_task_id = "x"
            with patch.object(enrich, "is_busy", return_value=True):
                fn(*args, task_info=runner.TaskInfo(id="x", name=name))
            return "x"

        with patch("geocaches.enrichment.enrich_queryset", fake), patch.object(enrich, "submit_task", submit), \
                patch.object(enrich, "is_busy", return_value=False):
            enrich.start_enrichment(Geocache.objects.all(), {"a"})
        self.assertEqual(seen, [{"a"}, {"c"}])
