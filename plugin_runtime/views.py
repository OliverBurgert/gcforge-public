"""Plugin admin page and invocation views (docs/plugin-architecture.md §9)."""
from __future__ import annotations

import ast
import mimetypes
import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.http import FileResponse, Http404, HttpResponse, HttpResponseNotAllowed
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from geocaches.models import SavedFilter
from geocaches.tasks.runner import cancel_task

from . import registry, state
from .reports import SNAPSHOT_PREFIX, files_dir
from .runner import load_last_result, run_sync, start_background
from .schema import choices, coerce, defaults

EXAMPLES_DIR = Path(__file__).resolve().parent / "examples"
MAX_IMPORT_BYTES = 50 * 1024 * 1024


def _shape_label(shape: str) -> str:
    return {
        "tool": _("Tools"),
        "filter": _("Filters"),
        "cache_action": _("Cache actions"),
        "bulk_action": _("Bulk actions"),
        "export_format": _("Export formats"),
        "importer": _("Importers"),
    }.get(shape, shape)


def _param_rows(schema: list[dict], values: dict, errors: dict) -> list[dict]:
    rows = []
    for p in schema:
        rows.append({
            "name": p["name"],
            "type": p.get("type", "str"),
            "label": p.get("label") or p["name"],
            "help": p.get("help", ""),
            "value": values.get(p["name"]),
            "choices": choices(p) if p.get("type") == "choice" else [],
            "min": p.get("min"),
            "max": p.get("max"),
            "error": errors.get(p["name"], ""),
        })
    return rows


def _entry_or_404(shape: str, name: str):
    entry = registry.get(shape, name)
    if entry is None or not state.is_enabled(entry):
        raise Http404
    return entry


def _module_file(entry) -> Path | None:
    """Source file of a bundled plugin module."""
    if entry.origin != "bundled":
        return None
    rel = entry.module.split(".", 1)[-1].replace(".", os.sep)
    base = Path(settings.BUNDLED_PLUGINS_DIR)
    for candidate in (base / f"{rel}.py", base / rel / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


def _examples() -> list[dict]:
    out = []
    if not EXAMPLES_DIR.is_dir():
        return out
    for path in sorted(EXAMPLES_DIR.glob("*.py")):
        if path.name.startswith("_"):
            continue
        try:
            doc = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8"))) or ""
        except (OSError, SyntaxError):
            doc = ""
        user_dir = settings.PLUGIN_USER_DIR
        out.append({
            "file": path.name,
            "summary": doc.strip().splitlines()[0] if doc.strip() else "",
            "installed": bool(user_dir) and (Path(user_dir) / path.name).exists(),
        })
    return out


# --- admin -----------------------------------------------------------------

def plugin_admin(request):
    groups = []
    for shape in registry.SHAPES:
        entries = registry.list_by_shape(shape)
        if not entries:
            continue
        groups.append({
            "shape": shape,
            "label": _shape_label(shape),
            "entries": [
                {"entry": e, "enabled": state.is_enabled(e), "copyable": _module_file(e) is not None}
                for e in entries
            ],
        })
    context = {
        "groups": groups,
        "overridden": registry.overridden_entries(),
        "errors": registry.errors(),
        "user_dir": settings.PLUGIN_USER_DIR,
        "examples": _examples(),
        "plugins_disabled_globally": os.environ.get("GCFORGE_DISABLE_PLUGINS") == "1",
    }
    return render(request, "plugins/admin.html", context)


@require_POST
def plugin_toggle(request, shape, name):
    entry = registry.get(shape, name)
    if entry is None:
        raise Http404
    state.set_enabled(entry, request.POST.get("enabled") == "1")
    return redirect("plugins:admin")


def _copy_into_user_dir(request, source: Path) -> None:
    user_dir = settings.PLUGIN_USER_DIR
    if user_dir is None:
        messages.error(request, _("No user plugin folder is configured."))
        return
    target = Path(user_dir) / source.name
    if target.exists():
        messages.error(request, _("%(file)s already exists in your plugin folder.") % {"file": source.name})
        return
    Path(user_dir).mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    messages.success(request, _("Copied %(file)s to your plugin folder. Restart GCForge to load it.") % {
        "file": source.name,
    })


@require_POST
def plugin_copy(request, shape, name):
    """Copy a shipped plugin's source file into the user folder as a starting point."""
    entry = registry.get(shape, name)
    source = _module_file(entry) if entry else None
    if source is None:
        raise Http404
    _copy_into_user_dir(request, source)
    return redirect("plugins:admin")


@require_POST
def example_copy(request, filename):
    source = EXAMPLES_DIR / Path(filename).name
    if not source.is_file() or source.suffix != ".py":
        raise Http404
    _copy_into_user_dir(request, source)
    return redirect("plugins:admin")


@require_POST
def plugin_open_folder(request):
    path = settings.PLUGIN_USER_DIR
    if path is None:
        messages.error(request, _("No user plugin folder is configured."))
        return redirect("plugins:admin")
    os.makedirs(path, exist_ok=True)
    try:
        if sys.platform == "win32":
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except OSError as exc:
        messages.error(request, _("Could not open the folder: %(error)s") % {"error": exc})
    return redirect("plugins:admin")


@require_POST
def save_filter(request):
    """Promote a ``report_filter`` snapshot to a named saved filter."""
    snapshot = request.POST.get("snapshot", "")
    name = request.POST.get("name", "").strip()[:100]
    src = SavedFilter.objects.filter(name=snapshot).first() if snapshot.startswith(SNAPSHOT_PREFIX) else None
    if src is None or not name:
        messages.error(request, _("Could not save the filter."))
        return redirect("plugins:admin")
    SavedFilter.objects.update_or_create(name=name, defaults={"tree": src.tree})
    messages.success(request, _("Saved filter “%(name)s”.") % {"name": name})
    return redirect(reverse("geocaches:list") + "?" + urlencode({"f": name}))


# --- running plugins ---------------------------------------------------------

def _run_page(request, entry, *, args_fn, subject: str = "", back_url: str = "",
              extra: dict | None = None, after_empty=None):
    """Shared GET-form / POST-run flow for tools, cache actions, bulk actions
    and importers.

    ``args_fn(request)`` returns ``(args, errors)`` — the positional arguments
    before ``params`` (e.g. ``(cache,)``) — or raises ``Http404``.
    ``after_empty`` is where a run without any output redirects (with a flash).
    """
    if request.method not in ("GET", "POST"):
        return HttpResponseNotAllowed(["GET", "POST"])
    result = None
    task_id = ""
    form_errors: list[str] = []
    if request.method == "POST":
        values, errors = coerce(entry.params, request.POST, form=True)
        args, arg_errors = args_fn(request)
        form_errors = arg_errors
        if not errors and not arg_errors:
            if entry.async_run:
                task_id = start_background(entry, values, args=args, subject=subject)
            else:
                result = run_sync(entry, values, args=args, request=request)
                if result.only_filter:
                    return redirect(result.only_filter.list_url)
                if after_empty and not result.error and not result.reports:
                    for level, text in result.messages:
                        getattr(messages, level if level in ("info", "warning", "error") else "info")(request, text)
                    messages.success(request, _("“%(name)s” finished.") % {"name": entry.display})
                    return redirect(after_empty)
    else:
        values, errors = defaults(entry.params), {}

    context = {
        "entry": entry,
        "params": _param_rows(entry.params, values, errors),
        "result": result,
        "task_id": task_id,
        "form_errors": form_errors,
        "subject": subject,
        "back_url": back_url,
        "show_traceback": settings.DEBUG,
        **(extra or {}),
    }
    return render(request, "plugins/run.html", context)


def tool_run(request, name):
    entry = _entry_or_404("tool", name)
    return _run_page(request, entry, args_fn=lambda r: ((), []))


def cache_action_run(request, name, code):
    from .context import PluginContext, _code_of

    entry = _entry_or_404("cache_action", name)
    cache = PluginContext(entry).get_cache(code)
    if cache is None or not registry.applies_to(entry, cache):
        raise Http404
    detail = reverse("geocaches:detail", args=[_code_of(cache)])
    return _run_page(
        request, entry, args_fn=lambda r: ((cache,), []),
        subject=f"{cache['code']} · {cache['name']}", back_url=detail, after_empty=detail,
    )


def _filtered_codes(request) -> list[str]:
    from geocaches.views._common import _filtered_qs

    from .context import _code_of

    qs, _fv = _filtered_qs(request)
    return [_code_of(r) for r in qs.values("gc_code", "oc_code", "al_code")]


def bulk_action_run(request, name):
    entry = _entry_or_404("bulk_action", name)
    query = request.GET.urlencode()
    codes = _filtered_codes(request)
    back = reverse("geocaches:list") + (f"?{query}" if query else "")
    subject = _("%(n)d caches from the current filter") % {"n": len(codes)}
    return _run_page(
        request, entry, args_fn=lambda r: ((codes,), []),
        subject=subject, back_url=back, after_empty=back, extra={"query": query},
    )


def _import_source(request, entry):
    sources = entry.options["sources"]
    upload = request.FILES.get("source_file") if "file" in sources else None
    url = (request.POST.get("source_url") or "").strip() if "url" in sources else ""
    text = (request.POST.get("source_text") or "") if "text" in sources else ""
    if upload is not None:
        if upload.size > MAX_IMPORT_BYTES:
            return (), [_("The file is too large (maximum 50 MB).")]
        return (upload.read(),), []
    if url:
        if not url.lower().startswith(("http://", "https://")):
            return (), [_("Enter an http(s) URL.")]
        return (url,), []
    if text.strip():
        return (text,), []
    return (), [_("Choose a file, enter a URL or paste text to import.")]


def importer_run(request, name):
    entry = _entry_or_404("importer", name)
    return _run_page(
        request, entry, args_fn=lambda r: _import_source(r, entry),
        back_url=reverse("geocaches:list"), extra={"import_sources": entry.options["sources"],
                                                   "accept": entry.options["accept"]},
    )


def export_run(request, name):
    """Run an export over the current filter and send the file. With params,
    GET shows the form; the form posts back with the same query string."""
    entry = _entry_or_404("export_format", name)
    query = request.GET.urlencode()
    if request.method == "POST" or not entry.params:
        values, errors = coerce(entry.params, request.POST, form=True) if request.method == "POST" \
            else (defaults(entry.params), {})
        if not errors:
            result = run_sync(entry, values, args=(_filtered_codes(request),), request=request)
            if not result.error:
                payload = result.value
                if isinstance(payload, Path):
                    payload = payload.read_bytes()
                elif isinstance(payload, str):
                    payload = payload.encode("utf-8")
                if not isinstance(payload, (bytes, bytearray)):
                    result.error = _("The export plugin returned no file content.")
                else:
                    response = HttpResponse(bytes(payload), content_type=entry.options["content_type"])
                    response["Content-Disposition"] = f'attachment; filename="{entry.options["filename"]}"'
                    return response
            return render(request, "plugins/run.html", {
                "entry": entry, "params": _param_rows(entry.params, values, errors), "result": result,
                "show_traceback": settings.DEBUG, "query": query,
                "back_url": reverse("geocaches:list") + (f"?{query}" if query else ""),
            })
    else:
        values, errors = defaults(entry.params), {}
    return render(request, "plugins/run.html", {
        "entry": entry, "params": _param_rows(entry.params, values, errors), "result": None,
        "query": query, "back_url": reverse("geocaches:list") + (f"?{query}" if query else ""),
    })


def last_result(request, shape, name):
    """Stored result of the plugin's last background run."""
    entry = _entry_or_404(shape, name)
    loaded = load_last_result(entry)
    if loaded is None:
        raise Http404
    result, subject = loaded
    return render(request, "plugins/run.html", {
        "entry": entry, "params": _param_rows(entry.params, defaults(entry.params), {}),
        "result": result, "subject": subject, "show_traceback": settings.DEBUG,
        "stored_result": True, "show_form": entry.shape in ("tool", "importer"),
    })


def api_reference(request):
    from .apidoc import sections

    return render(request, "plugins/api.html", {"sections": sections()})


@require_POST
def task_cancel(request, task_id):
    cancel_task(task_id)
    return HttpResponse(status=204)


def file_download(request, token, filename):
    if not token.isalnum():
        raise Http404
    path = files_dir() / token / Path(filename).name
    if not path.is_file():
        raise Http404
    ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(path.open("rb"), as_attachment=True, filename=path.name, content_type=ctype)
