"""Deduplication / merge services.

Houses the canonical `_merge_into` function used when two Geocache rows
represent the same physical cache (typically a GC and an OC record) and
must be consolidated into one, plus the post-import duplicate scan behind
Tools → Duplicate Caches.
"""
import logging
import math
from collections import defaultdict

from django.utils.translation import gettext as _

from .fusion import set_fusion_decision

_merge_logger = logging.getLogger("geocaches.import")

_PROXIMITY_DEG = 0.00015  # ~15m at mid-latitudes


_FLAG_FIELDS = ("ftf", "user_flag", "watch", "import_locked", "map_hidden_always")
_FILL_FIELDS = (
    "country", "iso_country_code", "state", "county", "elevation",
    "elevation_user", "size_override", "color", "user_sort", "user_favorited", "recommendations",
)
_LOCATION_FIELDS = ("country", "iso_country_code", "state", "county")


def absorb_user_data(source, dest) -> None:
    """Carry everything the user attached to *source* over to *dest*.

    Used before *source* is deleted as a duplicate.  Where both records hold
    different values, *dest* wins and the other value is kept in a note, so
    nothing the user entered disappears.
    """
    from geocaches.models import Log, Note, Waypoint
    from geocaches.services.adventures import is_al_parent
    from geocaches.services.coords import set_corrected_coords

    leftovers = []
    changed = set()

    def put(field, value):
        if getattr(dest, field) != value:
            setattr(dest, field, value)
            changed.add(field)

    # An Adventure Lab parent derives its found status from the stages.
    if source.found and not is_al_parent(dest):
        if not dest.found:
            put("found", True)
            put("found_date", source.found_date)
            put("found_accuracy", source.found_accuracy)
        elif not dest.found_date and source.found_date:
            put("found_date", source.found_date)
    if source.dnf and not dest.dnf:
        put("dnf", True)
        put("dnf_date", source.dnf_date)
    for field in _FLAG_FIELDS:
        if getattr(source, field):
            put(field, True)
    if source.manual_location and not dest.manual_location:
        put("manual_location", True)
        for field in _LOCATION_FIELDS:
            put(field, getattr(source, field))
    for field in _FILL_FIELDS:
        if getattr(dest, field) in (None, "") and getattr(source, field) not in (None, ""):
            put(field, getattr(source, field))
    if source.plugin_data:
        put("plugin_data", {**source.plugin_data, **(dest.plugin_data or {})})
    if source.gc_note and source.gc_note != dest.gc_note:
        # Not into dest.gc_note: the next GC refresh replaces that field.
        leftovers.append(source.gc_note)
    if changed:
        dest.save(update_fields=[*changed, "updated_at"])

    corrected = getattr(source, "corrected_coordinates", None)
    if corrected:
        existing = getattr(dest, "corrected_coordinates", None)
        if existing is None:
            set_corrected_coords(dest, corrected.latitude, corrected.longitude, note=corrected.note)
        elif (existing.latitude, existing.longitude) != (corrected.latitude, corrected.longitude):
            leftovers.append(
                f"Corrected coordinates: {corrected.latitude:.6f}, {corrected.longitude:.6f} {corrected.note}".strip()
            )

    # Logs: dedup by date/user/type. A log written in GCForge moves unless the
    # very same text is there already.
    known_ids = set(dest.logs.exclude(source_id="").values_list("source_id", flat=True))
    for log in source.logs.all():
        same = dest.logs.filter(
            logged_date=log.logged_date, user_name=log.user_name, log_type=log.log_type,
        )
        if log.is_local:
            same = same.filter(text=log.text)
        if log.source_id not in known_ids and not same.exists():
            Log.objects.filter(pk=log.pk).update(geocache=dest)

    # Waypoints: dedup by lookup code, but one the user made or edited stays.
    own_waypoints = {wp.lookup: wp for wp in dest.waypoints.all() if wp.lookup}
    for wp in source.waypoints.all():
        other = own_waypoints.get(wp.lookup)
        lookup = wp.lookup
        if other is not None:
            if not (wp.is_user_created or wp.is_user_modified):
                if (wp.is_completed and not other.is_completed) or (wp.is_hidden and not other.is_hidden):
                    other.is_completed = other.is_completed or wp.is_completed
                    other.is_hidden = other.is_hidden or wp.is_hidden
                    other.save(update_fields=["is_completed", "is_hidden"])
                continue
            if other.is_user_created or other.is_user_modified:
                lookup = ""
            else:
                other.delete()
        Waypoint.objects.filter(pk=wp.pk).update(geocache=dest, lookup=lookup)

    source.notes.update(geocache=dest)
    source.images.exclude(url__in=dest.images.values("url")).update(geocache=dest)
    source.sync_states.exclude(platform__in=dest.sync_states.values("platform")).update(geocache=dest)
    source.calendar_entries.update(geocache=dest)
    source.trackable_logs.update(geocache=dest)
    source.trackables_here.update(current_geocache=dest)

    own_custom = dict(dest.custom_fields.values_list("key", "value"))
    for custom in source.custom_fields.all():
        if custom.key not in own_custom:
            custom.geocache = dest
            custom.save(update_fields=["geocache"])
        elif own_custom[custom.key] != custom.value:
            leftovers.append(f"{custom.key}: {custom.value}")

    map_state = getattr(source, "map_state", None)
    if map_state and getattr(dest, "map_state", None) is None:
        map_state.geocache = dest
        map_state.save(update_fields=["geocache"])

    dest.tags.add(*source.tags.all())
    dest.attributes.add(*source.attributes.all())
    dest.cached_images_in.add(*source.cached_images_in.all())

    if leftovers:
        Note.objects.create(geocache=dest, body="\n\n".join([source.display_code, *leftovers]))


def _merge_into(*, source, dest, oc_code):
    """Merge a newly created OC cache record into an existing GC cache.

    Moves related objects, deletes source, and only then writes oc_code onto
    dest: ``uniq_live_oc_code`` forbids the two rows carrying the same code
    even for the moment in between (see geocaches.services.codes).
    """
    from geocaches.db_lock import db_write_atomic
    from geocaches.models import Geocache

    with db_write_atomic():
        # Fresh instance: the caller's may hold stale cached relations.
        source = Geocache.all_objects.get(pk=source.pk)
        absorb_user_data(source, dest)

        # Move OC extension if the source carries one; delete dest's first if needed
        oc_ext = getattr(source, "oc_extension", None)
        if oc_ext:
            old_ext = getattr(dest, "oc_extension", None)
            if old_ext:
                oc_ext.passphrase = oc_ext.passphrase or old_ext.passphrase
                if oc_ext.user_recommended is None:
                    oc_ext.user_recommended = old_ext.user_recommended
                old_ext.delete()
            oc_ext.geocache = dest
            oc_ext.save()

        Geocache.all_objects.get(pk=source.pk).delete()

        dest.oc_code = oc_code
        dest.save(update_fields=["oc_code"])


# ---------------------------------------------------------------------------
# Duplicate detection (post-import scan)
# ---------------------------------------------------------------------------

def find_potential_duplicates(include_dont_fuse: bool = False):
    """Find GC caches that likely have a separate OC record (same coordinates).

    Returns a list of dicts enriched with fusion decision data.
    Pairs marked 'dont_fuse' are excluded unless include_dont_fuse=True.
    """
    from geocaches.models import Geocache, CacheFusionRecord
    from geocaches.geo import haversine_km

    # Get all OC-only caches (have oc_code, no gc_code)
    oc_caches = list(
        Geocache.objects.filter(oc_code__gt="", gc_code="")
        .values_list("pk", "oc_code", "name", "owner", "latitude", "longitude")
    )
    if not oc_caches:
        return []

    # Build a rough lat/lon index of GC-only caches (have gc_code, no oc_code)
    # Exclude Adventure Lab caches (LC prefix) — they must never be fused
    gc_caches = list(
        Geocache.objects.filter(gc_code__startswith="GC", oc_code="")
        .values_list("pk", "gc_code", "name", "owner", "latitude", "longitude")
    )
    if not gc_caches:
        return []

    def cell(lat, lon):
        return math.floor(lat / _PROXIMITY_DEG), math.floor(lon / _PROXIMITY_DEG)

    grid = defaultdict(list)
    for row in gc_caches:
        grid[cell(row[4], row[5])].append(row)

    raw_duplicates = []
    for oc_pk, oc_code, oc_name, oc_owner, oc_lat, oc_lon in oc_caches:
        y, x = cell(oc_lat, oc_lon)
        nearby = [row for dy in (-1, 0, 1) for dx in (-1, 0, 1) for row in grid.get((y + dy, x + dx), ())]
        for gc_pk, gc_code, gc_name, gc_owner, gc_lat, gc_lon in nearby:
            dist = haversine_km(oc_lat, oc_lon, gc_lat, gc_lon)
            if dist < 0.015:
                raw_duplicates.append({
                    "gc_pk": gc_pk, "gc_code": gc_code, "gc_name": gc_name, "gc_owner": gc_owner,
                    "oc_pk": oc_pk, "oc_code": oc_code, "oc_name": oc_name, "oc_owner": oc_owner,
                    "distance_m": round(dist * 1000, 1),
                })
                break  # one match per OC cache is enough

    if not raw_duplicates:
        return []

    # Enrich with fusion decision data
    fusion_map = {
        (r.gc_code, r.oc_code): r
        for r in CacheFusionRecord.objects.filter(
            gc_code__in=[d["gc_code"] for d in raw_duplicates],
            oc_code__in=[d["oc_code"] for d in raw_duplicates],
        )
    }

    result = []
    for d in raw_duplicates:
        rec = fusion_map.get((d["gc_code"], d["oc_code"]))
        d["user_decision"] = rec.user_decision if rec else None
        d["auto_linked"] = rec.auto_linked if rec else False
        if not include_dont_fuse and d["user_decision"] == "dont_fuse":
            continue
        result.append(d)

    return result


def merge_duplicate(gc_pk, oc_pk):
    """Merge an OC-only cache into a GC cache by pk. Returns a description string."""
    from geocaches.models import Geocache

    gc_cache = Geocache.objects.get(pk=gc_pk)
    oc_cache = Geocache.objects.get(pk=oc_pk)

    oc_code = oc_cache.oc_code
    gc_code = gc_cache.gc_code

    if gc_cache.oc_code and gc_cache.oc_code != oc_code:
        raise ValueError(_("%(gc)s is already merged with %(oc)s.") % {"gc": gc_code, "oc": gc_cache.oc_code})

    _merge_into(source=oc_cache, dest=gc_cache, oc_code=oc_code)
    _merge_logger.info("Manual merge: %s + %s → %s (dual-listed)", gc_code, oc_code, gc_code)
    set_fusion_decision(gc_code, oc_code, "fuse")
    return f"{gc_code} + {oc_code} merged"
