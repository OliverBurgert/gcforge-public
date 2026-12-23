"""Plugin discovery (docs/plugin-architecture.md §5).

Bundled plugins are the real package ``bundled_plugins`` (its parent directory
is put on ``sys.path`` if needed, which covers the PyInstaller bundle), so user
plugins can ``import bundled_plugins.<mod>`` as a library. User plugins are
imported under the synthetic package ``gcforge_user_plugins`` whose
``__path__`` points at the user directory, so they never shadow real modules.
"""
from __future__ import annotations

import importlib
import logging
import sys
import traceback
import types
from pathlib import Path

from . import registry

logger = logging.getLogger(__name__)

BUNDLED_PACKAGE = "bundled_plugins"
USER_PACKAGE = "gcforge_user_plugins"


def _module_names(directory: Path) -> list[str]:
    names = []
    for child in sorted(directory.iterdir(), key=lambda p: p.name.lower()):
        if child.name.startswith(("_", ".")):
            continue
        if child.is_file() and child.suffix == ".py":
            names.append(child.stem)
        elif child.is_dir() and (child / "__init__.py").is_file():
            names.append(child.name)
    return names


def _ensure_bundled_package(directory: Path) -> bool:
    parent = str(directory.parent)
    if parent not in sys.path:
        sys.path.append(parent)
    try:
        pkg = importlib.import_module(BUNDLED_PACKAGE)
    except ImportError as exc:
        logger.error("Bundled plugins package not importable from %s: %s", directory, exc)
        return False
    if Path(pkg.__path__[0]).resolve() != directory.resolve():
        logger.error("'%s' resolves to %s, expected %s", BUNDLED_PACKAGE, pkg.__path__[0], directory)
        return False
    return True


def _ensure_user_package(directory: Path) -> None:
    pkg = sys.modules.get(USER_PACKAGE)
    if pkg is None:
        pkg = types.ModuleType(USER_PACKAGE)
        pkg.__doc__ = "Synthetic package holding GCForge user plugins."
        sys.modules[USER_PACKAGE] = pkg
    pkg.__path__ = [str(directory)]
    pkg.__package__ = USER_PACKAGE


def load_directory(directory: Path | None, origin: registry.Origin) -> list[str]:
    """Import every plugin module in ``directory``; return the module names
    that loaded. Import errors are recorded, never raised."""
    if directory is None:
        return []
    directory = Path(directory)
    if not directory.is_dir():
        return []

    if origin == "bundled":
        if not _ensure_bundled_package(directory):
            return []
        package = BUNDLED_PACKAGE
    else:
        _ensure_user_package(directory)
        package = USER_PACKAGE

    loaded = []
    for mod in _module_names(directory):
        qualified = f"{package}.{mod}"
        path = directory / mod
        with registry.loading(origin, qualified):
            try:
                if qualified in sys.modules:
                    importlib.reload(sys.modules[qualified])
                else:
                    importlib.import_module(qualified)
            except Exception as exc:
                missing = exc.name if isinstance(exc, ModuleNotFoundError) else ""
                logger.exception("Plugin module %s failed to load", qualified)
                registry.add_error(registry.DiscoveryError(
                    origin=origin, module=qualified, path=str(path),
                    message=f"{type(exc).__name__}: {exc}",
                    traceback=traceback.format_exc(),
                    missing_module=missing or "",
                ))
                continue
        loaded.append(qualified)
    return loaded


def discover_plugins(bundled_dir: Path | None, user_dir: Path | None) -> None:
    """Load bundled plugins first, then user plugins (which may override)."""
    if user_dir is not None:
        try:
            Path(user_dir).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            logger.warning("Cannot create user plugin directory %s: %s", user_dir, exc)
    load_directory(bundled_dir, "bundled")
    load_directory(user_dir, "user")
    logger.info(
        "Plugins loaded: %d registered, %d discovery error(s)",
        len(registry.all_entries()), len(registry.errors()),
    )
