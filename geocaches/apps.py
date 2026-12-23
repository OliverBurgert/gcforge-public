from django.apps import AppConfig


class GeocachesConfig(AppConfig):
    name = 'geocaches'

    def ready(self):
        import geocaches.signals  # noqa: F401

        from geocaches import sqlite_large_in
        sqlite_large_in.install()
