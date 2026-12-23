"""
Database backup / restore utilities.

Uses SQLite's built-in backup API for safe hot backups — no lock contention
with a running Django server.  Restore uses the same API in the other direction.
"""
import logging
import os
import sqlite3
import threading
import time
from datetime import date, datetime
from pathlib import Path

from django.utils.translation import gettext as _

_log = logging.getLogger("geocaches.backup")

RESTORE_LOCK_TIMEOUT_S = 15


def get_db_path() -> Path:
    from django.conf import settings
    return Path(settings.DATABASES["default"]["NAME"])


def get_backup_dir() -> Path:
    from django.conf import settings
    from preferences.models import UserPreference
    custom = UserPreference.get("backup_dir", "")
    if custom:
        p = Path(custom)
        p.mkdir(parents=True, exist_ok=True)
        return p
    return Path(settings.BACKUP_DIR)


def get_rotate_count() -> int:
    from django.conf import settings
    from preferences.models import UserPreference
    try:
        return int(UserPreference.get("backup_rotate_count", settings.BACKUP_ROTATE_COUNT))
    except (ValueError, TypeError):
        return settings.BACKUP_ROTATE_COUNT


def create_backup(dest_path: Path) -> None:
    """Hot backup using SQLite's built-in backup API.

    Written to a ``.partial`` file and renamed once complete, so an aborted
    backup never looks like a finished one (or replaces an older good one).
    """
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    partial = dest_path.with_name(dest_path.name + ".partial")
    partial.unlink(missing_ok=True)
    try:
        src = sqlite3.connect(str(get_db_path()))
        try:
            dst = sqlite3.connect(str(partial))
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        os.replace(partial, dest_path)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise


AUTO_ROTATE_PREFIX = "auto_rotate_"


def is_auto_rotate(filename: str) -> bool:
    return Path(filename).name.startswith(AUTO_ROTATE_PREFIX)


def list_backups(backup_dir: Path) -> list:
    """Return all *.sqlite3 files in the backup directory, newest first."""
    if not backup_dir.exists():
        return []
    files = sorted(
        backup_dir.glob("*.sqlite3"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    result = []
    for f in files:
        st = f.stat()
        result.append({
            "path":        f,
            "name":        f.name,
            "size":        st.st_size,
            "mtime":       datetime.fromtimestamp(st.st_mtime),
            "auto_rotate": is_auto_rotate(f.name),
        })
    return result


def do_daily_backup() -> Path | None:
    """Create today's auto-backup if not already done. Rotate old auto backups."""
    from preferences.models import UserPreference
    if not UserPreference.get("backup_auto_enabled", True):
        return None

    backup_dir = get_backup_dir()
    backup_dir.mkdir(parents=True, exist_ok=True)

    today = date.today().isoformat()
    dest = backup_dir / f"{AUTO_ROTATE_PREFIX}gcforge_backup_{today}.sqlite3"
    if dest.exists():
        return dest

    _log.info("--- Auto backup start: %s", dest)
    create_backup(dest)
    size_mb = dest.stat().st_size / 1024 / 1024
    _log.info("--- Auto backup done: %s (%.1f MB)", dest.name, size_mb)
    _rotate(backup_dir, get_rotate_count())
    return dest


def run_startup_maintenance() -> None:
    """Daily backup, then a vacuum if the database is fragmented enough."""
    try:
        do_daily_backup()
    except Exception:
        _log.exception("Automatic backup failed")
    try:
        run, info = should_vacuum()
        if run:
            do_vacuum(reason="auto")
        else:
            _log.info(
                "Vacuum skipped: %.1f MB free (%.0f%%) — below threshold",
                info["free_bytes"] / 1024 / 1024,
                info["fragmentation_pct"],
            )
    except Exception:
        _log.exception("Automatic vacuum failed")


def start_startup_maintenance(delay_s: float = 3) -> threading.Thread:
    """Run the maintenance in the background, once the server has settled."""
    def _run():
        from django.db import connections
        time.sleep(delay_s)
        try:
            run_startup_maintenance()
        finally:
            connections.close_all()

    thread = threading.Thread(target=_run, name="gcforge-startup-maintenance", daemon=True)
    thread.start()
    return thread


def _rotate(backup_dir: Path, keep: int) -> None:
    """Delete oldest auto-rotate backups beyond keep count. Manual backups are never touched."""
    files = sorted(
        backup_dir.glob(f"{AUTO_ROTATE_PREFIX}*.sqlite3"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old in files[keep:]:
        try:
            old.unlink()
        except OSError:
            pass


def fragmentation_info() -> dict:
    """
    Return fragmentation statistics for the live database.

    Returns a dict with:
      page_count, freelist_count, page_size,
      total_bytes, free_bytes, fragmentation_pct
    """
    # Use Django's own connection rather than sqlite3.connect(get_db_path()):
    # under the test runner the DB "path" is the in-memory URI
    # file:memorydb_default?mode=memory&cache=shared, which a raw connect on
    # Windows turns into an empty file literally named `file` in the cwd.
    from django.db import connection
    with connection.cursor() as cur:
        page_count   = cur.execute("PRAGMA page_count").fetchone()[0]
        freelist     = cur.execute("PRAGMA freelist_count").fetchone()[0]
        page_size    = cur.execute("PRAGMA page_size").fetchone()[0]

    total_bytes = page_count * page_size
    free_bytes  = freelist * page_size
    pct = (freelist / page_count * 100) if page_count else 0.0
    return {
        "page_count":        page_count,
        "freelist_count":    freelist,
        "page_size":         page_size,
        "total_bytes":       total_bytes,
        "free_bytes":        free_bytes,
        "fragmentation_pct": pct,
    }


def do_vacuum(reason: str = "manual") -> dict:
    """
    Run VACUUM on the live database.

    Needs an exclusive lock for the full duration — other DB operations will
    queue behind it.  Atomic: safe to interrupt (original intact until rename).

    Returns a dict with before/after sizes and freed space.
    """
    from django.db import connection

    info_before = fragmentation_info()
    size_before = info_before["total_bytes"]
    free_before = info_before["free_bytes"]
    pct_before  = info_before["fragmentation_pct"]

    _log.info(
        "--- Vacuum start (%s): DB %.1f MB, %.1f MB free (%.0f%% fragmented)",
        reason,
        size_before / 1024 / 1024,
        free_before / 1024 / 1024,
        pct_before,
    )

    t0 = time.monotonic()
    connection.cursor().execute("VACUUM")
    elapsed = time.monotonic() - t0

    info_after = fragmentation_info()
    size_after = info_after["total_bytes"]
    freed      = size_before - size_after

    _log.info(
        "--- Vacuum done (%s): %.1f MB -> %.1f MB, freed %.1f MB in %.1f s",
        reason,
        size_before / 1024 / 1024,
        size_after  / 1024 / 1024,
        freed       / 1024 / 1024,
        elapsed,
    )

    return {
        "size_before": size_before,
        "size_after":  size_after,
        "freed":       freed,
        "elapsed_s":   elapsed,
    }


def should_vacuum(min_free_mb: float = 50.0, min_pct: float = 10.0) -> tuple[bool, dict]:
    """
    Return (should_run, info) based on fragmentation thresholds.

    Triggers if free space exceeds both min_free_mb AND min_pct of total.
    """
    info = fragmentation_info()
    free_mb = info["free_bytes"] / 1024 / 1024
    run = info["fragmentation_pct"] >= min_pct and free_mb >= min_free_mb
    return run, info


class RestoreError(Exception):
    """The restore was refused or rolled back; the live database is intact."""


def _check_restorable(path: Path) -> None:
    """Raise RestoreError unless *path* is an intact GCForge database."""
    try:
        conn = sqlite3.connect(str(path))
        try:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if not {"django_migrations", "geocaches_geocache"} <= tables:
                raise RestoreError(_("This file is not a GCForge database."))
            if conn.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
                raise RestoreError(_("This backup file is damaged."))
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        raise RestoreError(_("This file is not a GCForge database.")) from exc


def _overwrite_live_database(source: Path) -> None:
    """Copy *source* over the live database in a single SQLite transaction.

    Unlike swapping the file, this works while other threads hold connections
    (Windows refuses to replace an open file) and is rolled back on failure.
    """
    deadline = time.monotonic() + RESTORE_LOCK_TIMEOUT_S

    def _give_up(status, remaining, total):
        # Connection.backup() retries a locked destination forever otherwise.
        if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) and time.monotonic() > deadline:
            raise RestoreError(_("The database is busy. Wait for running tasks to finish and try again."))

    src = sqlite3.connect(str(source))
    try:
        dst = sqlite3.connect(str(get_db_path()), timeout=1)
        try:
            src.backup(dst, progress=_give_up)
        finally:
            dst.close()
    finally:
        src.close()


def _migrate_restored_database() -> None:
    """Bring a backup made by an older version up to the current schema."""
    from django.core.management import call_command
    call_command("migrate", interactive=False, verbosity=0)


def restore_from_path(backup_path: Path) -> None:
    """
    Replace the live database's content with a backup file.

    Raises RestoreError without touching anything if the file is unusable or
    background tasks are running. A safety backup is taken first; if the
    restored database cannot be migrated, that backup is put back.
    """
    from django.db import connections
    from django.conf import settings
    from geocaches.db_lock import db_write
    from geocaches.tasks import active_tasks

    _check_restorable(backup_path)
    if active_tasks():
        raise RestoreError(_("Background tasks are still running. Wait for them to finish or cancel them first."))

    backup_dir = Path(settings.BACKUP_DIR)
    backup_dir.mkdir(parents=True, exist_ok=True)

    with db_write():
        # Safety backup of current state
        ts = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        safety = backup_dir / f"gcforge_backup_pre_restore_{ts}.sqlite3"
        _log.info("--- Restore start: from %s — creating safety backup %s", backup_path.name, safety.name)
        create_backup(safety)

        connections.close_all()
        _overwrite_live_database(backup_path)
        try:
            _migrate_restored_database()
        except Exception as exc:
            _log.exception("Migrating the restored database failed — putting the previous one back")
            connections.close_all()
            _overwrite_live_database(safety)
            raise RestoreError(
                _("The backup could not be updated to this version. Your previous database is back in place.")
            ) from exc
    _log.info("--- Restore done: database replaced with %s", backup_path.name)

    # The copy above bypasses the ORM entirely, so none of the
    # process-level caches saw it happen — drop them all so the next request
    # rebuilds from the restored database instead of serving stale state.
    from preferences.models import UserPreference
    from preferences.context_processors import invalidate_connected_platforms_cache
    from geocaches.runtime_cache import (
        invalidate_filter_dialog_options, invalidate_my_usernames_cache, invalidate_platform_availability,
    )
    UserPreference.invalidate_cache()
    invalidate_platform_availability()
    invalidate_filter_dialog_options()
    invalidate_connected_platforms_cache()
    invalidate_my_usernames_cache()
