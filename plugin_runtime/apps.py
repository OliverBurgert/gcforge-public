import os

from django.apps import AppConfig


class PluginRuntimeConfig(AppConfig):
    name = "plugin_runtime"
    verbose_name = "Plugins"

    def ready(self):
        from django.conf import settings
        from django.core.signals import request_finished, request_started

        from . import fx_bridge, loader

        request_started.connect(fx_bridge.begin_request, dispatch_uid="plugin_fx_memo_begin")
        request_finished.connect(fx_bridge.end_request, dispatch_uid="plugin_fx_memo_end")

        if os.environ.get("GCFORGE_DISABLE_PLUGINS") == "1":
            return
        loader.discover_plugins(
            getattr(settings, "BUNDLED_PLUGINS_DIR", None),
            getattr(settings, "PLUGIN_USER_DIR", None),
        )
        fx_bridge.sync()
