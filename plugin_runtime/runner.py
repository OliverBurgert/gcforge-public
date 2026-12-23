"""Plugin invocation: synchronous runs and background runs through the task
runner, with error capture (docs/plugin-architecture.md §7, §10).

Call signatures per shape: ``tool(params, ctx)``, ``cache_action(cache,
params, ctx)``, ``bulk_action(codes, params, ctx)``, ``importer(source,
params, ctx)``, ``export_format(codes, params, ctx) -> bytes | str | Path``.
"""
from __future__ import annotations

import logging
import time
import traceback
from dataclasses import dataclass, field

from django.utils import timezone

from .context import PluginCancelled, PluginContext

logger = logging.getLogger(__name__)

# A synchronous run longer than this suggests the plugin should use async_run=True.
SLOW_SYNC_S = 30


@dataclass
class RunResult:
    ctx: PluginContext | None
    error: str = ""
    traceback: str = ""
    duration_ms: float = 0.0
    reports: list = field(default_factory=list)
    messages: list = field(default_factory=list)
    value: object = None          # export_format return value
    cancelled: bool = False
    finished_at: object = None

    @property
    def only_filter(self):
        """The single FilterReport when that's the run's only output, else None."""
        if not self.error and len(self.reports) == 1 and self.reports[0].kind == "filter":
            return self.reports[0]
        return None

    @property
    def slow(self) -> bool:
        return self.duration_ms > SLOW_SYNC_S * 1000

    def to_dict(self) -> dict:
        from .reports import to_dict

        return {
            "error": self.error, "traceback": self.traceback, "duration_ms": self.duration_ms,
            "reports": [to_dict(r) for r in self.reports], "messages": [list(m) for m in self.messages],
            "cancelled": self.cancelled,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "RunResult":
        from datetime import datetime

        from .reports import report_from_dict

        finished = data.get("finished_at")
        return cls(
            ctx=None, error=data.get("error", ""), traceback=data.get("traceback", ""),
            duration_ms=data.get("duration_ms", 0.0),
            reports=[report_from_dict(r) for r in data.get("reports", [])],
            messages=[tuple(m) for m in data.get("messages", [])],
            cancelled=data.get("cancelled", False),
            finished_at=datetime.fromisoformat(finished) if finished else None,
        )


def _invoke(entry, args, params, ctx) -> RunResult:
    t0 = time.monotonic()
    result = RunResult(ctx=ctx)
    try:
        result.value = entry.fn(*args, params, ctx)
        entry.last_error = ""
    except PluginCancelled:
        result.cancelled = True
    except Exception as exc:
        logger.exception("Plugin %s failed", entry.name)
        result.error = f"{type(exc).__name__}: {exc}"
        result.traceback = traceback.format_exc()
        entry.last_error = result.error
    result.duration_ms = (time.monotonic() - t0) * 1000
    result.reports = list(ctx.reports)
    result.messages = list(ctx.messages)
    result.finished_at = timezone.now()
    entry.last_run = result.finished_at
    entry.last_duration_ms = result.duration_ms
    if result.slow:
        logger.warning("Plugin %s ran %.0f s synchronously; consider async_run=True",
                       entry.name, result.duration_ms / 1000)
    return result


def run_sync(entry, params: dict, *, args=(), request=None) -> RunResult:
    return _invoke(entry, args, params, PluginContext(entry, request=request))


def run_tool(entry, params: dict, *, request=None) -> RunResult:
    return run_sync(entry, params, request=request)


# --- background runs --------------------------------------------------------

def _last_report_key(entry) -> str:
    return f"_last_report:{entry.shape}"


def save_last_result(entry, result: RunResult, *, subject: str = "") -> None:
    from .models import PluginState

    data = result.to_dict()
    data["subject"] = subject
    PluginState.objects.update_or_create(
        plugin_name=entry.name, key=_last_report_key(entry), defaults={"value": data},
    )


def load_last_result(entry) -> tuple[RunResult, str] | None:
    from .models import PluginState

    row = PluginState.objects.filter(plugin_name=entry.name, key=_last_report_key(entry)).first()
    if row is None:
        return None
    return RunResult.from_dict(row.value), row.value.get("subject", "")


def start_background(entry, params: dict, *, args=(), subject: str = "") -> str:
    """Run the plugin on the task runner; returns the task id. The result is
    stored as the plugin's last result; the task's ``result["url"]`` points at it."""
    from django.urls import reverse

    from geocaches.tasks.runner import submit_task

    def _task(task_info=None):
        ctx = PluginContext(entry, task_info=task_info)
        result = _invoke(entry, args, params, ctx)
        save_last_result(entry, result, subject=subject)
        if result.error:
            raise RuntimeError(result.error)
        return {"url": reverse("plugins:result", args=[entry.shape, entry.name])}

    return submit_task(f"{entry.display}", _task)
