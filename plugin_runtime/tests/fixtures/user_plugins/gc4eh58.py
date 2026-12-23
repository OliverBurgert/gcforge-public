"""GC4EH58 "Die Zwillings Challenge" — challenge checker.

A user plugin: copy it into your GCForge plugin folder (Tools → Manage
plugins… shows where that is). It reuses the shipped name-twin logic and adds
the challenge's own presentation: the owner's table layout, progress towards
50 pairs and a Markdown block to paste into the log.

Rules (from the listing): exactly the same name, different owners, at least
1 km apart; 50 pairs needed; triplets count as two pairs, quadruplets as
three, and so on.
"""
from bundled_plugins.name_twins import FIELDS, candidate_filter, find_twin_clusters
from plugin_runtime import tool

REQUIRED_PAIRS = 50
MIN_KM = 1.0


def _km(d):
    return f"{d:.0f}" if d >= 10 else f"{d:.1f}"


def _md(text):
    return str(text).replace("|", "\\|")


@tool(
    name="gc4eh58",
    display="GC4EH58 – Die Zwillings Challenge",
    description="Checks the GC4EH58 twin challenge against your finds and builds the list for the log.",
    params=[
        {"name": "include_oc", "type": "bool", "label": "Include OC-only finds", "default": False},
    ],
)
def gc4eh58(params, ctx):
    finds = ctx.caches(filter=dict(candidate_filter(params["include_oc"]), found=True)).only(*FIELDS)
    result = find_twin_clusters(finds, min_km=MIN_KM)
    pairs = result.pair_count

    rows = []
    number = 0
    for cluster in result.clusters:
        for i, node in enumerate(cluster.nodes):
            if i:
                number += 1
            rows.append({
                "Nummer": number if i else "",
                "Code": node.code,
                "Name": node.name,
                "Typ": node.rep.get("cache_type") or "",
                "Owner": node.rep.get("owner") or "",
                "Entfernung": _km(cluster.distance_to_anchor(node)) if i else "-",
                "gefunden": node.found_date.isoformat() if node.found_date else "",
            })

    if pairs >= REQUIRED_PAIRS:
        status = f"**{pairs} / {REQUIRED_PAIRS} Zwillingspärchen** — Logbedingung erfüllt."
    else:
        status = f"**{pairs} / {REQUIRED_PAIRS} Zwillingspärchen** — es fehlen noch {REQUIRED_PAIRS - pairs}."
    ctx.report_markdown(status, title="Fortschritt")

    columns = ["Nummer", "Code", "Name", "Typ", "Owner", "Entfernung", "gefunden"]
    lines = [
        f"Meine Zwillinge für GC4EH58: {pairs} Pärchen.",
        "",
        "| " + " | ".join(columns) + " |",
        "|" + "|".join("---" for _ in columns) + "|",
    ]
    for r in rows:
        lines.append("| " + " | ".join(_md(r[c]) for c in columns) + " |")
    ctx.report_markdown("\n".join(lines), title="Liste für das Log")

    ctx.report_table(rows, columns=columns, title="Zwillinge")
    if result.clusters:
        ctx.report_filter(codes=result.codes, label="GC4EH58 Zwillinge")
