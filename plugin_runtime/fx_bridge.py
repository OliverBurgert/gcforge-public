"""Expose ``@filter`` plugins as fx-tree conditions (docs/plugin-architecture.md §2a).

Each enabled filter plugin becomes ``{"f": "plugin.<name>", "op": "match",
"v": {params}}``. Results are memoised per request (list, count and map
compile the same tree several times per page load); outside a request
nothing is memoised.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Iterable

from django.utils import timezone

from . import registry, state
from .context import FilterContext
from .schema import choices, coerce

logger = logging.getLogger(__name__)

SLOW_MS = 500

_local = threading.local()


def begin_request(**_kw) -> None:
    _local.memo = {}


def end_request(**_kw) -> None:
    _local.memo = None


def _memo() -> dict | None:
    return getattr(_local, "memo", None)


def _to_q(result):
    from django.db.models import Q

    if isinstance(result, Q):
        return result
    if result is None:
        return Q(pk__in=[])
    if isinstance(result, (str, bytes)) or not isinstance(result, Iterable):
        raise TypeError(f"@filter must return a Q or an iterable of cache codes, got {type(result).__name__}")
    items = list(result)
    if all(isinstance(i, int) and not isinstance(i, bool) for i in items):
        return Q(pk__in=items)
    codes = [str(i) for i in items if i]
    return Q(gc_code__in=codes) | Q(oc_code__in=codes) | Q(al_code__in=codes)


def _make_compiler(entry: registry.PluginEntry):
    def compile_plugin(v):
        from django.db.models import Q

        from geocaches.filtering.filter_expr import PLUGIN_FIELD_PREFIX, mark_unavailable

        if not state.is_enabled(entry):
            mark_unavailable(PLUGIN_FIELD_PREFIX + entry.name)
            return Q(pk__in=[])
        params, _errors = coerce(entry.params, v if isinstance(v, dict) else {})
        memo = _memo()
        key = (entry.name, json.dumps(params, sort_keys=True, default=str))
        if memo is not None and key in memo:
            q, ok = memo[key]
            if not ok:
                mark_unavailable(PLUGIN_FIELD_PREFIX + entry.name)
            return q
        ok = True
        t0 = time.monotonic()
        try:
            q = _to_q(entry.fn(params, FilterContext(entry)))
            entry.last_error = ""
        except Exception as exc:
            logger.exception("Filter plugin %s failed", entry.name)
            entry.last_error = f"{type(exc).__name__}: {exc}"
            q = Q(pk__in=[])
            ok = False
            mark_unavailable(PLUGIN_FIELD_PREFIX + entry.name)
        ms = (time.monotonic() - t0) * 1000
        entry.last_duration_ms = ms
        entry.last_run = timezone.now()
        if ms > SLOW_MS:
            logger.warning("Filter plugin %s took %.0f ms (budget %d ms)", entry.name, ms, SLOW_MS)
        if memo is not None:
            memo[key] = (q, ok)
        return q

    return compile_plugin


def _summary(entry: registry.PluginEntry, v) -> str:
    params, _errors = coerce(entry.params, v if isinstance(v, dict) else {})
    parts = []
    for p in entry.params:
        val = params.get(p["name"])
        label = str(p.get("label") or p["name"])
        if p.get("type") == "bool":
            if val:
                parts.append(label)
            continue
        if p.get("type") == "choice":
            val = dict((str(k), lbl) for k, lbl in choices(p)).get(str(val), val)
        if val is not None and val != "":
            parts.append(f"{label}: {val}")
    return ", ".join(str(x) for x in parts)


def _make_label(entry: registry.PluginEntry):
    def label(v) -> str:
        text = str(entry.display)
        summary = _summary(entry, v)
        if summary:
            text = f"{text} ({summary})"
        if not state.is_enabled(entry):
            text += " — disabled"
        elif entry.last_error:
            text += " — error"
        return text

    return label


def _meta(entry: registry.PluginEntry) -> dict:
    return {
        "name": entry.name,
        "display": entry.display,
        "description": entry.description,
        "params": entry.params,
        "origin": entry.origin,
        "available": lambda: state.is_enabled(entry),
    }


def sync() -> None:
    """(Re)register every filter plugin with the fx compiler."""
    from geocaches.filtering import filter_expr as fx

    conditions = {}
    for entry in registry.list_by_shape("filter"):
        conditions[fx.PLUGIN_FIELD_PREFIX + entry.name] = {
            "compile": _make_compiler(entry),
            "label": _make_label(entry),
            "meta": _meta(entry),
        }
    fx.set_plugin_conditions(conditions)
