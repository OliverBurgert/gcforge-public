"""
geocaching.com reference codes <-> numeric database ids.

A GC/GL/TB/... reference code is the numeric database id written in base 31
(alphabet ``0123456789ABCDEFGHJKMNPQRTVWXYZ``) plus a fixed offset; very old ids
below 65536 are plain hex instead (``GC1A2B``).  See
``docs/reference/geocaching-com.md`` section 6.

``Log.source_id`` for GC logs is always the **numeric** log id: GPX files, GSAK
and the website's logbook endpoint hand it out that way, and the partner API's
``GL...`` reference codes are converted on the way in with ``canonical_gc_log_id``.
A log keeps its id when its type, date or text is edited, so equality of ids is
the only match key needed -- no date/user/type heuristics.

Stdlib-only; the migrations import it too.
"""
from __future__ import annotations

_ALPHABET = "0123456789ABCDEFGHJKMNPQRTVWXYZ"
_HEX = frozenset("0123456789ABCDEF")
_OFFSET = 411120  # 16 * 31**3 - 65536: base 31 continues at G000 after hex FFFF


def id_to_ref(n: int, prefix: str = "GL") -> str:
    """Numeric id -> reference code (``823851374`` -> ``GLXRG59P``)."""
    if n < 65536:
        return prefix + format(n, "X")
    n += _OFFSET
    out = ""
    while n:
        out = _ALPHABET[n % 31] + out
        n //= 31
    return prefix + out


def ref_to_id(code: str) -> int:
    """Reference code -> numeric id. Raises ``ValueError`` on malformed input."""
    body = (code or "")[2:].upper()
    if not body:
        raise ValueError(f"not a reference code: {code!r}")
    if len(body) <= 4 and set(body) <= _HEX:
        return int(body, 16)
    n = 0
    for ch in body:
        idx = _ALPHABET.find(ch)
        if idx < 0:
            raise ValueError(f"not a reference code: {code!r}")
        n = n * 31 + idx
    return n - _OFFSET


def canonical_gc_log_id(source_id: str) -> str:
    """The numeric form of a GC log id: ``GL...`` codes are converted, anything
    else (already numeric, empty) is returned unchanged."""
    if source_id and source_id[:2].upper() == "GL":
        try:
            return str(ref_to_id(source_id))
        except ValueError:
            return source_id
    return source_id
