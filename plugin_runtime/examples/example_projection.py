"""Waypoint projection — a @cache_action that adds a waypoint at a bearing and distance.

Example plugin: copy it to your plugin folder (Plugins → Manage plugins…),
restart GCForge, and it appears in the "Plugins" menu on every cache's
detail page.
"""
from plugin_runtime import cache_action


@cache_action(
    name="example-projection",
    display="Example: project a waypoint",
    description="Adds a reference waypoint at the given bearing and distance from the cache.",
    params=[
        {"name": "bearing", "type": "float", "label": "Bearing (°)", "default": 0.0, "min": 0, "max": 360},
        {"name": "distance_m", "type": "float", "label": "Distance (m)", "default": 100.0, "min": 0},
        {"name": "name", "type": "str", "label": "Waypoint name", "default": "Projection"},
    ],
)
def project_waypoint(cache, params, ctx):
    lat, lon = ctx.geo.project(cache["latitude"], cache["longitude"], params["bearing"], params["distance_m"])
    ctx.add_waypoint(cache["code"], lat=lat, lon=lon, name=params["name"], wp_type="Reference",
                     note=f"Projected {params['distance_m']:g} m at {params['bearing']:g}°")
    north, east = ctx.geo.format_coords(lat, lon, "dmm")
    ctx.log(f"Waypoint “{params['name']}” added at {north} {east}.")
