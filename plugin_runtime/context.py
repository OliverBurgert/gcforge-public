"""PluginContext — the only API surface plugins see (docs/plugin-architecture.md §3).

Caches are handed out as plain dicts so the ``Geocache`` model can evolve
without breaking plugins. Everything here works on the active profile only.
Every write goes through the services layer and the global write lock.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from urllib.parse import urlparse

logger = logging.getLogger("plugins")


class PluginAPIError(ValueError):
    """A plugin used the API incorrectly (unknown filter key, field, …)."""


class PluginCancelled(Exception):
    """Raised by ``ctx.check_cancelled()`` once the user cancelled a background run."""


# Plugin-facing field name → model field. "code" and "elevation" are derived.
_MODEL_FIELDS = {
    "gc_code": "gc_code",
    "oc_code": "oc_code",
    "al_code": "al_code",
    "name": "name",
    "owner": "owner",
    "owner_gc_id": "owner_gc_id",
    "placed_by": "placed_by",
    "cache_type": "cache_type",
    "size": "size",
    "difficulty": "difficulty",
    "terrain": "terrain",
    "status": "status",
    "found": "found",
    "found_date": "found_date",
    "dnf": "dnf",
    "latitude": "latitude",
    "longitude": "longitude",
    "country": "country",
    "state": "state",
    "county": "county",
    "hidden_date": "hidden_date",
    "fav_points": "fav_points",
    "is_al_parent": "is_al_parent",
    "adventure_id": "adventure_id",
    "user_flag": "user_flag",
    "user_sort": "user_sort",
    "color": "color",
}
DERIVED_FIELDS = ("code", "elevation")
DEFAULT_FIELDS = tuple(_MODEL_FIELDS) + DERIVED_FIELDS
# Extra, more expensive fields: only on request (``only(...)``) or via get_cache().
RELATED_FIELDS = ("tags", "attributes", "waypoints", "stage_number", "plugin_data")

_ORDER_FIELDS = dict(_MODEL_FIELDS, code="gc_code")

# Fields a plugin may change with update_cache() / CacheIterable.update():
# the user's own annotations only. Coordinates go through set_corrected_coords().
UPDATABLE_FIELDS = {"user_flag": bool, "user_sort": int, "color": str, "elevation_user": float}

_OC_PREFIXES = ("OC", "OP", "OU", "ON", "OB", "OK", "OR")

# Fields import_cache() passes on to the import service.
IMPORT_FIELDS = (
    "owner", "placed_by", "cache_type", "size", "difficulty", "terrain", "status",
    "hidden_date", "short_description", "long_description", "hint",
    "country", "state", "county",
)


def _code_of(row: dict) -> str:
    return row.get("gc_code") or row.get("al_code") or row.get("oc_code") or ""


def _as_list(v) -> list:
    if isinstance(v, (list, tuple, set, frozenset)):
        return list(v)
    return [v]


def _codes_q(codes):
    from django.db.models import Q

    codes = [str(c) for c in _as_list(codes) if c]
    return Q(gc_code__in=codes) | Q(oc_code__in=codes) | Q(al_code__in=codes)


def _filter_q(spec: dict, plugin: str | None = None):
    """Translate a plugin filter dict into a Django ``Q``."""
    from django.db.models import Q

    from geocaches.filtering import filter_expr as fx

    q = Q()
    for key, value in (spec or {}).items():
        if key == "fx":
            tree = value if isinstance(value, fx.Group) else fx.Group.from_dict(value)
            q &= fx.compile_tree(tree)
        elif key in ("type", "cache_type"):
            q &= Q(cache_type__in=_as_list(value))
        elif key in ("status", "size", "country", "state", "county", "name", "owner", "placed_by"):
            q &= Q(**{f"{key}__in": _as_list(value)})
        elif key in ("found", "dnf", "is_al_parent", "user_flag"):
            q &= Q(**{key: bool(value)})
        elif key == "owner_gc_id":
            q &= Q(owner_gc_id__in=_as_list(value))
        elif key == "adventure_id":
            q &= Q(adventure_id=value)
        elif key == "is_alc":
            alc = ~Q(al_code="") | Q(is_al_parent=True)
            q &= alc if value else ~alc
        elif key in ("has_gc_code", "has_oc_code"):
            col = key[4:]
            q &= ~Q(**{col: ""}) if value else Q(**{col: ""})
        elif key == "codes":
            q &= _codes_q(value)
        elif key == "has_plugin_data":
            if not plugin:
                raise PluginAPIError("has_plugin_data needs a plugin context")
            has = Q(plugin_data__has_key=plugin)
            q &= has if value else ~has
        else:
            raise PluginAPIError(f"Unknown cache filter key: {key!r}")
    return q


def _coerce_updates(fields: dict) -> dict:
    out = {}
    for name, value in fields.items():
        if name not in UPDATABLE_FIELDS:
            raise PluginAPIError(
                f"Field {name!r} cannot be changed by plugins (allowed: {sorted(UPDATABLE_FIELDS)})"
            )
        typ = UPDATABLE_FIELDS[name]
        if value is None and typ in (int, float):
            out[name] = None
        elif typ is str:
            out[name] = "" if value is None else str(value)
        else:
            out[name] = typ(value)
    return out


class CacheIterable:
    """Lazy, chainable view over the active profile's caches."""

    def __init__(self, q=None, order=(), fields=None, plugin=None):
        from django.db.models import Q

        self._q = q if q is not None else Q()
        self._order = tuple(order)
        self._fields = tuple(fields) if fields else DEFAULT_FIELDS
        self._plugin = plugin

    def _clone(self, **kw) -> "CacheIterable":
        return CacheIterable(
            q=kw.get("q", self._q), order=kw.get("order", self._order),
            fields=kw.get("fields", self._fields), plugin=self._plugin,
        )

    def _qs(self):
        from geocaches.models import Geocache

        qs = Geocache.objects.filter(self._q)
        if self._order:
            qs = qs.order_by(*self._order)
        return qs

    def filter(self, filter: dict | None = None, **kwargs) -> "CacheIterable":
        """Narrow the view with more filter keys (same keys as ``ctx.caches(filter=…)``)."""
        spec = dict(filter or {})
        spec.update(kwargs)
        return self._clone(q=self._q & _filter_q(spec, self._plugin))

    def order_by(self, *fields: str) -> "CacheIterable":
        """Sort by fields; prefix with ``-`` for descending, e.g. ``order_by('-found_date')``."""
        order = []
        for f in fields:
            desc = f.startswith("-")
            base = f[1:] if desc else f
            if base not in _ORDER_FIELDS:
                raise PluginAPIError(f"Cannot order by {f!r}")
            order.append(("-" if desc else "") + _ORDER_FIELDS[base])
        return self._clone(order=order)

    def only(self, *fields: str) -> "CacheIterable":
        """Yield only these fields (faster for big scans); also unlocks the extra fields."""
        allowed = set(DEFAULT_FIELDS) | set(RELATED_FIELDS)
        unknown = [f for f in fields if f not in allowed]
        if unknown:
            raise PluginAPIError(f"Unknown cache field(s): {unknown}")
        return self._clone(fields=fields)

    def count(self) -> int:
        """Number of caches in the view."""
        return self._qs().count()

    def exists(self) -> bool:
        """Whether the view contains any cache."""
        return self._qs().exists()

    def codes(self) -> list[str]:
        """The cache codes in the view."""
        return [_code_of(r) for r in self._qs().values("gc_code", "oc_code", "al_code")]

    def group_by(self, field: str) -> dict:
        """``{value: count}`` for one field, e.g. ``group_by('country')``."""
        from django.db.models import Count

        if field not in _MODEL_FIELDS:
            raise PluginAPIError(f"Cannot group by {field!r}")
        col = _MODEL_FIELDS[field]
        rows = self._qs().order_by().values(col).annotate(n=Count("pk"))
        return {r[col]: r["n"] for r in rows}

    def update(self, **fields) -> int:
        """Bulk-change the user's annotations (``UPDATABLE_FIELDS``) on every
        cache in this view; returns the number of caches changed."""
        from geocaches.db_lock import db_write_atomic

        values = _coerce_updates(fields)
        with db_write_atomic():
            return self._qs().order_by().update(**values)

    def first(self) -> dict | None:
        """The first cache dict, or None."""
        for row in self._iter(limit=1):
            return row
        return None

    def __iter__(self):
        return self._iter()

    def _iter(self, limit=None):
        wanted = set(self._fields)
        cols = {_MODEL_FIELDS[f] for f in wanted if f in _MODEL_FIELDS}
        if "code" in wanted:
            cols |= {"gc_code", "oc_code", "al_code"}
        if "elevation" in wanted:
            cols |= {"elevation", "elevation_user"}
        if "stage_number" in wanted:
            cols.add("al_detail__stage_number")
        if "plugin_data" in wanted:
            cols.add("plugin_data")
        related = [f for f in ("tags", "attributes", "waypoints") if f in wanted]
        if related:
            cols.add("pk")
        qs = self._qs().values(*sorted(cols))
        if limit:
            qs = qs[:limit]
        rows = qs.iterator(chunk_size=2000) if not related else list(qs)
        if related:
            extra = _related_for([r["pk"] for r in rows], related)
        for r in rows:
            out = {}
            for f in self._fields:
                if f == "code":
                    out["code"] = _code_of(r)
                elif f == "elevation":
                    out["elevation"] = r["elevation_user"] if r.get("elevation_user") is not None else r.get("elevation")
                elif f == "stage_number":
                    out["stage_number"] = r["al_detail__stage_number"]
                elif f == "plugin_data":
                    out["plugin_data"] = dict((r["plugin_data"] or {}).get(self._plugin, {})) if self._plugin else {}
                elif f in _MODEL_FIELDS:
                    out[f] = r[_MODEL_FIELDS[f]]
                elif f in RELATED_FIELDS:
                    out[f] = extra[f].get(r["pk"], [])
            yield out


def _related_for(pks: list[int], fields: list[str]) -> dict:
    from geocaches.models import Geocache, Waypoint

    out = {f: {} for f in fields}
    if "tags" in fields:
        for pk, name in Geocache.tags.through.objects.filter(geocache_id__in=pks).values_list(
            "geocache_id", "tag__name",
        ):
            out["tags"].setdefault(pk, []).append(name)
    if "attributes" in fields:
        for pk, aid, aname, on in Geocache.attributes.through.objects.filter(geocache_id__in=pks).values_list(
            "geocache_id", "attribute__attribute_id", "attribute__name", "attribute__is_positive",
        ):
            out["attributes"].setdefault(pk, []).append({"id": aid, "name": aname, "positive": on})
    if "waypoints" in fields:
        for w in Waypoint.objects.filter(geocache_id__in=pks).values(
            "geocache_id", "lookup", "name", "waypoint_type", "latitude", "longitude",
        ):
            out["waypoints"].setdefault(w.pop("geocache_id"), []).append(w)
    return out


def _get_geocache(code: str):
    from geocaches.models import Geocache

    obj = Geocache.objects.filter(_codes_q([code])).first()
    if obj is None:
        raise PluginAPIError(f"No cache with code {code!r}")
    return obj


class GeoHelpers:
    """Geodesy helpers — plugins must not import ``geocaches.geo`` directly."""

    @staticmethod
    def distance_km(lat1, lon1, lat2, lon2) -> float:
        """Great-circle distance in kilometres."""
        from geocaches.geo import haversine_km
        return haversine_km(lat1, lon1, lat2, lon2)

    @staticmethod
    def bearing_deg(lat1, lon1, lat2, lon2) -> float:
        """Initial bearing in degrees (0 = north)."""
        from geocaches.geo import bearing_deg
        return bearing_deg(lat1, lon1, lat2, lon2)

    @staticmethod
    def project(lat, lon, bearing_deg, distance_m) -> tuple[float, float]:
        """The point ``distance_m`` metres away at ``bearing_deg``; returns ``(lat, lon)``."""
        r = 6371008.8
        d = distance_m / r
        b = math.radians(bearing_deg)
        p1, l1 = math.radians(lat), math.radians(lon)
        p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(b))
        l2 = l1 + math.atan2(math.sin(b) * math.sin(d) * math.cos(p1), math.cos(d) - math.sin(p1) * math.sin(p2))
        return math.degrees(p2), (math.degrees(l2) + 540) % 360 - 180

    @staticmethod
    def format_coords(lat, lon, fmt: str = "dmm") -> tuple[str, str]:
        """Format coordinates: ``fmt`` is ``dd``, ``dmm`` or ``dms``; returns ``(north, east)`` strings."""
        from geocaches.geo.coords import format_coords
        return format_coords(lat, lon, fmt)

    @staticmethod
    def parse_coords(lat: str, lon: str) -> tuple[float, float] | None:
        """Parse coordinate strings in any format GCForge accepts (DD, DMM, DMS)."""
        from geocaches.geo.coords import parse_lat_lon
        return parse_lat_lon(lat, lon)


class PluginDataAccessor:
    """``ctx.plugin_data[code]`` — this plugin's own section of a cache's
    ``plugin_data`` JSON. Reading an unknown code raises ``PluginAPIError``;
    a cache without data reads as ``{}``."""

    def __init__(self, plugin: str):
        self._plugin = plugin

    def __getitem__(self, code: str) -> dict:
        data = _get_geocache(code).plugin_data or {}
        return dict(data.get(self._plugin, {}))

    def get(self, code: str, default=None):
        """Like ``[code]`` but returns ``default`` for unknown codes or empty data."""
        try:
            return self[code] or default
        except PluginAPIError:
            return default

    def _write(self, code: str, fn) -> None:
        from geocaches.db_lock import db_write_atomic
        from geocaches.models import Geocache

        with db_write_atomic():
            obj = _get_geocache(code)
            data = dict(obj.plugin_data or {})
            new = fn(dict(data.get(self._plugin, {})))
            if new:
                data[self._plugin] = new
            else:
                data.pop(self._plugin, None)
            # .update() leaves updated_at alone: plugin data isn't a listing change.
            Geocache.objects.filter(pk=obj.pk).update(plugin_data=data or None)

    def __setitem__(self, code: str, value: dict) -> None:
        if not isinstance(value, dict):
            raise PluginAPIError("plugin_data values must be dicts")
        self._write(code, lambda _old: dict(value))

    def update(self, code: str, **values) -> None:
        """Merge ``values`` into this plugin's section for ``code``."""
        self._write(code, lambda old: {**old, **values})

    def __delitem__(self, code: str) -> None:
        self._write(code, lambda _old: {})

    def codes(self) -> list[str]:
        """Codes of all caches holding data for this plugin."""
        return CacheIterable(plugin=self._plugin).filter(has_plugin_data=True).codes()


class StateKV:
    """``ctx.state`` — a per-plugin key/value store (JSON values)."""

    def __init__(self, plugin: str):
        self._plugin = plugin

    @staticmethod
    def _check(key: str) -> None:
        if not key or key.startswith("_"):
            raise PluginAPIError("State keys must be non-empty and must not start with '_'")

    def get(self, key: str, default=None):
        """The stored value, or ``default``."""
        from .models import PluginState

        row = PluginState.objects.filter(plugin_name=self._plugin, key=key).first()
        return row.value if row else default

    def set(self, key: str, value) -> None:
        """Store a JSON-serialisable value."""
        from geocaches.db_lock import db_write

        from .models import PluginState

        self._check(key)
        with db_write():
            PluginState.objects.update_or_create(plugin_name=self._plugin, key=key, defaults={"value": value})

    def delete(self, key: str) -> None:
        """Remove a key."""
        from .models import PluginState

        self._check(key)
        PluginState.objects.filter(plugin_name=self._plugin, key=key).delete()

    def keys(self) -> list[str]:
        """All keys of this plugin."""
        from .models import PluginState

        return sorted(
            k for k in PluginState.objects.filter(plugin_name=self._plugin).values_list("key", flat=True)
            if not k.startswith("_")
        )


class ThrottledHTTPClient:
    """``ctx.http`` — a ``requests`` session that waits at least ``throttle``
    seconds between requests to the same host and honours cancellation."""

    DEFAULT_THROTTLE = 1.0

    def __init__(self, plugin: str, cancel_event: threading.Event):
        self._plugin = plugin
        self._cancel = cancel_event
        self._session = None
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def _wait(self, url: str, throttle: float) -> None:
        host = urlparse(url).netloc
        with self._lock:
            wait = self._last.get(host, 0) + throttle - time.monotonic()
        if wait > 0 and self._cancel.wait(wait):
            raise PluginCancelled()
        with self._lock:
            self._last[host] = time.monotonic()

    def request(self, method: str, url: str, *, throttle: float | None = None, **kwargs):
        """Send a request (``requests`` keyword arguments; timeout defaults to 30 s)."""
        import requests

        if self._cancel.is_set():
            raise PluginCancelled()
        if self._session is None:
            self._session = requests.Session()
            self._session.headers["User-Agent"] = f"GCForge plugin ({self._plugin})"
        self._wait(url, self.DEFAULT_THROTTLE if throttle is None else throttle)
        kwargs.setdefault("timeout", 30)
        return self._session.request(method, url, **kwargs)

    def get(self, url: str, **kwargs):
        """GET request; see ``request``."""
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs):
        """POST request; see ``request``."""
        return self.request("POST", url, **kwargs)


class _ReadContext:
    geo = GeoHelpers()
    plugin_name: str = ""

    def caches(self, *, filter: dict | None = None) -> CacheIterable:
        """A lazy ``CacheIterable`` over the active profile, optionally filtered."""
        it = CacheIterable(plugin=self.plugin_name or None)
        return it.filter(filter) if filter else it

    def get_cache(self, code: str) -> dict | None:
        """One cache by code, including tags, attributes, waypoints and your plugin_data; None if unknown."""
        fields = DEFAULT_FIELDS + RELATED_FIELDS
        return CacheIterable(fields=fields, plugin=self.plugin_name or None).filter(codes=[code]).first()

    def pref(self, key: str, default=None):
        """A GCForge preference value (e.g. ``coord_format``, ``distance_unit``)."""
        from preferences.models import UserPreference
        return UserPreference.get(key, default)


class FilterContext(_ReadContext):
    """Reduced, read-only context handed to ``@filter`` plugins (§2a)."""

    def __init__(self, entry):
        self.plugin_name = entry.name
        self.api_version = entry.api_version


class PluginContext(_ReadContext):
    def __init__(self, entry, *, request=None, task_info=None):
        self._entry = entry
        self._request = request
        self._task = task_info
        self.plugin_name = entry.name
        self.api_version = entry.api_version
        self.is_async = task_info is not None
        self.cancel_event = task_info.cancel_event if task_info is not None else threading.Event()
        self.reports: list = []
        self.messages: list[tuple[str, str]] = []
        self.plugin_data = PluginDataAccessor(entry.name)
        self.state = StateKV(entry.name)
        self._http = None

    @property
    def http(self) -> ThrottledHTTPClient:
        """Throttled HTTP client (``ctx.http.get(url)``), one per run."""
        if self._http is None:
            self._http = ThrottledHTTPClient(self.plugin_name, self.cancel_event)
        return self._http

    # --- write ----------------------------------------------------------
    def update_cache(self, code: str, **fields) -> None:
        """Change the user's own annotations on one cache (``UPDATABLE_FIELDS``)."""
        from geocaches.db_lock import db_write_atomic
        from geocaches.models import Geocache

        values = _coerce_updates(fields)
        with db_write_atomic():
            obj = _get_geocache(code)
            Geocache.objects.filter(pk=obj.pk).update(**values)

    def set_corrected_coords(self, code: str, lat: float, lon: float, *, note: str | None = None) -> bool:
        """Store corrected (solved) coordinates; returns True if they moved."""
        from geocaches.db_lock import db_write_atomic
        from geocaches.services.coords import set_corrected_coords

        with db_write_atomic():
            return set_corrected_coords(_get_geocache(code), float(lat), float(lon), note=note)

    def clear_corrected_coords(self, code: str) -> bool:
        """Remove corrected coordinates; returns True if there were any."""
        from geocaches.db_lock import db_write_atomic
        from geocaches.services.coords import clear_corrected_coords

        with db_write_atomic():
            return clear_corrected_coords(_get_geocache(code))

    def add_waypoint(self, code: str, *, lat: float, lon: float, name: str,
                     wp_type: str = "Other", note: str = "", prefix: str = "") -> None:
        """Add a user waypoint. ``wp_type``: Parking, Stage, Question, Final,
        Trailhead, Reference or Other."""
        from geocaches.db_lock import db_write_atomic
        from geocaches.models import Waypoint, WaypointType

        if wp_type not in WaypointType.values:
            raise PluginAPIError(f"Unknown waypoint type {wp_type!r} (use one of {list(WaypointType.values)})")
        with db_write_atomic():
            Waypoint.objects.create(
                geocache=_get_geocache(code), waypoint_type=wp_type, prefix=prefix[:10],
                name=name[:255], note=note, latitude=float(lat), longitude=float(lon),
                is_user_created=True,
            )

    def add_tag(self, codes, tag_name: str) -> int:
        """Tag the caches (code or list of codes); returns how many were tagged."""
        from geocaches.db_lock import db_write_atomic
        from geocaches.models import Geocache
        from geocaches.services.tags import manage_tags

        with db_write_atomic():
            return manage_tags("bulk_add", tag_name=tag_name, queryset=Geocache.objects.filter(_codes_q(codes)))

    def remove_tag(self, codes, tag_name: str) -> int:
        """Remove a tag from the caches; returns how many lost it."""
        from geocaches.db_lock import db_write_atomic
        from geocaches.models import Geocache, Tag
        from geocaches.services.tags import manage_tags

        tag = Tag.objects.filter(name=tag_name).first()
        if tag is None:
            return 0
        with db_write_atomic():
            return manage_tags("bulk_remove", tag_id=tag.pk, queryset=Geocache.objects.filter(_codes_q(codes)))

    def add_note(self, code: str, body: str, *, note_type: str = "note", format: str = "plain") -> None:
        """Add a note (``note_type`` "note" or "field_note"; ``format`` "plain", "md" or "html")."""
        from django.utils import timezone

        from geocaches.db_lock import db_write_atomic
        from geocaches.models import Note, NoteFormat, NoteType

        if note_type not in NoteType.values or format not in NoteFormat.values:
            raise PluginAPIError("Unknown note type or format")
        now = timezone.now()
        with db_write_atomic():
            Note.objects.create(
                geocache=_get_geocache(code), note_type=note_type, format=format, body=body,
                created_at=now, updated_at=now,
            )

    def import_cache(self, code: str, *, name: str, latitude: float, longitude: float,
                     found: bool | None = None, found_date=None, tags=None, **fields) -> dict:
        """Create or update a cache through GCForge's import service.

        ``fields`` may hold any of ``IMPORT_FIELDS``. Found status is only
        ever promoted, never demoted; import-locked caches are left alone.
        Returns ``{"code", "created", "updated", "locked"}``.
        """
        from geocaches.models import Tag
        from geocaches.services.save import save_geocache

        unknown = set(fields) - set(IMPORT_FIELDS)
        if unknown:
            raise PluginAPIError(f"Unknown import field(s): {sorted(unknown)}")
        code = (code or "").strip().upper()
        if not code:
            raise PluginAPIError("import_cache needs a cache code")
        ident = {"oc_code": code} if code[:2] in _OC_PREFIXES else {"gc_code": code}
        payload = dict(fields, name=name, latitude=float(latitude), longitude=float(longitude))
        payload.setdefault("cache_type", "Unknown")
        tag_objs = [Tag.objects.get_or_create(name=str(t))[0] for t in (tags or [])] or None
        result = save_geocache(**ident, fields=payload, found=found, found_date=found_date, tags=tag_objs)
        return {"code": code, "created": result.created, "updated": result.updated, "locked": result.locked}

    # --- output ---------------------------------------------------------
    def log(self, message: str, level: str = "info") -> None:
        """Log a message; info and above also appear on the result page. Levels: debug, info, warning, error."""
        level = level if level in ("debug", "info", "warning", "error") else "info"
        getattr(logger, level)("[%s] %s", self.plugin_name, message)
        if level != "debug":
            self.messages.append((level, str(message)))

    def progress(self, completed: int, total: int, *, phase: str = "") -> None:
        """Report progress; shown while a background run is going."""
        if self._task is not None:
            self._task.completed = int(completed)
            self._task.total = int(total)
            if phase:
                self._task.phase = str(phase)

    def check_cancelled(self) -> None:
        """Raise ``PluginCancelled`` if the user cancelled this run. Call it in long loops."""
        if self.cancel_event.is_set():
            raise PluginCancelled()

    def report_table(self, rows: list[dict], *, columns: list[str] | None = None, title: str | None = None) -> None:
        """A table; a column named ``Code`` links to the caches. Rows are dicts."""
        from .reports import TableReport
        self.reports.append(TableReport.build(rows, columns=columns, title=title))

    def report_markdown(self, md: str, *, title: str | None = None) -> None:
        """Rendered Markdown with a “Copy as Markdown” button for the source."""
        from .reports import MarkdownReport
        self.reports.append(MarkdownReport.build(md, title=title))

    def report_html(self, html: str, *, title: str | None = None) -> None:
        """Raw HTML in the report page. You are responsible for safe markup."""
        from .reports import HtmlReport
        self.reports.append(HtmlReport(title=title, html=str(html)))

    def report_filter(self, *, codes=None, tree: dict | None = None, label: str) -> None:
        """“Show in list / map” + “Save as filter” for these caches (``codes=``) or an fx tree (``tree=``)."""
        from .reports import FilterReport
        self.reports.append(FilterReport.build(self._entry, codes=codes, tree=tree, label=label))

    def report_file(self, payload, *, filename: str, content_type: str = "application/octet-stream") -> None:
        """Offer a file download (``payload``: bytes, str or a path)."""
        from .reports import FileReport
        self.reports.append(FileReport.build(self._entry, payload, filename=filename, content_type=content_type))
