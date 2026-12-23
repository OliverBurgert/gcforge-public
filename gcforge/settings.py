"""
Django settings for GCForge — public / packaged build.

Replaces gcforge/settings.py in the public repo.
Do NOT commit this file to the public repo — it is copied there by prepare_publish.sh.
"""

import os
import secrets
import sys
from pathlib import Path

import gcforge.profiles as _profiles
from gcforge.csp import POLICY as SECURE_CSP_REPORT_ONLY  # noqa: F401 — a Django setting

# APP_DIR: where bundled app files live (templates, static, migrations).
# The launcher sets GCFORGE_APP_DIR to sys._MEIPASS when running as a
# PyInstaller bundle, otherwise falls back to the project root.
if os.environ.get('GCFORGE_APP_DIR'):
    BASE_DIR = Path(os.environ['GCFORGE_APP_DIR'])
else:
    BASE_DIR = Path(__file__).resolve().parent.parent

# DATA_DIR: user-writable directory for database, logs, and backups.
# The launcher sets GCFORGE_DATA_DIR; default is ~/.gcforge.
DATA_DIR = Path(os.environ.get('GCFORGE_DATA_DIR', Path.home() / '.gcforge'))
DATA_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Secret key — generated once, stored in user's home directory
# ---------------------------------------------------------------------------

def _load_or_create_secret_key() -> str:
    key_path = Path.home() / ".gcforge" / "secret_key"
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if key_path.exists():
        return key_path.read_text(encoding="utf-8").strip()
    key = secrets.token_urlsafe(50)
    key_path.write_text(key, encoding="utf-8")
    return key


SECRET_KEY = _load_or_create_secret_key()

# ---------------------------------------------------------------------------
# Core settings
# ---------------------------------------------------------------------------

# Dual-build flag. The debug release keeps DEBUG=True so runserver serves static
# files straight from the source tree and testers get full error pages. CI flips
# this single line to `DEBUG = False` for the production release (see
# .github/configure_build.py), which activates the WhiteNoise static pipeline
# wired below. Keep this line exactly `DEBUG = True` so the CI rewrite can find it.
DEBUG = True
ALLOWED_HOSTS = ['127.0.0.1', 'localhost']

# GC API is not available in the public build.
HAS_GC_API = False

# Same as the dev settings: under the test runner, background tasks run inline so
# they cannot race the in-memory test DB. Always False for the launcher.
TASKS_RUN_SYNC = "test" in sys.argv or "pytest" in sys.modules


def _resolve_database_path():
    """Resolve active database: env var > config file > default (DATA_DIR). See gcforge/profiles.py."""
    return _profiles.resolve_database_path(BASE_DIR, DATA_DIR, os.environ)


# ---------------------------------------------------------------------------
# Application definition
# ---------------------------------------------------------------------------

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'geocaches',
    'accounts',
    'preferences',
    'plugin_runtime',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.middleware.csp.ContentSecurityPolicyMiddleware',
    # Production build (DEBUG=False): WhiteNoise serves the collected static files,
    # since runserver no longer does. Omitted in the debug build, where runserver's
    # staticfiles handler serves from the source tree.
    *(['whitenoise.middleware.WhiteNoiseMiddleware'] if not DEBUG else []),
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'geocaches.middleware.FeatureGateMiddleware',
]

ROOT_URLCONF = 'gcforge.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'preferences.context_processors.forging_scope',
            ],
        },
    },
]

WSGI_APPLICATION = 'gcforge.wsgi.application'

DATA_UPLOAD_MAX_NUMBER_FIELDS = 10000

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': _resolve_database_path(),
        'OPTIONS': {
            'timeout': 30,
        },
    }
}

DATABASES_DIR = DATA_DIR / 'databases'

FIELDNOTES_DIR = DATA_DIR / 'fieldnotes'

# Plugins (docs/plugin-architecture.md §5): shipped plugins live in the app
# tree (bundled into the build), user plugins under DATA_DIR. The test runner
# loads no user plugins.
BUNDLED_PLUGINS_DIR = BASE_DIR / 'bundled_plugins'
PLUGIN_USER_DIR = None if TASKS_RUN_SYNC else DATA_DIR / 'plugins'

# ---------------------------------------------------------------------------
# SQLite custom functions + WAL mode
# ---------------------------------------------------------------------------

def _haversine_km(lat1, lon1, lat2, lon2):
    # Same lazy delegation as the dev settings: one formula, in geocaches.geo.
    if None in (lat1, lon1, lat2, lon2):
        return None
    from geocaches.geo import haversine_km
    return haversine_km(lat1, lon1, lat2, lon2)


def _bearing_deg(lat1, lon1, lat2, lon2):
    if None in (lat1, lon1, lat2, lon2):
        return None
    from geocaches.geo import bearing_deg
    return bearing_deg(lat1, lon1, lat2, lon2)


def _configure_sqlite(sender, connection, **kwargs):
    if connection.vendor == 'sqlite':
        connection.connection.create_function('haversine_km', 4, _haversine_km)
        connection.connection.create_function('bearing_deg', 4, _bearing_deg)
        connection.cursor().execute('PRAGMA journal_mode=WAL;')
        connection.cursor().execute('PRAGMA synchronous=NORMAL;')
        connection.cursor().execute('PRAGMA busy_timeout=30000;')


from django.db.backends.signals import connection_created
connection_created.connect(_configure_sqlite)

# ---------------------------------------------------------------------------
# Password validation
# ---------------------------------------------------------------------------

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# ---------------------------------------------------------------------------
# Internationalisation
# ---------------------------------------------------------------------------

LANGUAGE_CODE = 'en'

LANGUAGES = [
    ('en', 'English'),
    ('de', 'Deutsch'),
]

LOCALE_PATHS = [BASE_DIR / 'locale']

TIME_ZONE = 'Europe/Berlin'
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static files
# ---------------------------------------------------------------------------

STATIC_URL = 'static/'
STATICFILES_DIRS = [BASE_DIR / "static"]

# Production build only: `collectstatic` (run in CI) gathers all static files into
# STATIC_ROOT and WhiteNoise serves them from there. Non-manifest compressed
# storage keeps it robust — no cross-file hash post-processing that could trip over
# url() references in vendored CSS, and cache-busting has little value for a
# localhost app. The debug build never runs collectstatic and ignores STATIC_ROOT.
STATIC_ROOT = BASE_DIR / 'staticfiles'
if not DEBUG:
    STORAGES = {
        'default': {
            'BACKEND': 'django.core.files.storage.FileSystemStorage',
        },
        'staticfiles': {
            'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage',
        },
    }

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

LOG_DIR = DATA_DIR / 'logs'
LOG_DIR.mkdir(exist_ok=True)

BACKUP_DIR = DATA_DIR / 'backups'
BACKUP_DIR.mkdir(exist_ok=True)
BACKUP_ROTATE_COUNT = 5

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'gcforge': {
            'format': '{asctime}  {levelname:<7}  {message}',
            'style': '{',
            'datefmt': '%Y-%m-%d %H:%M:%S',
        },
    },
    'handlers': {
        'gcforge_file': {
            'class': 'gcforge.log_handlers.CopyTruncateRotatingFileHandler',
            'filename': LOG_DIR / 'gcforge.log',
            'maxBytes': 2 * 1024 * 1024,
            'backupCount': 4,
            'formatter': 'gcforge',
            'encoding': 'utf-8',
        },
    },
    # Everything without an entry of its own, above all the tracebacks of
    # unhandled exceptions (django.request).
    'root': {'handlers': ['gcforge_file'], 'level': 'WARNING'},
    'loggers': {
        'geocaches.tasks': {'handlers': ['gcforge_file'], 'level': 'INFO', 'propagate': False},
        'geocaches.bulk_logging': {'handlers': ['gcforge_file'], 'level': 'INFO', 'propagate': False},
        'geocaches.defuse': {'handlers': ['gcforge_file'], 'level': 'INFO', 'propagate': False},
        'geocaches.delete': {'handlers': ['gcforge_file'], 'level': 'INFO', 'propagate': False},
        'geocaches.fieldnote': {'handlers': ['gcforge_file'], 'level': 'INFO', 'propagate': False},
        'plugins': {'handlers': ['gcforge_file'], 'level': 'INFO', 'propagate': False},
        # 404s are warnings; only real errors belong in the log.
        'django.request': {'level': 'ERROR'},
        'geocaches.enrichment':  {'handlers': ['gcforge_file'], 'level': 'INFO', 'propagate': False},
        'geocaches.import':      {'handlers': ['gcforge_file'], 'level': 'INFO', 'propagate': False},
        'geocaches.backup':      {'handlers': ['gcforge_file'], 'level': 'INFO', 'propagate': False},
        'geocaches.sync':        {'handlers': ['gcforge_file'], 'level': 'INFO', 'propagate': False},
        'geocaches.tasks.update':{'handlers': ['gcforge_file'], 'level': 'INFO', 'propagate': False},
        'geocaches.pq':          {'handlers': ['gcforge_file'], 'level': 'INFO', 'propagate': False},
        'geocaches.notify':      {'handlers': ['gcforge_file'], 'level': 'INFO', 'propagate': False},
        'geocaches.export':      {'handlers': ['gcforge_file'], 'level': 'INFO', 'propagate': False},
        'geocaches.image_cache': {'handlers': ['gcforge_file'], 'level': 'INFO', 'propagate': False},
        'geocaches.map': {'handlers': ['gcforge_file'], 'level': 'INFO', 'propagate': False},
        'geocaches.client': {'handlers': ['gcforge_file'], 'level': 'INFO', 'propagate': False},
    },
}

# Guarantees gcforge/_restart_trigger.py is in sys.modules and therefore
# watched by Django's dev-server StatReloader — see gcforge/restart.py.
import gcforge._restart_trigger  # noqa: F401
