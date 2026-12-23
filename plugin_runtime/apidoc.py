"""Plugin API reference, built from the runtime's own docstrings and
signatures so it can't drift from the code (shown at /plugins/api/)."""
from __future__ import annotations

import inspect

from . import context, decorators, schema


def _members(cls, names=None) -> list[dict]:
    out = []
    for name, member in inspect.getmembers(cls):
        if name.startswith("_") or (names and name not in names):
            continue
        static = inspect.getattr_static(cls, name)
        if isinstance(static, property):
            sig, doc = "", inspect.getdoc(static.fget)
        elif callable(member):
            try:
                sig = str(inspect.signature(member)).replace("(self, ", "(").replace("(self)", "()")
            except (TypeError, ValueError):
                sig = "(…)"
            doc = inspect.getdoc(member)
        else:
            continue
        out.append({"name": name, "signature": sig, "doc": doc or ""})
    return out


def sections() -> list[dict]:
    ctx_members = _members(context.PluginContext)
    return [
        {
            "title": "Decorators",
            "doc": (
                "Common keyword arguments: name (slug), display, description, params (see Parameters), "
                "async_run (tool, cache_action, bulk_action, importer), api_version, cache_types (cache_action). "
                "export_format also takes filename= and content_type=; importer takes accept= and "
                "sources= (any of 'file', 'url', 'text'). Function signatures: tool(params, ctx), "
                "filter(params, ctx) -> codes or Q, cache_action(cache, params, ctx), "
                "bulk_action(codes, params, ctx), export_format(codes, params, ctx) -> bytes/str/Path, "
                "importer(source, params, ctx)."
            ),
            "members": [{"name": n, "signature": "(*, name, …)", "doc": ""} for n in
                        ("tool", "filter", "cache_action", "bulk_action", "export_format", "importer")],
            "extra": f"Supported api_version values: {sorted(decorators.SUPPORTED_API_VERSIONS)}.",
        },
        {
            "title": "Parameters",
            "doc": inspect.getdoc(schema) or "",
            "members": [],
            "extra": f"Types: {', '.join(schema.TYPES)}.",
        },
        {
            "title": "PluginContext (ctx)",
            "doc": inspect.getdoc(context.PluginContext) or "",
            "members": ctx_members,
            "extra": (
                "Attributes: plugin_name, api_version, is_async, cancel_event, geo, plugin_data, state, http. "
                f"Fields changeable with update_cache / CacheIterable.update: {', '.join(context.UPDATABLE_FIELDS)}. "
                f"Fields accepted by import_cache: {', '.join(context.IMPORT_FIELDS)}."
            ),
        },
        {
            "title": "Cache dicts and filters",
            "doc": (
                "Default fields: " + ", ".join(context.DEFAULT_FIELDS)
                + ". Extra fields (via only(...) or get_cache): " + ", ".join(context.RELATED_FIELDS)
                + ". Filter keys: found, dnf, user_flag, is_al_parent, is_alc, has_gc_code, has_oc_code, "
                "type/cache_type, status, size, country, state, county, name, owner, placed_by, owner_gc_id, "
                "adventure_id, codes, has_plugin_data, fx (filter tree). List values mean “any of”."
            ),
            "members": _members(context.CacheIterable),
            "extra": "",
        },
        {"title": "ctx.geo", "doc": inspect.getdoc(context.GeoHelpers) or "",
         "members": _members(context.GeoHelpers), "extra": ""},
        {"title": "ctx.plugin_data", "doc": inspect.getdoc(context.PluginDataAccessor) or "",
         "members": _members(context.PluginDataAccessor), "extra": ""},
        {"title": "ctx.state", "doc": inspect.getdoc(context.StateKV) or "",
         "members": _members(context.StateKV), "extra": ""},
        {"title": "ctx.http", "doc": inspect.getdoc(context.ThrottledHTTPClient) or "",
         "members": _members(context.ThrottledHTTPClient, {"get", "post", "request"}), "extra": ""},
        {"title": "FilterContext (filters)", "doc": inspect.getdoc(context.FilterContext) or "",
         "members": _members(context.FilterContext), "extra": ""},
    ]
