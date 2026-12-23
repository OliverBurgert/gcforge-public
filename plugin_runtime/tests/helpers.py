"""Shared test helpers for the plugin runtime."""
import contextlib
from pathlib import Path

from django.conf import settings

from geocaches.models import CacheType, Geocache
from plugin_runtime import fx_bridge, loader, registry

FIXTURES = Path(__file__).parent / "fixtures"


@contextlib.contextmanager
def isolated_registry(*, bundled=False, user_dir=None):
    """Run with a fresh plugin registry (optionally loading the real bundled
    plugins and/or a user directory); restore the previous state afterwards."""
    saved = registry.snapshot()
    registry.clear()
    try:
        if bundled:
            loader.load_directory(settings.BUNDLED_PLUGINS_DIR, "bundled")
        if user_dir is not None:
            loader.load_directory(user_dir, "user")
        fx_bridge.sync()
        yield
    finally:
        registry.restore(saved)
        fx_bridge.sync()


def make_cache(code, name="Cache", *, lat=48.0, lon=9.0, owner="owner", owner_gc_id=None,
               found=False, found_date=None, oc_code="", cache_type=CacheType.TRADITIONAL, **kw):
    gc_code = code if code and code.startswith("GC") else ""
    if code and code.startswith("OC"):
        oc_code = code
    return Geocache.objects.create(
        gc_code=gc_code, oc_code=oc_code, name=name, cache_type=cache_type,
        latitude=lat, longitude=lon, owner=owner, owner_gc_id=owner_gc_id,
        found=found, found_date=found_date, **kw,
    )
