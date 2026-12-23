"""Finds per cache type and year — a @tool that produces a table and a chart-free summary.

Example plugin: copy it to your plugin folder (Plugins → Manage plugins…),
restart GCForge, and it appears in the Plugins menu.
"""
from collections import Counter

from plugin_runtime import tool


@tool(
    name="example-finds-per-type",
    display="Example: finds per type and year",
    description="Counts your finds by cache type, one column per year.",
    params=[
        {"name": "include_labs", "type": "bool", "label": "Include Adventure Labs", "default": False},
    ],
)
def finds_per_type(params, ctx):
    spec = {"found": True}
    if not params["include_labs"]:
        spec["is_alc"] = False

    counts = Counter()
    years = set()
    for c in ctx.caches(filter=spec).only("cache_type", "found_date"):
        year = c["found_date"].year if c["found_date"] else "?"
        years.add(year)
        counts[(c["cache_type"], year)] += 1

    years = sorted(years, key=str)
    types = sorted({t for t, _ in counts}, key=lambda t: -sum(counts[(t, y)] for y in years))
    rows = []
    for t in types:
        row = {"Type": t}
        for y in years:
            row[str(y)] = counts[(t, y)] or ""
        row["Total"] = sum(counts[(t, y)] for y in years)
        rows.append(row)

    total = sum(counts.values())
    ctx.report_markdown(f"**{total}** finds in **{len(types)}** cache types over **{len(years)}** years.")
    ctx.report_table(rows, title="Finds per type and year")
