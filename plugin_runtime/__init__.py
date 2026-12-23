"""GCForge plugin runtime — the public API for plugin authors.

    from plugin_runtime import tool, filter

See docs/plugin-architecture.md. Plugins talk to GCForge only through the
``ctx`` argument (``PluginContext`` / ``FilterContext``); importing anything
else from GCForge is unsupported.
"""
from .decorators import (
    SUPPORTED_API_VERSIONS,
    bulk_action,
    cache_action,
    export_format,
    filter,
    importer,
    tool,
)
from .registry import PluginRegistrationError

__all__ = [
    "SUPPORTED_API_VERSIONS",
    "PluginRegistrationError",
    "bulk_action",
    "cache_action",
    "export_format",
    "filter",
    "importer",
    "tool",
]
