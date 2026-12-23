"""Tests for preferences.backup utilities."""

import sqlite3
import tempfile
from datetime import date
from pathlib import Path
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from preferences.backup import (
    RestoreError,
    AUTO_ROTATE_PREFIX,
    _rotate,
    create_backup,
    do_daily_backup,
    fragmentation_info,
    is_auto_rotate,
    list_backups,
    restore_from_path,
    run_startup_maintenance,
    should_vacuum,
)


def _make_sqlite(path: Path) -> None:
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE IF NOT EXISTS t (x INTEGER)")
    conn.commit()
    conn.close()


class IsAutoRotateTest(TestCase):
    def test_auto_rotate_prefix_matches(self):
        self.assertTrue(is_auto_rotate("auto_rotate_gcforge_backup_2025-01-01.sqlite3"))

    def test_manual_backup_not_auto_rotate(self):
        self.assertFalse(is_auto_rotate("my_manual_backup.sqlite3"))

    def test_prefix_in_middle_not_matched(self):
        self.assertFalse(is_auto_rotate("backup_auto_rotate_something.sqlite3"))

    def test_full_path_uses_filename_only(self):
        self.assertTrue(is_auto_rotate("/some/dir/auto_rotate_gcforge.sqlite3"))


class ListBackupsTest(TestCase):
    def test_nonexistent_dir_returns_empty(self):
        result = list_backups(Path("/nonexistent/path/xyz123"))
        self.assertEqual(result, [])

    def test_empty_dir_returns_empty(self):
        with tempfile.TemporaryDirectory() as d:
            result = list_backups(Path(d))
        self.assertEqual(result, [])

    def test_sqlite3_files_returned(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "backup1.sqlite3").touch()
            (p / "backup2.sqlite3").touch()
            result = list_backups(p)
        self.assertEqual(len(result), 2)

    def test_non_sqlite3_files_excluded(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "backup.sqlite3").touch()
            (p / "backup.zip").touch()
            result = list_backups(p)
        self.assertEqual(len(result), 1)

    def test_result_has_expected_keys(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "auto_rotate_test.sqlite3").touch()
            result = list_backups(p)
        self.assertIn("path", result[0])
        self.assertIn("name", result[0])
        self.assertIn("size", result[0])
        self.assertIn("mtime", result[0])
        self.assertIn("auto_rotate", result[0])

    def test_auto_rotate_flag_set_correctly(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "auto_rotate_gcforge.sqlite3").touch()
            (p / "manual_backup.sqlite3").touch()
            result = list_backups(p)
            names = {r["name"]: r["auto_rotate"] for r in result}
        self.assertTrue(names["auto_rotate_gcforge.sqlite3"])
        self.assertFalse(names["manual_backup.sqlite3"])


class RotateTest(TestCase):
    def test_keeps_most_recent_n(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            files = []
            for i in range(5):
                f = p / f"{AUTO_ROTATE_PREFIX}gcforge_{i:02d}.sqlite3"
                f.touch()
                import time; time.sleep(0.01)
                files.append(f)
            _rotate(p, keep=3)
            remaining = list(p.glob(f"{AUTO_ROTATE_PREFIX}*.sqlite3"))
        self.assertEqual(len(remaining), 3)

    def test_manual_backups_not_deleted(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            manual = p / "manual_backup.sqlite3"
            manual.touch()
            for i in range(5):
                f = p / f"{AUTO_ROTATE_PREFIX}gcforge_{i:02d}.sqlite3"
                f.touch()
            _rotate(p, keep=0)
            self.assertTrue(manual.exists())

    def test_keep_zero_deletes_all_auto(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            for i in range(3):
                (p / f"{AUTO_ROTATE_PREFIX}gcforge_{i:02d}.sqlite3").touch()
            _rotate(p, keep=0)
            remaining = list(p.glob(f"{AUTO_ROTATE_PREFIX}*.sqlite3"))
        self.assertEqual(remaining, [])

    def test_keep_more_than_exist_leaves_all(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            for i in range(2):
                (p / f"{AUTO_ROTATE_PREFIX}gcforge_{i:02d}.sqlite3").touch()
            _rotate(p, keep=10)
            remaining = list(p.glob(f"{AUTO_ROTATE_PREFIX}*.sqlite3"))
        self.assertEqual(len(remaining), 2)


class CreateBackupTest(TestCase):
    def test_creates_backup_file(self):
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / "backup.sqlite3"
            db_path = Path(d) / "source.sqlite3"
            _make_sqlite(db_path)
            with patch("preferences.backup.get_db_path", return_value=db_path):
                create_backup(dest)
            self.assertTrue(dest.exists())

    def test_backup_is_valid_sqlite(self):
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / "backup.sqlite3"
            db_path = Path(d) / "source.sqlite3"
            _make_sqlite(db_path)
            with patch("preferences.backup.get_db_path", return_value=db_path):
                create_backup(dest)
            conn = sqlite3.connect(str(dest))
            try:
                tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            finally:
                conn.close()
            self.assertTrue(any(row[0] == "t" for row in tables))

    def test_creates_parent_dirs(self):
        with tempfile.TemporaryDirectory() as d:
            db_path = Path(d) / "source.sqlite3"
            _make_sqlite(db_path)
            dest = Path(d) / "nested" / "dir" / "backup.sqlite3"
            with patch("preferences.backup.get_db_path", return_value=db_path):
                create_backup(dest)
            self.assertTrue(dest.exists())

    def test_failed_backup_leaves_no_file_and_keeps_the_old_one(self):
        with tempfile.TemporaryDirectory() as d:
            db_path = Path(d) / "source.sqlite3"
            db_path.write_bytes(b"this is not a database" * 100)
            fresh, existing = Path(d) / "fresh.sqlite3", Path(d) / "existing.sqlite3"
            existing.write_bytes(b"old backup")
            with patch("preferences.backup.get_db_path", return_value=db_path):
                for dest in (fresh, existing):
                    with self.assertRaises(sqlite3.DatabaseError):
                        create_backup(dest)
            self.assertFalse(fresh.exists())
            self.assertEqual(existing.read_bytes(), b"old backup")
            self.assertEqual(list(Path(d).glob("*.partial")), [])


class FragmentationInfoTest(TestCase):
    def test_returns_expected_keys(self):
        info = fragmentation_info()
        for key in ("page_count", "freelist_count", "page_size", "total_bytes", "free_bytes", "fragmentation_pct"):
            self.assertIn(key, info)

    def test_values_are_numeric(self):
        info = fragmentation_info()
        self.assertIsInstance(info["page_count"], int)
        self.assertIsInstance(info["page_size"], int)
        self.assertIsInstance(info["fragmentation_pct"], float)

    def test_total_bytes_equals_page_count_times_page_size(self):
        info = fragmentation_info()
        self.assertEqual(info["total_bytes"], info["page_count"] * info["page_size"])


class ShouldVacuumTest(TestCase):
    def test_below_threshold_returns_false(self):
        info = {
            "page_count": 1000, "freelist_count": 5, "page_size": 4096,
            "total_bytes": 4096000, "free_bytes": 20480, "fragmentation_pct": 0.5,
        }
        with patch("preferences.backup.fragmentation_info", return_value=info):
            run, _ = should_vacuum(min_free_mb=50.0, min_pct=10.0)
        self.assertFalse(run)

    def test_above_both_thresholds_returns_true(self):
        info = {
            "page_count": 1000, "freelist_count": 200, "page_size": 4096,
            "total_bytes": 4096000, "free_bytes": 819200, "fragmentation_pct": 20.0,
        }
        with patch("preferences.backup.fragmentation_info", return_value=info):
            run, _ = should_vacuum(min_free_mb=0.5, min_pct=10.0)
        self.assertTrue(run)

    def test_returns_info_dict(self):
        info = fragmentation_info()
        _, returned_info = should_vacuum()
        self.assertIn("page_count", returned_info)


class DoDailyBackupTest(TestCase):
    def test_skips_if_auto_disabled(self):
        from preferences.models import UserPreference
        UserPreference.objects.update_or_create(key="backup_auto_enabled", defaults={"value": "false"})
        result = do_daily_backup()
        self.assertIsNone(result)

    def test_skips_if_today_backup_exists(self):
        with tempfile.TemporaryDirectory() as d:
            backup_dir = Path(d)
            today = date.today().isoformat()
            existing = backup_dir / f"{AUTO_ROTATE_PREFIX}gcforge_backup_{today}.sqlite3"
            existing.touch()
            with (
                patch("preferences.backup.get_backup_dir", return_value=backup_dir),
                patch("preferences.models.UserPreference.get", return_value=True),
            ):
                result = do_daily_backup()
            self.assertEqual(result, existing)

    def test_creates_backup_when_absent(self):
        with tempfile.TemporaryDirectory() as d:
            backup_dir = Path(d)
            db_path = Path(d) / "source.sqlite3"
            _make_sqlite(db_path)

            def fake_pref_get(key, default=None):
                if key == "backup_auto_enabled":
                    return True
                return default

            with (
                patch("preferences.backup.get_backup_dir", return_value=backup_dir),
                patch("preferences.backup.get_db_path", return_value=db_path),
                patch("preferences.backup.get_rotate_count", return_value=5),
                patch("preferences.models.UserPreference.get", side_effect=fake_pref_get),
            ):
                result = do_daily_backup()
            self.assertIsNotNone(result)
            self.assertTrue(result.exists())
            today = date.today().isoformat()
            self.assertIn(today, result.name)


class StartupMaintenanceTest(TestCase):
    def test_failed_backup_is_logged_and_vacuum_still_checked(self):
        with (
            patch("preferences.backup.do_daily_backup", side_effect=OSError("disk full")),
            patch("preferences.backup.should_vacuum", return_value=(True, {})),
            patch("preferences.backup.do_vacuum") as vacuum,
            self.assertLogs("geocaches.backup", level="ERROR") as logs,
        ):
            run_startup_maintenance()
        self.assertIn("disk full", logs.output[0])
        vacuum.assert_called_once()

    def test_pre_migration_backup_includes_the_wal(self):
        import gcforge_launcher

        with tempfile.TemporaryDirectory() as d:
            db_path = Path(d) / "db.sqlite3"
            conn = sqlite3.connect(db_path)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("CREATE TABLE t (x)")
            conn.execute("INSERT INTO t VALUES (1)")
            conn.commit()
            try:
                backup = gcforge_launcher._backup_database(db_path, Path(d) / "backups")
            finally:
                conn.close()
            check = sqlite3.connect(backup)
            self.assertEqual(check.execute("SELECT x FROM t").fetchall(), [(1,)])
            check.close()

    def test_packaged_launcher_starts_maintenance(self):
        """The launcher's argv has no "runserver", so AppConfig.ready() never fires it."""
        import gcforge_launcher

        with tempfile.TemporaryDirectory() as d, patch.dict("os.environ", {"GCFORGE_PORT": "1"}), \
                patch("pathlib.Path.home", return_value=Path(d)), \
                patch("gcforge.bootstrap_picker.maybe_pick_profile", return_value=True), \
                patch.object(gcforge_launcher, "_pending_migrations", return_value=[]), \
                patch.object(gcforge_launcher, "_run_server"), \
                patch.object(gcforge_launcher, "_wait_for_server", return_value=True), \
                patch("builtins.print"), \
                patch("preferences.backup.start_startup_maintenance") as start:
            gcforge_launcher.main()
        start.assert_called_once()


class RestoreTest(TestCase):
    """Restores into a temp file standing in for the live database."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.live = self._db("live.sqlite3", "live")
        self.backup = self._db("backup.sqlite3", "backup")
        for target, kwargs in (
            ("preferences.backup.get_db_path", {"return_value": self.live}),
            ("preferences.backup._migrate_restored_database", {}),
            ("django.db.connections.close_all", {}),
            ("geocaches.tasks.active_tasks", {"return_value": []}),
        ):
            p = patch(target, **kwargs)
            setattr(self, target.rsplit(".", 1)[1], p.start())
            self.addCleanup(p.stop)
        settings = override_settings(BACKUP_DIR=self.dir / "backups")
        settings.enable()
        self.addCleanup(settings.disable)

    def _db(self, name, marker):
        path = self.dir / name
        conn = sqlite3.connect(path)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE django_migrations (id)")
        conn.execute("CREATE TABLE geocaches_geocache (name)")
        conn.execute("INSERT INTO geocaches_geocache VALUES (?)", (marker,))
        conn.commit()
        conn.close()
        return path

    def _live_marker(self):
        conn = sqlite3.connect(self.live)
        try:
            return conn.execute("SELECT name FROM geocaches_geocache").fetchone()[0]
        finally:
            conn.close()

    def test_restores_while_another_connection_is_open(self):
        other = sqlite3.connect(self.live)
        other.execute("SELECT * FROM geocaches_geocache").fetchall()
        try:
            restore_from_path(self.backup)
        finally:
            other.close()
        self.assertEqual(self._live_marker(), "backup")
        self._migrate_restored_database.assert_called_once()

    def test_rejects_files_that_are_not_a_gcforge_database(self):
        text = self.dir / "notes.sqlite3"
        text.write_text("hello " * 500, encoding="utf-8")
        foreign = self.dir / "foreign.sqlite3"
        _make_sqlite(foreign)
        for path in (text, foreign):
            with self.subTest(path.name), self.assertRaises(RestoreError):
                restore_from_path(path)
        self.assertEqual(self._live_marker(), "live")

    def test_refused_while_tasks_run(self):
        with patch("geocaches.tasks.active_tasks", return_value=[{"id": "x"}]), self.assertRaises(RestoreError):
            restore_from_path(self.backup)
        self.assertEqual(self._live_marker(), "live")

    def test_gives_up_on_a_locked_database(self):
        other = sqlite3.connect(self.live, isolation_level=None)
        other.execute("BEGIN IMMEDIATE")
        try:
            with patch("preferences.backup.RESTORE_LOCK_TIMEOUT_S", 0), self.assertRaises(RestoreError):
                restore_from_path(self.backup)
        finally:
            other.close()
        self.assertEqual(self._live_marker(), "live")

    def test_previous_database_comes_back_if_migrating_fails(self):
        self._migrate_restored_database.side_effect = RuntimeError("boom")
        with self.assertLogs("geocaches.backup", level="ERROR"), self.assertRaises(RestoreError):
            restore_from_path(self.backup)
        self.assertEqual(self._live_marker(), "live")


class BackupViewTest(TestCase):
    def test_restore_survives_the_session_missing_from_the_backup(self):
        from django.contrib.sessions.models import Session
        from django.core.files.uploadedfile import SimpleUploadedFile

        session = self.client.session
        session["x"] = 1
        session.save()
        with patch("preferences.backup.restore_from_path", side_effect=lambda p: Session.objects.all().delete()):
            response = self.client.post(
                reverse("preferences:backup_restore"),
                {"restore_file": SimpleUploadedFile("b.sqlite3", b"x")},
            )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.client.session["backup_msg"]["ok"])

    def test_manual_backup_never_overwrites(self):
        with tempfile.TemporaryDirectory() as d:
            existing = Path(d) / "mine.sqlite3"
            existing.write_bytes(b"old backup")
            self.client.post(reverse("preferences:backup_now"), {
                "manual_backup_dir": d, "manual_backup_name": "mine",
            })
            self.assertEqual(existing.read_bytes(), b"old backup")
        self.assertFalse(self.client.session["backup_msg"]["ok"])
