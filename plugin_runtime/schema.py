"""Plugin parameter schema: validation at decoration time, value coercion at
run time (docs/plugin-architecture.md §2, §15 step 3).

A parameter is a dict::

    {"name": "min_km", "type": "float", "label": "Min. distance (km)", "default": 1.0}

Types: ``str``, ``int``, ``float``, ``bool``, ``choice`` (needs ``choices``:
a list of values or of ``(value, label)`` pairs). Optional keys: ``help``,
``min``, ``max``.
"""
from __future__ import annotations

from collections.abc import Mapping

TYPES = ("str", "int", "float", "bool", "choice")


class ParamError(ValueError):
    pass


def _choice_pairs(param: dict) -> list[tuple]:
    out = []
    for c in param.get("choices") or []:
        if isinstance(c, (list, tuple)) and len(c) == 2:
            out.append((c[0], c[1]))
        else:
            out.append((c, c))
    return out


def validate_schema(schema: list[dict], *, where: str) -> None:
    """Raise ``PluginRegistrationError`` for a malformed schema."""
    from .registry import PluginRegistrationError

    seen = set()
    for p in schema:
        if not isinstance(p, dict) or not p.get("name"):
            raise PluginRegistrationError(f"{where}: every param needs a 'name'")
        if p["name"] in seen:
            raise PluginRegistrationError(f"{where}: duplicate param {p['name']!r}")
        seen.add(p["name"])
        if p.get("type", "str") not in TYPES:
            raise PluginRegistrationError(
                f"{where}: param {p['name']!r} has unknown type {p.get('type')!r} (use one of {TYPES})"
            )
        if p.get("type") == "choice" and not _choice_pairs(p):
            raise PluginRegistrationError(f"{where}: choice param {p['name']!r} needs 'choices'")


def choices(param: dict) -> list[tuple]:
    return _choice_pairs(param)


def defaults(schema: list[dict]) -> dict:
    return {p["name"]: p.get("default") for p in schema}


def coerce(schema: list[dict], raw: Mapping | None, *, form: bool = False) -> tuple[dict, dict]:
    """Turn raw input into typed values.

    ``form=True`` reads an HTML form (strings; an unchecked checkbox is
    absent). Otherwise ``raw`` is JSON-ish (an fx condition's ``v``).
    Missing values fall back to the param default. Returns ``(values, errors)``
    where ``errors`` maps param name → message.
    """
    from django.utils.translation import gettext as _

    raw = raw or {}
    values: dict = {}
    errors: dict = {}
    for p in schema:
        name = p["name"]
        ptype = p.get("type", "str")
        default = p.get("default")

        if ptype == "bool":
            if form:
                values[name] = str(raw.get(name, "")).lower() in ("on", "true", "1", "yes")
            else:
                values[name] = bool(raw[name]) if name in raw else bool(default)
            continue

        v = raw.get(name)
        if v is None or (isinstance(v, str) and v.strip() == ""):
            values[name] = default
            continue

        try:
            if ptype == "int":
                values[name] = int(str(v).strip()) if not isinstance(v, int) else v
            elif ptype == "float":
                values[name] = float(str(v).strip().replace(",", ".")) if not isinstance(v, (int, float)) else float(v)
            elif ptype == "choice":
                allowed = {str(c[0]): c[0] for c in _choice_pairs(p)}
                if str(v) not in allowed:
                    raise ParamError(_("Not a valid choice."))
                values[name] = allowed[str(v)]
            else:
                values[name] = str(v)
        except (TypeError, ValueError) as exc:
            errors[name] = str(exc) if isinstance(exc, ParamError) else _("Enter a valid number.")
            values[name] = default
            continue

        if ptype in ("int", "float"):
            lo, hi = p.get("min"), p.get("max")
            if lo is not None and values[name] < lo:
                errors[name] = _("Must be at least %(min)s.") % {"min": lo}
            elif hi is not None and values[name] > hi:
                errors[name] = _("Must be at most %(max)s.") % {"max": hi}
    return values, errors
