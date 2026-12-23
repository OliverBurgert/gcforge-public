"""Client-side error reports → gcforge.log (shown under Settings → Logs).

The browser posts here when something fails that the server never sees as an
error, e.g. the map giving up on a marker request after its 30 s timeout.
"""
import json
import logging

from django.http import HttpResponse, HttpResponseBadRequest
from django.views.decorators.http import require_POST

logger = logging.getLogger("geocaches.client")

_MAX_FIELD = 1000


@require_POST
def client_log(request):
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return HttpResponseBadRequest("invalid JSON")
    if not isinstance(data, dict):
        return HttpResponseBadRequest("expected an object")
    source = str(data.get("source") or "browser")[:80]
    message = str(data.get("message") or "")[:_MAX_FIELD]
    detail = str(data.get("detail") or "")[:_MAX_FIELD]
    if not message:
        return HttpResponseBadRequest("message required")
    logger.warning("Browser [%s]: %s%s", source, message, f" — {detail}" if detail else "")
    return HttpResponse(status=204)
