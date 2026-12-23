"""Let ``field__in=<long list>`` work on SQLite.

SQLite accepts at most 32766 variables per statement, so filtering a large
database by a list of ids fails with "too many SQL variables".  Long lists are
therefore passed as one JSON array and unpacked by ``json_each``.  Installed
for every query in ``GeocachesConfig.ready()``, because lists of ids are built
all over the app and by Django itself (``prefetch_related``).
"""
import json

from django.db.models.lookups import In

_MAX_PLAIN = 1000


def install():
    original = In.process_rhs
    if getattr(original, "_gcf_large_in", False):
        return

    def process_rhs(self, compiler, connection):
        sql, params = original(self, compiler, connection)
        if (
            connection.vendor == "sqlite"
            and len(params) > _MAX_PLAIN
            and self.rhs_is_direct_value()
            and sql == "(" + ", ".join(["%s"] * len(params)) + ")"
            and all(type(p) in (int, str) for p in params)
        ):
            return "(SELECT value FROM json_each(%s))", (json.dumps(list(params)),)
        return sql, params

    process_rhs._gcf_large_in = True
    In.process_rhs = process_rhs
