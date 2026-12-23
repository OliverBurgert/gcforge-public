from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from geocaches.models import Waypoint, WaypointType
from geocaches.geo.coords import parse_lat_lon
from geocaches.importers.lookups import VALID_WP_PREFIXES
from ._common import _get_cache


@require_POST
def waypoint_save(request, gc_code, wp_id=None):
    """Create or update a waypoint."""
    cache = _get_cache(gc_code)
    waypoint_type = request.POST.get("waypoint_type", WaypointType.OTHER)
    if waypoint_type not in WaypointType.values:
        waypoint_type = WaypointType.OTHER
    prefix_raw = request.POST.get("prefix", "").strip().upper()
    prefix = prefix_raw if prefix_raw in VALID_WP_PREFIXES else ""
    name = request.POST.get("name", "").strip()
    note = request.POST.get("note", "").strip()
    lat_str = request.POST.get("latitude", "").strip()
    lon_str = request.POST.get("longitude", "").strip()

    coords = parse_lat_lon(lat_str, lon_str) if (lat_str and lon_str) else None
    lat = coords[0] if coords else None
    lon = coords[1] if coords else None
    coords_unreadable = bool(lat_str or lon_str) and coords is None

    if wp_id:
        wp = get_object_or_404(Waypoint, pk=wp_id, geocache=cache)
        if coords_unreadable:
            lat, lon = wp.latitude, wp.longitude
            messages.warning(request, _(
                "Waypoint saved, but its coordinates were left unchanged because they could not be read: "
                "lat=%(lat)r, lon=%(lon)r. Accepted formats: 48.30315 | N 48° 18.189' | N 48° 18' 11.3\""
            ) % {"lat": lat_str, "lon": lon_str})
        wp.waypoint_type = waypoint_type
        wp.prefix = prefix
        wp.name = name
        wp.note = note
        wp.latitude = lat
        wp.longitude = lon
        wp.is_user_modified = True
        wp.save(update_fields=["waypoint_type", "prefix", "name", "note", "latitude", "longitude", "is_user_modified"])
    else:
        if coords_unreadable:
            messages.warning(request, _(
                "Waypoint saved without coordinates because they could not be read: "
                "lat=%(lat)r, lon=%(lon)r. Accepted formats: 48.30315 | N 48° 18.189' | N 48° 18' 11.3\""
            ) % {"lat": lat_str, "lon": lon_str})
        Waypoint.objects.create(
            geocache=cache,
            waypoint_type=waypoint_type,
            prefix=prefix,
            name=name,
            note=note,
            latitude=lat,
            longitude=lon,
            is_user_created=True,
        )

    return redirect("geocaches:detail", gc_code=cache.display_code)


@require_POST
def waypoint_hide(request, gc_code, wp_id):
    cache = _get_cache(gc_code)
    wp = get_object_or_404(Waypoint, pk=wp_id, geocache=cache)
    wp.is_hidden = True
    wp.save(update_fields=["is_hidden"])
    return redirect("geocaches:detail", gc_code=cache.display_code)


@require_POST
def waypoint_unhide(request, gc_code, wp_id):
    cache = _get_cache(gc_code)
    wp = get_object_or_404(Waypoint, pk=wp_id, geocache=cache)
    wp.is_hidden = False
    wp.save(update_fields=["is_hidden"])
    return redirect("geocaches:detail", gc_code=cache.display_code)


@require_POST
def waypoint_restore_all(request, gc_code):
    cache = _get_cache(gc_code)
    cache.waypoints.filter(is_hidden=True).update(is_hidden=False)
    return redirect("geocaches:detail", gc_code=cache.display_code)


@require_POST
def waypoint_toggle_complete(request, gc_code, wp_id):
    cache = _get_cache(gc_code)
    wp = get_object_or_404(Waypoint, pk=wp_id, geocache=cache)
    wp.is_completed = not wp.is_completed
    wp.save(update_fields=["is_completed"])
    return redirect("geocaches:detail", gc_code=cache.display_code)


@require_POST
def waypoint_delete(request, gc_code, wp_id):
    """Delete a user-created waypoint."""
    cache = _get_cache(gc_code)
    wp = get_object_or_404(Waypoint, pk=wp_id, geocache=cache)
    if wp.is_user_created:
        wp.delete()
    return redirect("geocaches:detail", gc_code=cache.display_code)
