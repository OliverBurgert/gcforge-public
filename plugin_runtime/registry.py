"""Process-wide plugin registry (docs/plugin-architecture.md §5).

Stdlib-only: the decorators register into this module while the loader
imports plugin files, before any request is served.
"""
from __future__ import annotations

import contextlib
import threading
from dataclasses import dataclass
from typing import Any, Callable, Literal

SHAPES = ("tool", "filter", "cache_action", "bulk_action", "export_format", "importer")


Origin = Literal["bundled", "user"]


class PluginRegistrationError(ValueError):
    """Raised at decoration time for invalid metadata or a duplicate name."""


@dataclass
class PluginEntry:
    fn: Callable
    shape: str
    name: str
    display: Any
    description: Any
    params: list[dict]
    async_run: bool
    api_version: int
    cache_types: list[str] | None
    module: str
    origin: Origin
    overrides: "PluginEntry | None" = None
    # Shape-specific options: export_format → filename, content_type;
    # importer → accept, sources.
    options: dict | None = None
    # Runtime bookkeeping, shown on the admin page.
    last_run: Any = None
    last_duration_ms: float | None = None
    last_error: str = ""

    @property
    def key(self) -> str:
        return f"{self.shape}:{self.name}"


@dataclass
class DiscoveryError:
    origin: Origin
    module: str
    path: str
    message: str
    traceback: str = ""
    missing_module: str = ""


@dataclass
class _LoadState:
    origin: Origin = "user"
    module: str = ""


_lock = threading.Lock()
_registry: dict[tuple[str, str], PluginEntry] = {}
_errors: list[DiscoveryError] = []
_load_state = threading.local()


def _state() -> _LoadState:
    st = getattr(_load_state, "value", None)
    if st is None:
        st = _LoadState()
        _load_state.value = st
    return st


@contextlib.contextmanager
def loading(origin: Origin, module: str):
    """Tag registrations made while importing ``module`` with its origin."""
    prev = getattr(_load_state, "value", None)
    _load_state.value = _LoadState(origin=origin, module=module)
    try:
        yield
    finally:
        _load_state.value = prev


def current_origin() -> Origin:
    return _state().origin


def register(entry: PluginEntry) -> PluginEntry:
    key = (entry.shape, entry.name)
    with _lock:
        existing = _registry.get(key)
        if existing is not None:
            if existing.origin == "bundled" and entry.origin == "user":
                entry.overrides = existing
            else:
                raise PluginRegistrationError(
                    f"Duplicate {entry.shape} plugin {entry.name!r} "
                    f"(already defined in {existing.module})"
                )
        _registry[key] = entry
    return entry


def add_error(error: DiscoveryError) -> None:
    with _lock:
        _errors.append(error)


def get(shape: str, name: str) -> PluginEntry | None:
    return _registry.get((shape, name))


def list_by_shape(shape: str) -> list[PluginEntry]:
    return sorted(
        (e for e in _registry.values() if e.shape == shape),
        key=lambda e: str(e.display).lower(),
    )


def applies_to(entry: PluginEntry, cache: dict) -> bool:
    """Whether a ``@cache_action`` is offered for ``cache`` (its ``cache_types``)."""
    return not entry.cache_types or cache.get("cache_type") in entry.cache_types


def list_for_cache(cache: dict) -> list[PluginEntry]:
    return [e for e in list_by_shape("cache_action") if applies_to(e, cache)]


def all_entries() -> list[PluginEntry]:
    return sorted(_registry.values(), key=lambda e: (SHAPES.index(e.shape), str(e.display).lower()))


def errors() -> list[DiscoveryError]:
    return list(_errors)


def overridden_entries() -> list[PluginEntry]:
    """Bundled entries replaced by a user plugin of the same name."""
    return [e.overrides for e in _registry.values() if e.overrides is not None]


def snapshot() -> tuple[dict, list]:
    with _lock:
        return dict(_registry), list(_errors)


def restore(state: tuple[dict, list]) -> None:
    reg, errs = state
    with _lock:
        _registry.clear()
        _registry.update(reg)
        _errors.clear()
        _errors.extend(errs)


def clear() -> None:
    with _lock:
        _registry.clear()
        _errors.clear()
