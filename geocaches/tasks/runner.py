import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum


class TaskState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class TaskInfo:
    id: str
    name: str
    state: TaskState = TaskState.PENDING
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    started_at: datetime | None = None
    completed_at: datetime | None = None
    total: int = 0
    completed: int = 0
    phase: str = ""
    error: str = ""
    result: dict | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)
    working: bool = False  # the function is executing, possibly still after a cancel

    @property
    def progress_pct(self) -> int:
        return int(self.completed / self.total * 100) if self.total else 0

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "state": self.state.value,
            "created_at": self.created_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "total": self.total,
            "completed": self.completed,
            "progress_pct": self.progress_pct,
            "phase": self.phase,
            "error": self.error,
            "result": self.result,
        }


_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="gcforge-task")
_registry: dict[str, TaskInfo] = {}
_lock = threading.Lock()


def submit_task(name: str, fn, *args, **kwargs) -> str:
    """Submit a task for background execution. Returns task ID."""
    return _submit(_executor.submit, name, fn, args, kwargs)


def submit_task_in_own_thread(name: str, fn, *args, **kwargs) -> str:
    """Like submit_task(), for tasks that mostly wait (Pocket Query generation
    takes up to hours) and would block one of the two workers meanwhile."""
    def start(wrapper):
        threading.Thread(target=wrapper, name="gcforge-long-task", daemon=True).start()

    return _submit(start, name, fn, args, kwargs)


def _submit(start, name, fn, args, kwargs) -> str:
    # Keep the in-memory registry bounded — a desktop session can run for days.
    cleanup_old_tasks()
    task_id = uuid.uuid4().hex[:12]
    info = TaskInfo(id=task_id, name=name)

    with _lock:
        _registry[task_id] = info

    def _wrapper(manage_connections=True):
        with _lock:
            if info.state == TaskState.CANCELLED:
                return  # cancelled while it was waiting for a worker
            info.working = True
            info.state = TaskState.RUNNING
            info.started_at = datetime.now(timezone.utc)
        try:
            if manage_connections:
                # Fresh executor thread: drop any stale per-thread connection so
                # this task opens its own. Skipped when running inline (sync
                # mode) — there we deliberately reuse the caller's connection.
                from django.db import close_old_connections
                close_old_connections()
            result = fn(*args, task_info=info, **kwargs)
            with _lock:
                # fn() can return normally even after cancel_task() fired —
                # cancellation is cooperative, so a task may finish (fully or
                # with whatever partial data it gathered) just after the flag
                # was set. Keep the CANCELLED state as the honest record of
                # what the user asked for, but still store the result so
                # callers can show partial/complete data instead of nothing.
                info.result = result
                if info.state != TaskState.CANCELLED:
                    info.state = TaskState.COMPLETED
                if info.completed_at is None:
                    info.completed_at = datetime.now(timezone.utc)
        except Exception as exc:
            import logging
            import traceback
            logging.getLogger("geocaches.tasks").error(
                "Task %s crashed: %s", task_id, exc, exc_info=True
            )
            traceback.print_exc()
            with _lock:
                info.state = TaskState.FAILED
                info.error = str(exc)
                info.completed_at = datetime.now(timezone.utc)
        finally:
            with _lock:
                info.working = False

    # Under the test runner (settings.TASKS_RUN_SYNC) run inline in the caller's
    # thread and transaction. Real executor threads racing the shared in-memory
    # test DB otherwise raise "database table is locked" and leak across tests.
    from django.conf import settings
    if getattr(settings, "TASKS_RUN_SYNC", False):
        _wrapper(manage_connections=False)
        return task_id

    start(_wrapper)
    return task_id


def get_task(task_id: str) -> dict | None:
    with _lock:
        info = _registry.get(task_id)
        return info.to_dict() if info else None


def cancel_task(task_id: str) -> bool:
    with _lock:
        info = _registry.get(task_id)
        if info and info.state in (TaskState.PENDING, TaskState.RUNNING):
            info.cancel_event.set()
            info.state = TaskState.CANCELLED
            # _wrapper only fills this in once fn() returns, which may lag the
            # cancel request considerably (or never happen promptly if the
            # thread is blocked past its next cancel_event check). Set it now
            # so the task shows up as terminal (recent-task list, cleanup)
            # immediately instead of hanging around as "cancelled" forever.
            info.completed_at = datetime.now(timezone.utc)
            return True
    return False


def is_busy(task_id: str | None) -> bool:
    """Whether the task is running or still waiting for a free worker."""
    with _lock:
        info = _registry.get(task_id) if task_id else None
        return bool(info and info.state in (TaskState.PENDING, TaskState.RUNNING))


def list_tasks() -> list[dict]:
    with _lock:
        return [info.to_dict() for info in _registry.values()]


def active_tasks() -> list[dict]:
    """TaskInfos that may still write to the database, as dicts.

    Besides PENDING and RUNNING ones that includes cancelled tasks whose
    function has not returned yet.
    """
    with _lock:
        return [
            info.to_dict() for info in _registry.values()
            if info.working or info.state in (TaskState.PENDING, TaskState.RUNNING)
        ]


def cleanup_old_tasks(max_age_hours: int = 24):
    """Remove completed/failed tasks older than max_age_hours."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
    with _lock:
        to_remove = [
            tid for tid, info in _registry.items()
            if info.completed_at and info.completed_at < cutoff
        ]
        for tid in to_remove:
            del _registry[tid]
