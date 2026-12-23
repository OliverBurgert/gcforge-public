"""Report blocks produced by ``ctx.report_*`` (docs/plugin-architecture.md §8).

Each block can be serialised (``to_dict`` / ``report_from_dict``) so a
background run can store its result in ``PluginState`` under ``_last_report``.
"""
from __future__ import annotations

import secrets
import shutil
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlencode

SNAPSHOT_PREFIX = "Plugin: "
FILE_MAX_AGE_S = 24 * 3600


@dataclass
class TableReport:
    kind = "table"
    title: str | None
    columns: list[str]
    rows: list[list]
    code_column: int | None = None

    @classmethod
    def build(cls, rows, *, columns=None, title=None) -> "TableReport":
        rows = list(rows or [])
        if columns is None:
            columns = []
            for r in rows:
                for k in r:
                    if k not in columns:
                        columns.append(k)
        columns = [str(c) for c in columns]
        table = [[_jsonable(r.get(c, "")) for c in columns] for r in rows]
        code_col = next((i for i, c in enumerate(columns) if c.lower() == "code"), None)
        return cls(title=_str(title), columns=columns, rows=table, code_column=code_col)

    def as_records(self) -> list[dict]:
        return [
            dict(zip(self.columns, (str(v) if v is not None else "" for v in row), strict=True))
            for row in self.rows
        ]


@dataclass
class MarkdownReport:
    kind = "markdown"
    title: str | None
    source: str
    html: str

    @classmethod
    def build(cls, md: str, *, title=None) -> "MarkdownReport":
        from markdown_it import MarkdownIt

        renderer = MarkdownIt("commonmark", {"html": False}).enable("table")
        return cls(title=_str(title), source=str(md), html=renderer.render(str(md)))


@dataclass
class HtmlReport:
    kind = "html"
    title: str | None
    html: str


@dataclass
class FilterReport:
    kind = "filter"
    label: str
    tree: dict
    saved_name: str
    list_url: str
    count: int | None = None

    @classmethod
    def build(cls, entry, *, codes=None, tree=None, label: str) -> "FilterReport":
        from django.urls import reverse

        from geocaches.filtering.filter_expr import Group, validate_depth
        from geocaches.models import SavedFilter

        if (codes is None) == (tree is None):
            raise ValueError("report_filter needs exactly one of codes= or tree=")
        count = None
        if codes is not None:
            codes = sorted({str(c) for c in codes if c})
            count = len(codes)
            tree = {"g": "and", "c": [{"f": "code", "op": "in_list", "v": codes}]}
        group = Group.from_dict(tree)
        validate_depth(group)

        # Snapshot stored server-side as a saved filter (a URL can't carry
        # thousands of codes); replaced on the next run with the same label.
        name = (SNAPSHOT_PREFIX + str(label))[:100]
        SavedFilter.objects.update_or_create(name=name, defaults={"tree": group.to_dict()})
        list_url = reverse("geocaches:list") + "?" + urlencode({"f": name})
        return cls(label=str(label), tree=group.to_dict(), saved_name=name, list_url=list_url, count=count)


def files_dir() -> Path:
    from django.conf import settings

    return Path(settings.DATA_DIR) / "plugin_files"


def _cleanup_files() -> None:
    root = files_dir()
    if not root.is_dir():
        return
    cutoff = time.time() - FILE_MAX_AGE_S
    for d in root.iterdir():
        try:
            if d.is_dir() and d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


@dataclass
class FileReport:
    kind = "file"
    filename: str
    content_type: str
    token: str
    size: int

    @classmethod
    def build(cls, entry, payload, *, filename: str, content_type: str) -> "FileReport":
        """Store ``payload`` (bytes, str or a path) for download for 24 hours."""
        _cleanup_files()
        filename = Path(str(filename)).name or "download"
        token = secrets.token_hex(12)
        target_dir = files_dir() / token
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / filename
        if isinstance(payload, (bytes, bytearray)):
            target.write_bytes(bytes(payload))
        elif isinstance(payload, str):
            target.write_bytes(payload.encode("utf-8"))  # no newline translation on Windows
        elif isinstance(payload, Path):
            shutil.copyfile(payload, target)
        else:
            raise TypeError("report_file payload must be bytes, str or pathlib.Path")
        return cls(filename=filename, content_type=content_type, token=token, size=target.stat().st_size)

    @property
    def url(self) -> str:
        from django.urls import reverse

        return reverse("plugins:file", args=[self.token, self.filename])


_KINDS = {c.kind: c for c in (TableReport, MarkdownReport, HtmlReport, FilterReport, FileReport)}


def to_dict(report) -> dict:
    return {"kind": report.kind, **asdict(report)}


def report_from_dict(data: dict):
    data = dict(data)
    cls = _KINDS[data.pop("kind")]
    return cls(**data)


def _str(v):
    return None if v is None else str(v)


def _jsonable(v):
    """Table cells must survive a JSON round trip (background runs)."""
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return str(v)
