import logging
from typing import Iterable

from geocaches.models import IgnoreListEntry, IgnoreSource

logger = logging.getLogger(__name__)


_LOCAL_SOURCES = (IgnoreSource.INTERNAL, IgnoreSource.GSAK)


def is_internally_ignored(code: str) -> bool:
    return IgnoreListEntry.objects.filter(source__in=_LOCAL_SOURCES, code=code).exists()


def internally_ignored_codes(codes: Iterable[str]) -> set[str]:
    code_list = list(codes)
    if not code_list:
        return set()
    return set(
        IgnoreListEntry.objects.filter(source__in=_LOCAL_SOURCES, code__in=code_list)
        .values_list("code", flat=True)
    )


def _local_cache_fields(code: str) -> tuple[str, str]:
    """Return (name, status) from a local Geocache row matching this code, or ('','')."""
    from geocaches.models import Geocache
    g = (
        Geocache.objects.filter(gc_code=code).only("name", "status").first()
        or Geocache.objects.filter(oc_code=code).only("name", "status").first()
    )
    return (g.name, g.status) if g else ("", "")


def add_internal(code: str, *, notes: str = "") -> IgnoreListEntry:
    name, status = _local_cache_fields(code)
    entry, _ = IgnoreListEntry.objects.get_or_create(
        source=IgnoreSource.INTERNAL,
        oc_platform="",
        code=code,
        defaults={"notes": notes, "name": name, "status": status},
    )
    return entry


def remove_internal(code: str) -> bool:
    deleted, _ = IgnoreListEntry.objects.filter(
        source__in=_LOCAL_SOURCES, code=code
    ).delete()
    return deleted > 0


def upsert_remote(
    source: str,
    code: str,
    *,
    oc_platform: str = "",
    name: str = "",
    status: str = "",
) -> IgnoreListEntry:
    entry, _ = IgnoreListEntry.objects.update_or_create(
        source=source,
        oc_platform=oc_platform,
        code=code,
        defaults={"name": name, "status": status},
    )
    return entry


def remove_remote(source: str, code: str, *, oc_platform: str = "") -> bool:
    deleted, _ = IgnoreListEntry.objects.filter(
        source=source, oc_platform=oc_platform, code=code
    ).delete()
    return deleted > 0


def remove_archived(source: str | None = None, oc_platform: str | None = None) -> int:
    from geocaches.models import CacheStatus
    qs = IgnoreListEntry.objects.filter(status=CacheStatus.ARCHIVED)
    if source is not None:
        qs = qs.filter(source=source)
    if oc_platform is not None:
        qs = qs.filter(oc_platform=oc_platform)
    deleted, _ = qs.delete()
    return deleted


def _make_oc_client(platform: str):
    from accounts.models import UserAccount
    from geocaches.sync.oc_client import OCClient
    acct = UserAccount.objects.filter(platform=platform).first()
    user_id = acct.user_id if acct else ""
    return OCClient(platform=platform, user_id=user_id)


def sync_oc_ignore_list(platform: str) -> int:
    from geocaches.db_lock import db_write_atomic
    client = _make_oc_client(platform)
    remote = client.get_ignored_caches()
    with db_write_atomic():
        IgnoreListEntry.objects.filter(source=IgnoreSource.OC, oc_platform=platform).delete()
        IgnoreListEntry.objects.bulk_create([
            IgnoreListEntry(
                source=IgnoreSource.OC,
                oc_platform=platform,
                code=e["code"],
                name=e.get("name", ""),
                status=e.get("status", ""),
            )
            for e in remote
            if e.get("code")
        ])
    return len(remote)


def add_oc(oc_code: str, platform: str) -> IgnoreListEntry:
    _make_oc_client(platform).set_ignored(oc_code, True)
    name, status = _local_cache_fields(oc_code)
    entry, _ = IgnoreListEntry.objects.get_or_create(
        source=IgnoreSource.OC,
        oc_platform=platform,
        code=oc_code,
        defaults={"name": name, "status": status},
    )
    return entry


def remove_oc(oc_code: str, platform: str) -> bool:
    _make_oc_client(platform).set_ignored(oc_code, False)
    return remove_remote(IgnoreSource.OC, oc_code, oc_platform=platform)


def _gc_action(web_fn, api_fn):
    """Run ``api_fn`` (official-API mutation/fetch) unless ``web_preferred``,
    the API build is unavailable, or it raises — in which case run
    ``web_fn`` instead. Same ``api_preferred``/``web_preferred`` convention
    as ``geocaches.sync.gc_access``. Returns whichever function ran returned.
    """
    from geocaches.sync import gc_access
    if gc_access.gc_access_mode() == "web_preferred":
        return web_fn()

    from geocaches.feature_flags import gc_api_available
    if gc_api_available():
        try:
            return api_fn()
        except Exception as exc:  # noqa: BLE001
            logger.warning("GC ignore-list action via official API failed, falling back to web: %s", exc)

    return web_fn()


def _replace_gc_entries(remote: list[dict]) -> None:
    from geocaches.db_lock import db_write_atomic
    with db_write_atomic():
        IgnoreListEntry.objects.filter(source=IgnoreSource.GC).delete()
        IgnoreListEntry.objects.bulk_create([
            IgnoreListEntry(
                source=IgnoreSource.GC,
                oc_platform="",
                code=entry["referenceCode"],
                name=entry.get("name", ""),
                status=entry.get("status", ""),
            )
            for entry in remote
            if entry.get("referenceCode")
        ])


def sync_gc_ignore_list() -> int:
    """Full resync of the GC ignore list via the active backend.

    See ``geocaches.sync.gc_access``'s ``api_preferred``/``web_preferred``
    convention: tries the official API first (falling back to the website on
    any failure), or always uses the website when preferred.
    """
    def _api() -> int:
        from geocaches.sync.gc_access import get_gc_client
        remote = get_gc_client().get_ignore_list()
        _replace_gc_entries(remote)
        return len(remote)

    def _web() -> int:
        from geocaches.sync.gc_web.ignore_list import list_ignored_gc_web
        remote = list_ignored_gc_web()
        _replace_gc_entries(remote)
        return len(remote)

    return _gc_action(_web, _api)


def add_gc(gc_code: str) -> IgnoreListEntry:
    """Add a geocache to the account's GC ignore list via the active backend."""
    def _api():
        from geocaches.sync.gc_access import get_gc_client
        get_gc_client().add_to_ignore_list(gc_code)

    def _web():
        from geocaches.sync.gc_web.ignore_list import add_gc_web
        add_gc_web(gc_code)

    _gc_action(_web, _api)

    name, status = _local_cache_fields(gc_code)
    entry, _ = IgnoreListEntry.objects.get_or_create(
        source=IgnoreSource.GC,
        oc_platform="",
        code=gc_code,
        defaults={"name": name, "status": status},
    )
    return entry


def remove_gc(gc_code: str) -> bool:
    """Remove a geocache from the account's GC ignore list via the active backend."""
    def _api():
        from geocaches.sync.gc_access import get_gc_client
        get_gc_client().remove_from_ignore_list(gc_code)

    def _web():
        from geocaches.sync.gc_web.ignore_list import remove_gc_web
        remove_gc_web(gc_code)

    _gc_action(_web, _api)
    return remove_remote(IgnoreSource.GC, gc_code)


def refresh_statuses(entries, *, task_info=None) -> None:
    import logging
    from django.utils import timezone
    from geocaches.db_lock import db_write
    logger = logging.getLogger(__name__)

    rows = list(entries.values_list("pk", "code"))
    gc_rows = [(pk, code) for pk, code in rows if code.upper().startswith("GC")]
    oc_rows = [(pk, code) for pk, code in rows if not code.upper().startswith("GC")]
    completed = 0

    if gc_rows:
        if task_info:
            task_info.phase = f"Refreshing internal GC entries (0/{len(gc_rows)})"
        try:
            from geocaches.sync.base import SyncMode
            from geocaches.sync.gc_access import get_gc_client
            client = get_gc_client()
            codes = [code for _, code in gc_rows]
            results = client.get_caches(codes, SyncMode.LIGHT)
            status_map = {r["gc_code"]: r["fields"] for r in results if "gc_code" in r}
            now = timezone.now()
            for pk, code in gc_rows:
                if task_info and task_info.cancel_event.is_set():
                    return
                flds = status_map.get(code, {})
                # No answer for this code: keep what is known about it.
                with db_write():
                    IgnoreListEntry.objects.filter(pk=pk).update(
                        **{k: flds[k] for k in ("name", "status") if flds.get(k)},
                        last_status_refresh=now,
                    )
                completed += 1
                if task_info:
                    task_info.completed = completed
                    task_info.phase = f"Refreshing internal GC entries ({completed}/{len(gc_rows)})"
        except Exception as exc:
            logger.error("GC internal status refresh failed: %s", exc)
            completed += len(gc_rows)
            if task_info:
                task_info.completed = completed

    if oc_rows and not (task_info and task_info.cancel_event.is_set()):
        from geocaches.oc_platforms import group_by_platform
        from geocaches.sync.oc_client import OCClient, _STATUS_MAP
        from accounts.models import UserAccount
        pk_by_code = {code: pk for pk, code in oc_rows}
        platform_codes = group_by_platform([code for _, code in oc_rows])
        for platform, codes in platform_codes.items():
            if task_info and task_info.cancel_event.is_set():
                return
            if task_info:
                task_info.phase = f"Refreshing internal {platform} entries ({len(codes)})"
            try:
                acct = UserAccount.objects.filter(platform=platform).first()
                user_id = acct.user_id if acct else ""
                client = OCClient(platform=platform, user_id=user_id)
                raw = {}
                for i in range(0, len(codes), 500):  # OKAPI's limit per request
                    raw.update(client._get("/services/caches/geocaches", {
                        "cache_codes": "|".join(codes[i:i + 500]),
                        "fields": "code|name|status",
                    }))
                now = timezone.now()
                for code in codes:
                    item = raw.get(code) or {}
                    known = {"name": item.get("name"), "status": _STATUS_MAP.get(item.get("status", ""))}
                    with db_write():
                        IgnoreListEntry.objects.filter(pk=pk_by_code[code]).update(
                            **{k: v for k, v in known.items() if v},
                            last_status_refresh=now,
                        )
                    completed += 1
                    if task_info:
                        task_info.completed = completed
            except Exception as exc:
                logger.error("OC internal status refresh failed for %s: %s", platform, exc)
                completed += len(codes)
                if task_info:
                    task_info.completed = completed
