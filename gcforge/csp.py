"""Content Security Policy, shared by both settings files.

Sent as report-only: the browser blocks nothing, but reports to
``views/csp_report.py``, which writes to gcforge.log. Inline scripts are still
allowed because the templates use inline event handlers.
"""
from django.utils.csp import CSP

# Map tiles, styles and address search, fetched by the browser itself.
_MAP_HOSTS = [
    "https://tiles.openfreemap.org",
    "https://tile.openstreetmap.org",
    "https://*.tile.opentopomap.org",
    "https://*.tiles.openrailwaymap.org",
    "https://server.arcgisonline.com",
    "https://nominatim.openstreetmap.org",
]

# Connecting an account posts a form that redirects to the site's OAuth page.
_OAUTH_HOSTS = [
    "https://www.opencaching.de",
    "https://opencaching.pl",
    "https://opencache.uk",
    "https://www.opencaching.nl",
    "https://www.opencaching.us",
]

POLICY = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF, CSP.UNSAFE_INLINE],
    "style-src": [CSP.SELF, CSP.UNSAFE_INLINE],
    # Cache descriptions and logs embed images from anywhere, some over http.
    "img-src": [CSP.SELF, "data:", "blob:", "https:", "http:"],
    "font-src": [CSP.SELF, "data:"],
    "connect-src": [CSP.SELF, "data:", "blob:", *_MAP_HOSTS],
    "worker-src": [CSP.SELF, "blob:"],
    "frame-src": [CSP.SELF],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.SELF],
    "form-action": [CSP.SELF, *_OAUTH_HOSTS],
    "frame-ancestors": [CSP.SELF],
    "report-uri": ["/csp-report/"],
}
