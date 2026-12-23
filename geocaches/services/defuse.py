"""De-fuse service: split a fused GC+OC cache record back into two."""
import logging
from dataclasses import dataclass
from typing import Optional

_defuse_logger = logging.getLogger("geocaches.defuse")


@dataclass
class DefuseResult:
    gc_code: str
    oc_code: str
    oc_logs_moved: int
    gc_refresh_error: Optional[str] = None

    @property
    def has_errors(self) -> bool:
        return bool(self.gc_refresh_error)


def defuse_cache(cache, gc_client, oc_client) -> DefuseResult:
    """De-fuse a cache that has both a gc_code and an oc_code.

      1. Fetch the OC listing — if that fails, nothing has been changed yet.
      2. Take the OC code off the GC record and save the OC listing as a
         record of its own; OC logs and OC extension data move there.
      3. Full GC refresh to restore GC-only attributes.

    The caller is responsible for permission checks and writing the note.
    """
    from geocaches.db_lock import db_write_atomic
    from geocaches.models import Log, OCExtension
    from geocaches.services.fusion import set_fusion_decision
    from geocaches.services.save import save_geocache
    from geocaches.sync import gc_access
    from geocaches.sync.base import SyncMode

    gc_code = cache.gc_code
    oc_code = cache.oc_code

    oc_kwargs = dict(oc_client.get_cache(oc_code, SyncMode.FULL))

    with db_write_atomic():
        # First: otherwise the OC listing's link to the GC code merges them again.
        set_fusion_decision(gc_code, oc_code, "dont_fuse")
        cache.attributes.clear()  # re-fetched from both APIs
        cache.oc_code = ""
        cache.save(update_fields=["oc_code"])
        oc_cache = save_geocache(**oc_kwargs).geocache

        oc_logs = cache.logs.filter(source__startswith="oc_")
        oc_logs_moved = oc_logs.count()
        if oc_cache is None:  # on the ignore list
            oc_logs.delete()
            OCExtension.objects.filter(geocache=cache).delete()
        else:
            have = set(oc_cache.logs.values_list("source_id", flat=True))
            oc_logs.exclude(source_id="").filter(source_id__in=have).delete()
            Log.objects.filter(geocache=cache, source__startswith="oc_").update(geocache=oc_cache)
            old_ext = OCExtension.objects.filter(geocache=cache).first()
            if old_ext:
                new_ext = OCExtension.objects.filter(geocache=oc_cache).first()
                if new_ext:
                    new_ext.passphrase = new_ext.passphrase or old_ext.passphrase
                    new_ext.save(update_fields=["passphrase"])
                    old_ext.delete()
                else:
                    old_ext.geocache = oc_cache
                    old_ext.save(update_fields=["geocache"])

    _defuse_logger.info(
        "De-fused %s: separated OC code %s with %d OC logs",
        gc_code, oc_code, oc_logs_moved,
    )

    # 3. Full GC refresh
    gc_refresh_error = None
    try:
        gc_data = gc_client.get_cache(gc_code, SyncMode.FULL, log_count=5)
        gc_kwargs = dict(gc_data)
        gc_kwargs["fields"] = dict(gc_data["fields"])
        save_geocache(**gc_kwargs)
        gc_access.ensure_my_gc_logs(gc_code)
    except Exception as exc:
        gc_refresh_error = str(exc)
        _defuse_logger.error("De-fuse: GC refresh failed for %s: %s", gc_code, exc)

    _defuse_logger.info("De-fuse complete: %s / %s", gc_code, oc_code)

    return DefuseResult(
        gc_code=gc_code,
        oc_code=oc_code,
        oc_logs_moved=oc_logs_moved,
        gc_refresh_error=gc_refresh_error,
    )
