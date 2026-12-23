from django.db import models


class PluginState(models.Model):
    """Per-plugin key/value store (docs/plugin-architecture.md §4B).

    Plugins reach it only through ``ctx.state``, scoped to their own name.
    Keys starting with ``_`` are reserved for the runtime (``_last_report``).
    """
    plugin_name = models.CharField(max_length=100)
    key = models.CharField(max_length=100)
    value = models.JSONField()
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["plugin_name", "key"], name="uniq_plugin_state"),
        ]
        indexes = [models.Index(fields=["plugin_name"])]

    def __str__(self):
        return f"{self.plugin_name}:{self.key}"
