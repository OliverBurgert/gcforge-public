"""Content Security Policy violations reported by the browser → gcforge.log."""
import json
import logging
from urllib.parse import urlsplit

from django.http import HttpResponse, HttpResponseBadRequest
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

logger = logging.getLogger("geocaches.client")

_MAX_SEEN = 200
_seen: set[tuple[str, str, str]] = set()


def _short(value) -> str:
    """A URL without its query, which can hold search terms or tokens."""
    return str(value or "").split("?")[0].split("#")[0][:200]


# The browser sends these on its own, so without a CSRF token.
@csrf_exempt
@require_POST
def csp_report(request):
    try:
        report = json.loads(request.body)["csp-report"]
        directive = str(report.get("effective-directive") or report.get("violated-directive") or "?")[:80]
    except (ValueError, KeyError, TypeError, AttributeError):
        return HttpResponseBadRequest("invalid report")
    source = _short(report.get("source-file"))
    if "-extension" in urlsplit(source).scheme:
        return HttpResponse(status=204)  # a browser add-on, not GCForge
    blocked = _short(report.get("blocked-uri"))
    page = urlsplit(_short(report.get("document-uri"))).path
    # Every page load repeats the same violation; one line per run is enough.
    key = (directive, urlsplit(blocked).netloc or blocked, source or page)
    if key not in _seen and len(_seen) < _MAX_SEEN:
        _seen.add(key)
        logger.warning(
            "CSP: %s would block %r on %r (%r:%s)",
            directive, blocked, page, source, str(report.get("line-number") or "?")[:10],
        )
    return HttpResponse(status=204)
