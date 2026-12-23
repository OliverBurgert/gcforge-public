# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for GCForge.

Bundles the Django app, templates, static files, and migrations into a
--onedir distribution. Run with:
  pyinstaller gcforge.spec --noconfirm
"""

from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH)

# ---------------------------------------------------------------------------
# Data files: templates, static assets, translations, migrations
# ---------------------------------------------------------------------------

datas = [
    (str(ROOT / 'templates'),                  'templates'),
    (str(ROOT / 'static'),                     'static'),
    (str(ROOT / 'locale'),                     'locale'),   # compiled .mo catalogs (LOCALE_PATHS)
    (str(ROOT / 'geocaches'  / 'migrations'),  'geocaches/migrations'),
    (str(ROOT / 'accounts'   / 'migrations'),  'accounts/migrations'),
    (str(ROOT / 'preferences'/ 'migrations'),  'preferences/migrations'),
    # Shipped plugins: loaded from source at runtime by plugin_runtime.loader,
    # never imported statically, so they travel as data files.
    (str(ROOT / 'bundled_plugins'),            'bundled_plugins'),
    (str(ROOT / 'plugin_runtime' / 'migrations'), 'plugin_runtime/migrations'),
    # Example plugins are copied, not imported (Plugins → Manage plugins…).
    (str(ROOT / 'plugin_runtime' / 'examples'),   'plugin_runtime/examples'),
]

# Production build only: collectstatic writes everything to staticfiles/ before
# PyInstaller runs, and WhiteNoise serves it at runtime. Absent in the debug build
# (collectstatic isn't run there), so guard on existence to keep the spec shared.
if (ROOT / 'staticfiles').is_dir():
    datas.append((str(ROOT / 'staticfiles'), 'staticfiles'))

# Collect data files from packages that ship their own datasets.
for _pkg in ('pycountry', 'timezonefinder'):
    _d, _b, _h = collect_all(_pkg)
    datas += _d

# ---------------------------------------------------------------------------
# Hidden imports
# ---------------------------------------------------------------------------

hiddenimports = [
    # Django template loaders
    'django.template.loaders.filesystem',
    'django.template.loaders.app_directories',
    # Django DB backend
    'django.db.backends.sqlite3',
    # Django admin template tags
    'django.contrib.admin.templatetags.log',
    'django.contrib.admin.templatetags.admin_list',
    'django.contrib.admin.templatetags.admin_modify',
    'django.contrib.admin.templatetags.admin_urls',
    # GCForge custom template tags
    'geocaches.templatetags.icon_tags',
    'geocaches.templatetags.cache_tags',
    'plugin_runtime.templatetags.plugin_tags',
    # Referenced only as dotted-path strings in settings, so PyInstaller's
    # import analysis never sees them — each crashes the bundle on startup or
    # first request if omitted:
    'gcforge.log_handlers',            # LOGGING handler class
    'gcforge.profiles',                # profile resolution (belt-and-braces — see docs/multi-profile-plan.md)
    'gcforge.bootstrap_picker',        # pre-Django first-run profile picker (belt-and-braces)
    'gcforge.restart',                 # in-session switch restart mechanics (belt-and-braces)
    'gcforge._restart_trigger',        # dev-autoreload restart trigger, only reached via settings.py's dotted-string load
    'django.middleware.csp',           # MIDDLEWARE (ContentSecurityPolicyMiddleware)
    'geocaches.middleware',            # MIDDLEWARE (FeatureGateMiddleware)
    'preferences.context_processors',  # TEMPLATES context processor
    'whitenoise.middleware',           # MIDDLEWARE (production build static serving)
    'whitenoise.storage',              # STORAGES staticfiles backend (production build)
    # stdlib modules that analysis sometimes misses
    '_strptime',
    'calendar',
    'email.mime.text',
    'email.mime.multipart',
]

# Django's own migrations (auth, contenttypes, sessions, admin)
for _app in (
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
):
    hiddenimports += collect_submodules(f'{_app}.migrations')

# Project app migrations
for _app in ('geocaches', 'accounts', 'preferences', 'plugin_runtime'):
    hiddenimports += collect_submodules(f'{_app}.migrations')

# Plugin runtime: only reached via INSTALLED_APPS / urls strings. Plugins may use
# anything it exposes, plus markdown-it for report_markdown.
hiddenimports += [m for m in collect_submodules('plugin_runtime') if '.tests' not in m]
hiddenimports += collect_submodules('markdown_it')

# pycountry / timezonefinder hidden imports collected above
for _pkg in ('pycountry', 'timezonefinder'):
    _, _, _h = collect_all(_pkg)
    hiddenimports += _h

# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------

a = Analysis(
    ['gcforge_launcher.py'],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'matplotlib', 'IPython', 'notebook'],
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='GCForge',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,   # keep console visible in beta so errors are readable
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='GCForge',
)
