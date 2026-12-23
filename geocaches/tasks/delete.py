import threading
from dataclasses import dataclass
from datetime import datetime, timezone

from geocaches.tasks import submit_task_in_own_thread


@dataclass
class DeletionStatus:
    running: bool = False
    started_at: datetime | None = None
    total: int = 0
    deleted: int = 0
    phase: str = ""  # "deleting", "done", "error"
    error: str = ""

    @property
    def progress_pct(self) -> int:
        return int(self.deleted / self.total * 100) if self.total else 0


_status = DeletionStatus()
_lock = threading.Lock()

BATCH = 500


def get_status() -> dict:
    with _lock:
        return {
            "running": _status.running,
            "started_at": _status.started_at.isoformat() if _status.started_at else None,
            "total": _status.total,
            "deleted": _status.deleted,
            "progress_pct": _status.progress_pct,
            "phase": _status.phase,
            "error": _status.error,
        }


def start_deletion(pk_list: list[int]) -> bool:
    """Start batch deletion in a background thread. Returns False if already running.

    AL parents in the selection drag their stages along (the parent→stage link
    runs through the shared Adventure record, not a cascading FK).
    """
    from geocaches.services.trash import stage_pks_for_parents

    extra = stage_pks_for_parents(pk_list)
    if extra:
        pk_list = list(pk_list) + extra

    with _lock:
        if _status.running:
            return False
        _status.running = True
        _status.started_at = datetime.now(timezone.utc)
        _status.total = len(pk_list)
        _status.deleted = 0
        _status.phase = "deleting"
        _status.error = ""

    def _run(task_info=None):
        try:
            from datetime import datetime, timezone
            from geocaches.db_lock import db_write
            from geocaches.models import Geocache

            deleted_at = datetime.now(timezone.utc)
            for i in range(0, len(pk_list), BATCH):
                batch = pk_list[i:i + BATCH]
                with db_write():
                    Geocache.objects.filter(pk__in=batch).update(deleted_at=deleted_at)
                with _lock:
                    _status.deleted += len(batch)

            from geocaches.runtime_cache import invalidate_filter_dialog_options, invalidate_platform_availability
            invalidate_platform_availability()
            invalidate_filter_dialog_options()

            with _lock:
                _status.phase = "done"
        except Exception as exc:
            import logging
            logging.getLogger("geocaches.delete").error(
                "Deletion thread crashed: %s", exc, exc_info=True,
            )
            with _lock:
                _status.phase = "error"
                _status.error = str(exc)
        finally:
            with _lock:
                _status.running = False

    # Registered as a task so that a restore or profile switch waits for it.
    submit_task_in_own_thread("Delete caches", _run)
    return True
