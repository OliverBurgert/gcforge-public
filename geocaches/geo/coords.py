"""
Coordinate parsing and formatting utilities.

Supported display formats:
  dd   — Decimal Degrees:        48.303150  8.981267
  dmm  — Degrees Decimal Minutes: N 48° 18.189  E 8° 58.876
  dms  — Degrees Minutes Seconds: N 48° 18' 11.3"  E 8° 58' 52.6"

Accepted input formats (parser is format-agnostic):
  48.303150                   plain decimal
  N 48 18.189                 DMM with hemisphere prefix
  N 48° 18.189'               DMM with symbols
  N 48° 18' 11.34"            DMS with symbols
  48 18.189 N                 hemisphere suffix also accepted
  N 48º 18.189´               look-alike symbols (º ˚ ′ ´ ` ’ ″ ” ...) too
  N 48 18,189                 decimal comma

Hemisphere letters are always N/S/E/W. Local variants are deliberately not read:
"O" is east in German and Dutch but west in French, Spanish and Italian, and "S"
is north in Czech, so guessing could silently pick the wrong side of the planet.
"""

import re
from typing import Optional


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

def _dd_parts(deg: float, pos: str, neg: str) -> tuple[str, float]:
    hemisphere = pos if deg >= 0 else neg
    return hemisphere, abs(deg)


def format_dd(lat: float, lon: float) -> tuple[str, str]:
    return f"{lat:.6f}", f"{lon:.6f}"


# Both round first and split afterwards; the other way round, the last digit
# rounds up to "60.000'" instead of carrying over.
def format_dmm(lat: float, lon: float) -> tuple[str, str]:
    def _fmt(deg: float, pos: str, neg: str) -> str:
        h, d = _dd_parts(deg, pos, neg)
        degrees, thousandths = divmod(round(d * 60_000), 60_000)
        return f"{h} {degrees:02d}° {thousandths / 1000:06.3f}'"
    return _fmt(lat, "N", "S"), _fmt(lon, "E", "W")


def format_dms(lat: float, lon: float) -> tuple[str, str]:
    def _fmt(deg: float, pos: str, neg: str) -> str:
        h, d = _dd_parts(deg, pos, neg)
        minutes, tenths = divmod(round(d * 36_000), 600)
        degrees, minutes = divmod(minutes, 60)
        return f"{h} {degrees:02d}° {minutes:02d}' {tenths / 10:04.1f}\""
    return _fmt(lat, "N", "S"), _fmt(lon, "E", "W")


def format_coords(lat: float, lon: float, fmt: str = "dd") -> tuple[str, str]:
    """Format a lat/lon pair into the chosen display format."""
    if fmt == "dmm":
        return format_dmm(lat, lon)
    if fmt == "dms":
        return format_dms(lat, lon)
    return format_dd(lat, lon)


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

_HEMI_RE = re.compile(
    r'^([NSEWnsew])\s*(.*?)\s*$|^(.*?)\s*([NSEWnsew])\s*$'
)
# Pasted coordinates often use look-alikes of the plain ° ' " symbols. Keep in
# sync with the character classes in static/js/gcf-common.js.
_DEGREE_SYMBOLS = "°º˚"
_MINUTE_SYMBOLS = "'′´`‘’ʼʹ"
_SECOND_SYMBOLS = '"″“”˝'
_SPLIT_RE = re.compile(f"[{_DEGREE_SYMBOLS}{_MINUTE_SYMBOLS}{_SECOND_SYMBOLS}\\s,]+")
# A comma between digits is a decimal separator; with a space after it, a field separator.
_DECIMAL_COMMA_RE = re.compile(r"(?<=\d),(?=\d)")


def parse_coordinate(s: str) -> Optional[float]:
    """
    Parse a single coordinate string (latitude or longitude) to decimal degrees.

    Accepts:
      48.303150                plain decimal (positive = N/E)
      -48.303150               plain decimal (negative = S/W)
      N 48 18.189              DMM hemisphere-prefix
      N 48° 18.189'            DMM with symbols
      N 48° 18' 11.34"         DMS with symbols
      48 18.189 N              hemisphere-suffix
    """
    s = _DECIMAL_COMMA_RE.sub(".", s.strip())
    if not s:
        return None

    # Plain float
    try:
        return float(s)
    except ValueError:
        pass

    # Detect hemisphere
    negative = False
    m = _HEMI_RE.match(s)
    if m:
        if m.group(1):            # prefix hemisphere
            hemi = m.group(1).upper()
            body = m.group(2)
        else:                     # suffix hemisphere
            hemi = m.group(4).upper()
            body = m.group(3)
        negative = hemi in ("S", "W")
    else:
        body = s

    # Strip degree/minute/second symbols and split
    parts = [p for p in _SPLIT_RE.split(body) if p]

    if not 1 <= len(parts) <= 3:
        return None
    try:
        degrees, *subdivisions = [float(p) for p in parts]
    except ValueError:
        return None
    # 60 itself stays valid: rounding formatters, ours included, can print 60.000.
    if not all(0 <= x <= 60 for x in subdivisions):
        return None

    v = degrees + sum(x / 60 ** (i + 1) for i, x in enumerate(subdivisions))
    return -v if negative else v


def parse_lat_lon(lat_str: str, lon_str: str) -> Optional[tuple[float, float]]:
    """Parse two coordinate strings; return (lat, lon) or None on error."""
    lat = parse_coordinate(lat_str)
    lon = parse_coordinate(lon_str)
    if lat is None or lon is None:
        return None
    if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
        return None
    return lat, lon
