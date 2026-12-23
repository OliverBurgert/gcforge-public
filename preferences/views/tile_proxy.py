import logging

import requests
from django.http import HttpResponse
from django.views.decorators.cache import cache_control

logger = logging.getLogger(__name__)

# memomaps.de sends no Access-Control-Allow-Origin header, and MapLibre loads
# raster tiles via fetch(), so the browser blocks them cross-origin. We serve
# them same-origin instead. Browser caching (below) keeps upstream load low.
_UPSTREAM = "https://tileserver.memomaps.de/tilegen/{z}/{x}/{y}.png"
_MAX_ZOOM = 18
_UA = "GCForge/0.1 (+https://github.com/OliverBurgert/gcforge-public)"


@cache_control(max_age=86400)
def oepnv_tile(request, z, x, y):
    """GET: proxy one OPNVKarte (memomaps.de) raster tile."""
    if z > _MAX_ZOOM or x >= 2 ** z or y >= 2 ** z:
        return HttpResponse(status=404)
    try:
        resp = requests.get(_UPSTREAM.format(z=z, x=x, y=y),
                            headers={"User-Agent": _UA}, timeout=10)
    except requests.RequestException as exc:
        logger.warning("OPNV tile fetch failed: %s", exc)
        return HttpResponse(status=502)
    if resp.status_code != 200:
        return HttpResponse(status=resp.status_code if resp.status_code in (404, 429) else 502)
    return HttpResponse(resp.content, content_type="image/png")
