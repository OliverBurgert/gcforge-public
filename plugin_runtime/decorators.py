"""Plugin decorators (docs/plugin-architecture.md §2).

Each decorator validates its metadata and registers the function; the
function itself is returned unchanged so plugin modules can still call it.
"""
from __future__ import annotations

import re

from . import registry
from .schema import validate_schema

SUPPORTED_API_VERSIONS = {1}

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")

# Shapes that may run in the background (async_run=True).
_ASYNC_SHAPES = {"tool", "cache_action", "bulk_action", "importer"}

# Extra keyword arguments per shape, with defaults.
_SHAPE_OPTIONS = {
    "export_format": {"filename": None, "content_type": "application/octet-stream"},
    "importer": {"accept": "", "sources": ("file",)},
}
_IMPORT_SOURCES = {"file", "url", "text"}


def _make(shape: str):
    def decorator(
        *,
        name: str,
        display=None,
        description="",
        params=None,
        async_run: bool = False,
        api_version: int = 1,
        cache_types=None,
        **options,
    ):
        where = f"@{shape}(name={name!r})"
        if not name or not _NAME_RE.match(name):
            raise registry.PluginRegistrationError(
                f"@{shape}: name must be a lowercase slug (a-z, 0-9, '-', '_'), got {name!r}"
            )
        if api_version not in SUPPORTED_API_VERSIONS:
            raise registry.PluginRegistrationError(
                f"{where}: api_version {api_version} is not supported "
                f"(supported: {sorted(SUPPORTED_API_VERSIONS)})"
            )
        if async_run and shape not in _ASYNC_SHAPES:
            raise registry.PluginRegistrationError(f"{where}: this plugin type always runs synchronously")

        allowed = _SHAPE_OPTIONS.get(shape, {})
        unknown = set(options) - set(allowed)
        if unknown:
            raise registry.PluginRegistrationError(f"{where}: unknown option(s) {sorted(unknown)}")
        opts = dict(allowed, **options)
        if shape == "export_format" and not opts["filename"]:
            raise registry.PluginRegistrationError(f"{where}: needs filename=, e.g. 'caches.csv'")
        if shape == "importer":
            sources = tuple(opts["sources"])
            if not sources or set(sources) - _IMPORT_SOURCES:
                raise registry.PluginRegistrationError(
                    f"{where}: sources must be a non-empty subset of {sorted(_IMPORT_SOURCES)}"
                )
            opts["sources"] = sources

        schema = list(params or [])
        validate_schema(schema, where=where)

        def wrap(fn):
            registry.register(registry.PluginEntry(
                fn=fn,
                shape=shape,
                name=name,
                display=display or name,
                description=description,
                params=schema,
                async_run=async_run,
                api_version=api_version,
                cache_types=list(cache_types) if cache_types else None,
                module=fn.__module__,
                origin=registry.current_origin(),
                options=opts,
            ))
            return fn

        return wrap

    decorator.__name__ = shape
    decorator.__doc__ = f"Register the decorated function as a @{shape} plugin."
    return decorator


tool = _make("tool")
filter = _make("filter")  # the public name the docs use; shadows the builtin in this module only
cache_action = _make("cache_action")
bulk_action = _make("bulk_action")
export_format = _make("export_format")
importer = _make("importer")
