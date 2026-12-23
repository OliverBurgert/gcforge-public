"""CSV export — an @export_format that writes the filtered caches as a spreadsheet file.

Example plugin: copy it to your plugin folder (Plugins → Manage plugins…),
restart GCForge, and it appears in the list's "Export GPX" menu under
"Plugin formats".
"""
import csv
import io

from plugin_runtime import export_format

COLUMNS = ["code", "name", "cache_type", "size", "difficulty", "terrain", "owner",
           "latitude", "longitude", "country", "state", "found", "found_date"]


@export_format(
    name="example-csv",
    display="Example: CSV (spreadsheet)",
    description="All caches of the current filter as a semicolon-separated CSV file.",
    filename="gcforge-caches.csv",
    content_type="text/csv",
    params=[
        {"name": "separator", "type": "choice", "label": "Separator", "default": ";",
         "choices": [(";", "Semicolon (Excel, German)"), (",", "Comma")]},
    ],
)
def export_csv(codes, params, ctx):
    out = io.StringIO()
    writer = csv.writer(out, delimiter=params["separator"])
    writer.writerow(COLUMNS)
    caches = ctx.caches(filter={"codes": list(codes)}).only(*COLUMNS).order_by("name")
    for c in caches:
        writer.writerow(["" if c[k] is None else c[k] for k in COLUMNS])
    # A byte-order mark makes Excel detect UTF-8 (umlauts in names).
    return "﻿" + out.getvalue()
