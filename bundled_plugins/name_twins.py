"""Name twins — caches with exactly the same name (docs/plugin-architecture.md §17).

Shipped plugins:

* ``@filter name-twin`` — live planner condition for unfound caches.
* ``@tool name-twins-report`` — all twin clusters among your finds.
* ``@tool name-twin-planner`` — the filter's candidates with the cache each one twins with.

Public library API (stable, usable from user plugins)::

    FIELDS                                   cache dict fields the helpers need
    candidate_filter(include_oc) -> dict     ctx.caches() filter for candidates
    collapse_duplicates(caches) -> list[Node]
    pair_test(a, b, *, min_km=1.0) -> Pair
    find_twin_clusters(caches, *, min_km=1.0) -> TwinResult
    count_twin_pairs(result) -> int
    planner_codes(found, unfound, *, mode, min_km=1.0) -> set[str]
    planner_hits(found, unfound, *, mode, min_km=1.0) -> list[PlannerHit]

Rules: exact name (case and punctuation included); a valid pair is at least
``min_km`` apart and has different owners (``owner_gc_id`` when both caches
have one, else the owner name). Valid pairs form clusters; a cluster of *n*
caches counts *n − 1* pairs. An unfused GC-only and OC-only listing of the
same cache (same name, within 15 m) is collapsed into one node first, so it
cannot pair twice. Adventure Labs are never candidates.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from plugin_runtime import filter, tool

FIELDS = (
    "code", "gc_code", "oc_code", "name", "owner", "owner_gc_id",
    "cache_type", "latitude", "longitude", "found", "found_date",
)

DUPLICATE_RADIUS_KM = 0.015  # same threshold as the Duplicate Caches tool

REASON_DISTANCE = "distance"
REASON_OWNER = "owner"


def _haversine_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0088 * 2 * math.asin(min(1.0, math.sqrt(a)))


def candidate_filter(include_oc: bool = False) -> dict:
    """``ctx.caches()`` filter for twin candidates: no Adventure Labs, and
    GC-listed caches only unless ``include_oc``."""
    spec = {"is_alc": False}
    if not include_oc:
        spec["has_gc_code"] = True
    return spec


@dataclass
class Node:
    """One physical cache: a cache dict, plus any unfused duplicate listing."""
    caches: list[dict]

    @property
    def rep(self) -> dict:
        return self.caches[0]

    @property
    def code(self) -> str:
        return self.rep["code"]

    @property
    def codes(self) -> list[str]:
        return [c["code"] for c in self.caches]

    @property
    def merged_codes(self) -> list[str]:
        return self.codes[1:]

    @property
    def name(self) -> str:
        return self.rep["name"]

    @property
    def found(self) -> bool:
        return any(c.get("found") for c in self.caches)

    @property
    def found_date(self):
        dates = [c["found_date"] for c in self.caches if c.get("found") and c.get("found_date")]
        return min(dates) if dates else None


@dataclass
class Pair:
    a: Node
    b: Node
    distance_km: float
    reasons: list[str] = field(default_factory=list)
    owner_by_name: bool = False

    @property
    def valid(self) -> bool:
        return not self.reasons


@dataclass
class TwinCluster:
    name: str
    nodes: list[Node]          # anchor (earliest find) first
    pairs: list[Pair]          # valid pairs inside the cluster

    @property
    def pair_count(self) -> int:
        return len(self.nodes) - 1

    def distance_to_anchor(self, node: Node) -> float:
        a = self.nodes[0].rep
        return _haversine_km(a["latitude"], a["longitude"], node.rep["latitude"], node.rep["longitude"])

    @property
    def owner_by_name(self) -> bool:
        return any(p.owner_by_name for p in self.pairs)


@dataclass
class TwinResult:
    clusters: list[TwinCluster]
    excluded: list[Pair]       # invalid pairs among same-name caches

    @property
    def pair_count(self) -> int:
        return sum(c.pair_count for c in self.clusters)

    @property
    def codes(self) -> list[str]:
        return [code for c in self.clusters for n in c.nodes for code in n.codes]


def collapse_duplicates(caches) -> list[Node]:
    """Group caches into nodes, merging a GC-only and an OC-only listing that
    lie within 15 m of each other (an unfused GC/OC duplicate)."""
    gc_only, oc_only, rest = [], [], []
    for c in caches:
        if c.get("gc_code") and not c.get("oc_code"):
            gc_only.append(c)
        elif c.get("oc_code") and not c.get("gc_code"):
            oc_only.append(c)
        else:
            rest.append(c)

    nodes = [Node([c]) for c in gc_only]
    for oc in oc_only:
        best, best_d = None, None
        for node in nodes:
            if len(node.caches) > 1:
                continue
            d = _haversine_km(node.rep["latitude"], node.rep["longitude"], oc["latitude"], oc["longitude"])
            if d < DUPLICATE_RADIUS_KM and (best_d is None or d < best_d):
                best, best_d = node, d
        if best is not None:
            best.caches.append(oc)
        else:
            nodes.append(Node([oc]))
    nodes.extend(Node([c]) for c in rest)
    return nodes


def _same_owner(a: dict, b: dict) -> tuple[bool, bool]:
    """(same_owner, compared_by_name)."""
    if a.get("owner_gc_id") and b.get("owner_gc_id"):
        return a["owner_gc_id"] == b["owner_gc_id"], False
    return (a.get("owner") or "").casefold() == (b.get("owner") or "").casefold(), True


def pair_test(a: Node, b: Node, *, min_km: float = 1.0) -> Pair:
    ra, rb = a.rep, b.rep
    d = _haversine_km(ra["latitude"], ra["longitude"], rb["latitude"], rb["longitude"])
    same, by_name = _same_owner(ra, rb)
    reasons = []
    if d < min_km:
        reasons.append(REASON_DISTANCE)
    if same:
        reasons.append(REASON_OWNER)
    return Pair(a, b, d, reasons, by_name)


def _by_name(caches) -> dict[str, list[dict]]:
    groups = defaultdict(list)
    for c in caches:
        groups[c["name"]].append(c)
    return groups


def _sort_key(node: Node):
    fd = node.found_date
    return (fd is None, fd or "", node.code)


def find_twin_clusters(caches, *, min_km: float = 1.0) -> TwinResult:
    """Twin clusters among ``caches`` (typically your finds)."""
    clusters: list[TwinCluster] = []
    excluded: list[Pair] = []
    for name, members in sorted(_by_name(caches).items()):
        if len(members) < 2:
            continue
        nodes = collapse_duplicates(members)
        if len(nodes) < 2:
            continue
        parent = list(range(len(nodes)))

        def find(i, parent=parent):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        valid_pairs = []
        for i in range(len(nodes)):
            for j in range(i + 1, len(nodes)):
                p = pair_test(nodes[i], nodes[j], min_km=min_km)
                if p.valid:
                    valid_pairs.append((i, j, p))
                    parent[find(i)] = find(j)
                else:
                    excluded.append(p)
        components = defaultdict(list)
        for i in range(len(nodes)):
            components[find(i)].append(i)
        for idx in components.values():
            if len(idx) < 2:
                continue
            members_set = set(idx)
            cluster_nodes = sorted((nodes[i] for i in idx), key=_sort_key)
            pairs = [p for i, j, p in valid_pairs if i in members_set and j in members_set]
            clusters.append(TwinCluster(name=name, nodes=cluster_nodes, pairs=pairs))
    clusters.sort(key=lambda c: (c.name.casefold(), c.nodes[0].code))
    return TwinResult(clusters=clusters, excluded=excluded)


def count_twin_pairs(result: TwinResult) -> int:
    return result.pair_count


MODE_COMPLETES = "completes"
MODE_UNFOUND_PAIR = "unfound_pair"


def planner_codes(found, unfound, *, mode: str = MODE_COMPLETES, min_km: float = 1.0) -> set[str]:
    """Codes of unfound caches that would add twin pairs.

    ``completes``: the cache forms a valid pair with one of your finds, so
    finding it adds one pair. ``unfound_pair``: it has no valid partner among
    your finds but forms a valid pair with another unfound cache — both must
    be found to gain a pair.
    """
    out: set[str] = set()
    for hit in planner_hits(found, unfound, mode=mode, min_km=min_km):
        out.update(hit.node.codes)
    return out


@dataclass
class PlannerHit:
    """An unfound cache that would add twin pairs, with the partners that make it count."""
    node: Node
    partners: list[Pair]       # valid pairs: with finds (completes) or with unfound caches


def planner_hits(found, unfound, *, mode: str = MODE_COMPLETES, min_km: float = 1.0) -> list[PlannerHit]:
    """Like ``planner_codes`` but keeps, per candidate, the valid pairs behind it
    (``pair.b`` is the partner), ordered by name, then code."""
    hits: list[PlannerHit] = []
    groups = _by_name(list(found) + list(unfound))
    for _name, members in sorted(groups.items()):
        if len(members) < 2:
            continue
        nodes = collapse_duplicates(members)
        found_nodes = [n for n in nodes if n.found]
        open_nodes = [n for n in nodes if not n.found]
        for x in sorted(open_nodes, key=lambda n: n.code):
            with_found = [p for p in (pair_test(x, f, min_km=min_km) for f in found_nodes) if p.valid]
            if mode == MODE_COMPLETES:
                partners = with_found
            elif with_found:
                partners = []
            else:
                partners = [p for p in (pair_test(x, y, min_km=min_km) for y in open_nodes if y is not x) if p.valid]
            if partners:
                hits.append(PlannerHit(node=x, partners=sorted(partners, key=lambda p: p.distance_km)))
    return hits


# ---------------------------------------------------------------------------
# Plugins
# ---------------------------------------------------------------------------

_NAME_CHUNK = 20000

_MIN_KM = {
    "name": "min_km", "type": "float", "label": gettext_lazy("Min. distance (km)"),
    "default": 1.0, "min": 0,
}
_INCLUDE_OC = {
    "name": "include_oc", "type": "bool", "label": gettext_lazy("Include OC-only caches"),
    "default": False,
}
_MODE = {
    "name": "mode", "type": "choice", "label": gettext_lazy("Mode"), "default": MODE_COMPLETES,
    "choices": [
        (MODE_COMPLETES, gettext_lazy("Completes a twin with my finds")),
        (MODE_UNFOUND_PAIR, gettext_lazy("Twin among unfound caches")),
    ],
}


def _planner_caches(ctx, params) -> tuple[list[dict], list[dict]]:
    """(found, unfound) caches whose names can matter for the planner."""
    base = candidate_filter(params["include_oc"])

    def by_names(found_flag, names):
        out = []
        for i in range(0, len(names), _NAME_CHUNK):  # stay below SQLite's bound-parameter limit
            chunk = names[i:i + _NAME_CHUNK]
            out.extend(ctx.caches(filter=dict(base, found=found_flag, name=chunk)).only(*FIELDS))
        return out

    if params["mode"] == MODE_UNFOUND_PAIR:
        counts = ctx.caches(filter=dict(base, found=False)).group_by("name")
        names = sorted(n for n, k in counts.items() if k >= 2)
        found = by_names(True, names)
    else:
        found = list(ctx.caches(filter=dict(base, found=True)).only(*FIELDS))
        names = sorted({c["name"] for c in found})
    return found, by_names(False, names)


@filter(
    name="name-twin",
    display=gettext_lazy("Name twin"),
    description=gettext_lazy(
        "Unfound caches that share their exact name with another cache at least the minimum "
        "distance away and by a different owner. Adventure Labs are excluded."
    ),
    params=[_MODE, _MIN_KM, _INCLUDE_OC],
)
def name_twin_filter(params, ctx):
    found, unfound = _planner_caches(ctx, params)
    return planner_codes(found, unfound, mode=params["mode"], min_km=params["min_km"])


def _fmt_km(d: float) -> str:
    return f"{d:.0f}" if d >= 10 else f"{d:.1f}"


def _reason_text(p: Pair) -> str:
    labels = {REASON_DISTANCE: _("closer than the minimum distance"), REASON_OWNER: _("same owner")}
    return ", ".join(labels[r] for r in p.reasons)


def twin_rows(result: TwinResult) -> list[dict]:
    """Rows in the layout of the GC4EH58 listing: the anchor of each cluster
    unnumbered, every further cache numbered with its distance to the anchor."""
    rows = []
    number = 0
    for cluster in result.clusters:
        for i, node in enumerate(cluster.nodes):
            if i:
                number += 1
            notes = []
            if node.merged_codes:
                notes.append(_("unfused duplicate: %(codes)s") % {"codes": ", ".join(node.merged_codes)})
            if i == 0 and cluster.owner_by_name:
                notes.append(_("owner compared by name"))
            rows.append({
                "#": number if i else "",
                "Code": node.code,
                _("Name"): node.name,
                _("Type"): node.rep.get("cache_type") or "",
                _("Owner"): node.rep.get("owner") or "",
                "km": _fmt_km(cluster.distance_to_anchor(node)) if i else "–",
                _("Found"): node.found_date.isoformat() if node.found_date else "",
                _("Note"): "; ".join(notes),
            })
    return rows


@tool(
    name="name-twins-report",
    display=gettext_lazy("Name twins report"),
    description=gettext_lazy(
        "Twin clusters among your finds: caches with exactly the same name, at least the minimum "
        "distance apart and by different owners. A cluster of n caches counts n − 1 pairs."
    ),
    params=[_MIN_KM, _INCLUDE_OC],
)
def name_twins_report(params, ctx):
    caches = ctx.caches(filter=dict(candidate_filter(params["include_oc"]), found=True)).only(*FIELDS)
    result = find_twin_clusters(caches, min_km=params["min_km"])

    ctx.report_markdown(
        _("**%(pairs)d** twin pairs in **%(clusters)d** clusters (minimum distance %(km)s km).") % {
            "pairs": result.pair_count, "clusters": len(result.clusters), "km": params["min_km"],
        },
        title=_("Summary"),
    )
    ctx.report_table(twin_rows(result), title=_("Twins"))
    if result.excluded:
        ctx.report_table(
            [
                {
                    _("Name"): p.a.name, "Code": p.a.code, _("Twin candidate"): p.b.code,
                    "km": _fmt_km(p.distance_km), _("Reason"): _reason_text(p),
                }
                for p in result.excluded
            ],
            title=_("Same name, but not a valid pair"),
        )
    if result.clusters:
        ctx.report_filter(codes=result.codes, label=_("Name twins"))


def _unfound_pair_gain(hits: list[PlannerHit], min_km: float) -> int:
    """Pairs gained by finding every candidate of the ``unfound_pair`` mode:
    per name, each linked group of n candidates adds n − 1 pairs."""
    groups = defaultdict(list)
    for h in hits:
        groups[h.node.name].append(h.node)
    gain = 0
    for nodes in groups.values():
        parent = list(range(len(nodes)))

        def find(i, parent=parent):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for i in range(len(nodes)):
            for j in range(i + 1, len(nodes)):
                if pair_test(nodes[i], nodes[j], min_km=min_km).valid:
                    parent[find(i)] = find(j)
        gain += len(nodes) - len({find(i) for i in range(len(nodes))})
    return gain


@tool(
    name="name-twin-planner",
    display=gettext_lazy("Name twin planner"),
    description=gettext_lazy(
        "Unfound caches that would add twin pairs, with the cache each one twins with. "
        "Use “Show in list / map” to combine the result with other filters, e.g. distance."
    ),
    params=[_MODE, _MIN_KM, _INCLUDE_OC],
)
def name_twin_planner(params, ctx):
    found, unfound = _planner_caches(ctx, params)
    hits = planner_hits(found, unfound, mode=params["mode"], min_km=params["min_km"])

    if params["mode"] == MODE_COMPLETES:
        summary = _(
            "**%(n)d** unfound caches would each complete a twin with one of your finds — "
            "every one you find adds one pair."
        ) % {"n": len(hits)}
    else:
        summary = _(
            "**%(n)d** unfound caches form twins only among themselves — finding all of them "
            "would add **%(pairs)d** pairs (two finds per pair)."
        ) % {"n": len(hits), "pairs": _unfound_pair_gain(hits, params["min_km"])}
    ctx.report_markdown(summary, title=_("Summary"))

    rows = []
    for h in hits:
        rep = h.node.rep
        nearest = h.partners[0]
        partners = [p.b.code for p in h.partners]
        rows.append({
            "Code": h.node.code,
            _("Name"): rep["name"],
            _("Type"): rep.get("cache_type") or "",
            _("Owner"): rep.get("owner") or "",
            _("Twin with"): ", ".join(partners[:3]) + (" …" if len(partners) > 3 else ""),
            _("Twin owner"): nearest.b.rep.get("owner") or "",
            "km": _fmt_km(nearest.distance_km),
            _("Note"): _("owner compared by name") if nearest.owner_by_name else "",
        })
    ctx.report_table(rows, title=_("Candidates"))
    if hits:
        ctx.report_filter(
            codes=[code for h in hits for code in h.node.codes],
            label=_("Name twin planner"),
        )
