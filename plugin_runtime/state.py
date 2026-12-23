"""Per-plugin enable/disable switch, stored in the active profile's preferences."""
from __future__ import annotations

PREF_KEY = "plugins_disabled"


def disabled_keys() -> set[str]:
    from preferences.models import UserPreference
    try:
        return set(UserPreference.get(PREF_KEY, []) or [])
    except Exception:  # DB not ready (migrations, early startup)
        return set()


def is_enabled(entry) -> bool:
    return entry.key not in disabled_keys()


def set_enabled(entry, enabled: bool) -> None:
    from preferences.models import UserPreference
    keys = disabled_keys()
    if enabled:
        keys.discard(entry.key)
    else:
        keys.add(entry.key)
    UserPreference.set(PREF_KEY, sorted(keys))
