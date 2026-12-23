import json
import threading

from django.db import models, transaction
from django.db.models.signals import post_delete, post_save


class UserPreference(models.Model):
    key = models.CharField(max_length=100, unique=True)
    value = models.TextField()

    # Process-level {key: raw value} cache — one SELECT * per process instead
    # of one SELECT per get() call (179 call sites, ~80 rows). Invalidated by
    # the post_save/post_delete signals below (covers set(), any other
    # save()/delete(), and QuerySet.delete()), plus explicitly after backup
    # restore (preferences/backup.py) since that replaces the DB file without
    # going through the ORM. See docs/architecture-review-2026-09.md §4.1
    # item 2 and docs/architecture-review-2026-09-workplan.md WP-01.
    _cache = None
    _cache_lock = threading.Lock()

    @classmethod
    def _get_cache(cls):
        cache = cls._cache
        if cache is not None:
            return cache
        with cls._cache_lock:
            if cls._cache is None:
                cls._cache = {row.key: row.value for row in cls.objects.all()}
            return cls._cache

    @classmethod
    def invalidate_cache(cls):
        with cls._cache_lock:
            cls._cache = None

    @classmethod
    def get(cls, key, default=None):
        cache = cls._get_cache()
        if key not in cache:
            return default
        return json.loads(cache[key])

    @classmethod
    def set(cls, key, value):
        cls.objects.update_or_create(key=key, defaults={"value": json.dumps(value)})

    def __str__(self):
        return f"{self.key}"


def _invalidate_preference_cache(sender, **kwargs):
    UserPreference.invalidate_cache()
    # Again after the commit: until then another thread refills the cache with
    # the old value, and nothing would ever correct that.
    transaction.on_commit(UserPreference.invalidate_cache)


post_save.connect(
    _invalidate_preference_cache, sender=UserPreference,
    dispatch_uid="userpreference_cache_invalidate_save",
)
post_delete.connect(
    _invalidate_preference_cache, sender=UserPreference,
    dispatch_uid="userpreference_cache_invalidate_delete",
)


class ReferencePoint(models.Model):
    name = models.CharField(max_length=100)
    latitude = models.FloatField()
    longitude = models.FloatField()
    is_default = models.BooleanField(default=False)
    is_home = models.BooleanField(default=False)
    # valid_from enables temporal history: multiple "Home" records with different dates
    # allow calculating "distance from home at time of find" for statistics.
    valid_from = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=255, blank=True)

    def save(self, *args, **kwargs):
        if self.is_default:
            ReferencePoint.objects.exclude(pk=self.pk).update(is_default=False)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ["name", "-valid_from"]


class ColumnPreset(models.Model):
    name = models.CharField(max_length=100, unique=True)
    columns = models.JSONField()
    is_builtin = models.BooleanField(default=False)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ["name"]


GPX_EXPORT_DEFAULTS = {
    # Notes / user notes
    "notes_gcforge":    True,   # GCForge user notes → fake log entries
    "notes_gc_user":    True,   # geocaching.com personal note (gc_note field)
    "notes_field_notes": True,  # field notes
    "notes_corrected":  True,   # corrected-coordinates summary
    "notes_fuse":       True,   # True = fuse all notes into one log entry
    # Child waypoints
    "wp_hidden":              False,  # export hidden waypoints
    "wp_completed":           True,   # export solved/completed waypoints
    "wp_completed_as_hidden": True,   # mark completed WPs as hidden (c:geo/Locus — not yet implemented)
    # Corrected coordinates
    "cc_original_as_wp": False,  # export original coords as a child waypoint
    # Logs
    "logs_max":        "",    # max regular logs to export; "" = all
    "logs_my_on_top":  True,  # sort own logs to top (below notes)
    # Adventure Labs
    "alc_stages":    "child_and_export",  # "child_only" | "child_and_export" | "dont_export"
    "alc_completed": "found_invisible",   # "found_invisible" | "found_visible" | "dont_export"
    # Events
    "events_exclude_past": False,  # if True, skip events whose hidden_date < today
    "events_days_ahead":   "",     # max days ahead to include; "" = no limit
}


class GpxExportPreset(models.Model):
    name     = models.CharField(max_length=100, unique=True)
    settings = models.JSONField()

    def __str__(self):
        return self.name

    class Meta:
        ordering = ["name"]


LOG_TEMPLATE_SCOPES = [
    ("any",                "Any log type"),
    ("Found it",           "Found it"),
    ("Didn't find it",     "Didn't find it"),
    ("Write note",         "Write note"),
    ("Needs Maintenance",  "Needs Maintenance"),
    ("Will Attend",        "Will Attend"),
    ("Attended",           "Attended"),
    ("Webcam Photo Taken", "Webcam Photo Taken"),
    # Trackable scopes (drop = "place" on GC; same scope covers both)
    ("tb_discover",        "Trackable: Discovered"),
    ("tb_retrieve",        "Trackable: Retrieved"),
    ("tb_drop",            "Trackable: Dropped off"),
    ("tb_grab",            "Trackable: Grabbed"),
    ("tb_visit",           "Trackable: Visited"),
    ("tb_note",            "Trackable: Note"),
]


class LogTemplate(models.Model):
    """User-defined log text template with [name]-style placeholders.

    `scope` constrains which log types the template appears for in the
    compose toolbar's "Insert template" dropdown ("any" = always shown).
    `is_default` is per-scope: at most one default per scope value, enforced
    by save() so the UI can offer auto-prefill in a future iteration.
    """
    name       = models.CharField(max_length=100, unique=True)
    body       = models.TextField()
    scope      = models.CharField(max_length=32, choices=LOG_TEMPLATE_SCOPES, default="any")
    is_default = models.BooleanField(default=False)

    def save(self, *args, **kwargs):
        if self.is_default:
            LogTemplate.objects.filter(scope=self.scope).exclude(pk=self.pk).update(is_default=False)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ["scope", "name"]


class OfflineMapArea(models.Model):
    STATUS_CHOICES = [
        ('pending',     'Pending'),
        ('downloading', 'Downloading'),
        ('ready',       'Ready'),
        ('error',       'Error'),
        ('updating',    'Updating'),
    ]

    name             = models.CharField(max_length=200)
    bbox_min_lon     = models.FloatField()
    bbox_min_lat     = models.FloatField()
    bbox_max_lon     = models.FloatField()
    bbox_max_lat     = models.FloatField()
    min_zoom         = models.IntegerField(default=8)
    max_zoom         = models.IntegerField(default=16)
    source_url       = models.CharField(max_length=500)
    filename         = models.CharField(max_length=500, blank=True)
    file_size_bytes  = models.BigIntegerField(null=True, blank=True)
    tile_count       = models.IntegerField(null=True, blank=True)
    status           = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    progress         = models.IntegerField(default=0)
    error_message    = models.TextField(blank=True)
    created_at       = models.DateTimeField(auto_now_add=True)
    last_downloaded_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.name
