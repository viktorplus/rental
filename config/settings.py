"""Project settings: secrets and environment flags are read from the .env file."""

import sys
from datetime import timedelta
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from environ import Env

from apps.common.constants import ANON_REQUESTS_PER_MINUTE, ATTEMPTS_PER_MINUTE, USER_REQUESTS_PER_MINUTE

BASE_DIR = Path(__file__).resolve().parent.parent


# The .env file sits next to manage.py and is not committed; the template is .env.example.
env = Env()
Env.read_env(BASE_DIR / '.env')
SECRET_KEY = env.str('SECRET_KEY')


DEBUG = env.bool('DEBUG', default=False)
ALLOWED_HOSTS = env.list('ALLOWED_HOSTS', default=[])


INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    'simple_history',
    'rest_framework',
    'drf_spectacular',
    # Catalog filters by query parameters: FilterSet classes and DjangoFilterBackend.
    'django_filters',
    # The refresh token blacklist: logout and rotation put tokens there; it has its own tables, hence migrate.
    'rest_framework_simplejwt.token_blacklist',

    'apps.common',
    'apps.users',
    'apps.listings',
    'apps.bookings',
    'apps.reviews',
    'apps.activity',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    # WhiteNoise serves static files (CSS and JS of the admin) from STATIC_ROOT with DEBUG=False too:
    # gunicorn does not serve them, and no nginx stands in front of it. Its place is right after SecurityMiddleware.
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    # the language of the answer: the Accept-Language header of the request, one of LANGUAGES
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    # the change history writes the user of the request as the author of each change
    'simple_history.middleware.HistoryRequestMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# The "History" page of the admin only shows past versions: returning one would save the record past the rules of the
# project (bookings ahead of a listing, one edit of a review, who verifies a landlord).
SIMPLE_HISTORY_REVERT_DISABLED = True

# manage.py test: Django's runner that refuses every network connection of a test (outside services get a fake).
TEST_RUNNER = "apps.common.tests.runner.NoNetworkTestRunner"


# Every API error goes through one handler and comes in one shape: detail, code, fields.
REST_FRAMEWORK = {
    "EXCEPTION_HANDLER": "apps.common.errors.handlers.api_exception_handler",
    # drf-spectacular builds the API schema for Swagger and ReDoc.
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    # The schema shows addresses as the code and the API table do: listings/{pk}/, not listings/{id}/.
    "SCHEMA_COERCE_PATH_PK": False,
    # Every list comes in pages by this class; a short dictionary turns pages off with pagination_class = None.
    "DEFAULT_PAGINATION_CLASS": "apps.common.paginators.DefaultPagination",
    # Who came: the access token from the "Authorization: Bearer <token>" header.
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    # Login is needed by default (no token: 401); open addresses set AllowAny themselves.
    # A forgotten setting closes an address instead of opening it.
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    # Every address of the API: a user, or without login an IP address, sends not more requests than the "user" rate;
    # without login an IP address also not more than the stricter "anon" rate.
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    # Rates of the throttle scopes: one request more in a minute gets 429. Login, registration and the mail links
    # have stricter ones of their own and count apart; every open address that writes has a scope. Both addresses of
    # a new password share "password_reset".
    "DEFAULT_THROTTLE_RATES": {
        "anon": f"{ANON_REQUESTS_PER_MINUTE}/min",
        "user": f"{USER_REQUESTS_PER_MINUTE}/min",
        "login": f"{ATTEMPTS_PER_MINUTE}/min",
        "register": f"{ATTEMPTS_PER_MINUTE}/min",
        "confirm_email": f"{ATTEMPTS_PER_MINUTE}/min",
        "password_reset": f"{ATTEMPTS_PER_MINUTE}/min",
    },
    # No proxy stands in front of Django: the limit counts the connection address (REMOTE_ADDR), not the
    # X-Forwarded-For header, which the client writes itself and could change in every request.
    "NUM_PROXIES": 0,
}

# The port the site answers on without a domain (the web container: 8000 on a computer, 80 on the server); the links
# of the mails take it.
WEB_PORT = env.int("WEB_PORT", default=8000)

# The domain of the site, "rental.example.com"; empty: the site answers over HTTP by the address of the server.
# With a domain one proxy (Caddy) takes HTTPS and is the only one who reaches this process: its headers are trusted.
SITE_DOMAIN = env.str("SITE_DOMAIN", default="")
if SITE_DOMAIN:
    ALLOWED_HOSTS.append(SITE_DOMAIN)
    CSRF_TRUSTED_ORIGINS = [f"https://{SITE_DOMAIN}"]
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # The visitor is the last address of X-Forwarded-For, the one the proxy wrote; what stands before it can be forged.
    REST_FRAMEWORK["NUM_PROXIES"] = 1

SIMPLE_JWT = {
    # A short access token: a stolen one soon stops working; the refresh token saves logging in again.
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=1),
    # Refresh gives a new refresh token too, and the old one goes to the blacklist.
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
    # Login and refresh: an active user with a confirmed email; anyone else gets 401 no_active_account.
    "USER_AUTHENTICATION_RULE": "apps.users.auth.can_log_in",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Rental API",
    "DESCRIPTION": "Housing rental backend: listings, search, bookings and reviews. Texts and errors come in the "
                   "language of the Accept-Language header: ru, en or de, English by default.",
    "VERSION": "1.0.0",
    # The common start of all addresses: Swagger groups them by the next part (health, listings, ...).
    "SCHEMA_PATH_PREFIX": "/api/v1",
    # The schema/ address itself is not listed among the addresses.
    "SERVE_INCLUDE_SCHEMA": False,
    # A request has a schema of its own: an image is a file (binary) there and an address (uri) in an answer.
    "COMPONENT_SPLIT_REQUEST": True,
    # The ReDoc page loads ReDoc from the CDN. The default @latest became ReDoc 3, whose bundle has no Redoc of
    # version 2 the page calls: the page stayed blank. Swagger UI keeps its default.
    "REDOC_DIST": "https://cdn.jsdelivr.net/npm/redoc@2",
}


# Database by the MYSQL flag: False for SQLite (the db.sqlite3 file), True for MySQL with the settings from .env.
if env.bool("MYSQL", default=False):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.mysql",
            "NAME": env.str("DB_NAME"),
            "USER": env.str("DB_USER"),
            "PASSWORD": env.str("DB_PASSWORD"),
            "HOST": env.str("DB_HOST"),
            "PORT": env.int("DB_PORT"),
            "OPTIONS": {
                "charset": "utf8mb4",
            },
            "TEST": {
                "NAME": f"test_{env.str('DB_NAME')}",
                "CHARSET": "utf8mb4",
                "COLLATION": "utf8mb4_unicode_ci",
            },
        },
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }


AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

AUTH_USER_MODEL = "users.User"


# The languages of the answers. The texts in the code are English; their translations lie in locale/.
LANGUAGES = [("ru", "Russian"), ("en", "English"), ("de", "German")]
# For a request without a language or with another one.
LANGUAGE_CODE = "en"
LOCALE_PATHS = [BASE_DIR / "locale"]
# Gemini translates the listings and rates them by their reviews (translate_listings, rate_listings). Without a key
# visitors see the original text and no AI rating.
GEMINI_API_KEY = env.str("GEMINI_API_KEY", default="")
# Empty: the default model, DEFAULT_GEMINI_MODEL.
GEMINI_MODEL = env.str("GEMINI_MODEL", default="")

TIME_ZONE = "Europe/Berlin"

USE_I18N = True

USE_TZ = True


STATIC_URL = 'static/'
# python manage.py collectstatic gathers the static files of all apps here (in Docker: when the image is built);
# WhiteNoise serves them from here. The folder is in .gitignore: it is built, not written by hand.
STATIC_ROOT = BASE_DIR / "staticfiles"
# Like logs/ below: an empty folder is created on start, otherwise WhiteNoise warns that there is no directory.
STATIC_ROOT.mkdir(exist_ok=True)

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    # collectstatic also writes gzip copies of the files, WhiteNoise sends them to browsers that accept gzip.
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    },
}

# Uploaded files (photos of listings): their address starts with MEDIA_URL, the files lie in MEDIA_ROOT. In Docker
# MEDIA_ROOT is the media_files volume. The folder is in .gitignore: the files are data, not code.
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# The React client (client/): npm run build writes the page to client/dist/, the Docker image builds it there too.
# WhiteNoise serves this folder from the site root: / is index.html, /assets/... are its scripts and styles; the page
# asks the API on the same address, so no CORS is needed. The folder is in .gitignore; an empty one is created like
# STATIC_ROOT, and without a build / stays 404.
WHITENOISE_ROOT = BASE_DIR / "client" / "dist"
WHITENOISE_ROOT.mkdir(exist_ok=True)
WHITENOISE_INDEX_FILE = True


MAILERS = {
    'default': {
        'BACKEND': 'django.core.mail.backends.console.EmailBackend',
    },
}

# Mails (bookings, email confirmation, new password): printed to the console while SMTP_HOST is empty; with
# SMTP_HOST in .env they go to that server: on SMTP_PORT, 465 over SSL by default, any other port with STARTTLS
# (587 for most servers). The timeout keeps a silent server from holding the request. The sender is
# DEFAULT_FROM_EMAIL of .env: a real server needs an address it accepts as the sender.
DEFAULT_FROM_EMAIL = env.str("DEFAULT_FROM_EMAIL", default="")
SMTP_HOST = env.str("SMTP_HOST", default="")
SMTP_PORT = int(env.str("SMTP_PORT", default="") or 465)
if SMTP_HOST and not DEFAULT_FROM_EMAIL:
    raise ImproperlyConfigured("SMTP_HOST is set, DEFAULT_FROM_EMAIL is empty: write the sender address to .env")
if not DEFAULT_FROM_EMAIL:
    DEFAULT_FROM_EMAIL = "Rental <noreply@localhost>"
if SMTP_HOST:
    MAILERS["default"] = {
        "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "OPTIONS": {
            "host": SMTP_HOST,
            "port": SMTP_PORT,
            "use_ssl": SMTP_PORT == 465,
            "use_tls": SMTP_PORT != 465,
            "username": env.str("SMTP_USER", default=""),
            "password": env.str("SMTP_PASSWORD", default=""),
            "timeout": 10,
        },
    }


# Logs: the logs/ folder is created on start and is not committed.
LOGS_DIR = BASE_DIR / "logs"
LOGS_DIR.mkdir(exist_ok=True)
# manage.py test writes to its own file: records of the tests do not mix with the records of the running server.
TESTING = sys.argv[1:2] == ["test"]
LOG_FILE = LOGS_DIR / ("tests.log" if TESTING else "app.log")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "{asctime} {levelname} {name}: {message}",
            "style": "{",
        },
    },
    "handlers": {
        # The console with any DEBUG: in a container it is what docker compose logs web shows.
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
        # The LOG_FILE file: at 5 MB it is renamed with the ending .1, five old files are kept.
        "file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": LOG_FILE,
            "maxBytes": 5 * 1024 * 1024,
            "backupCount": 5,
            "encoding": "utf-8",
            "formatter": "verbose",
        },
    },
    "loggers": {
        # "apps" is the parent of every logging.getLogger(__name__) logger in the apps/ folder.
        # The tests write only to their file: warnings of the error tests would fill the test output.
        "apps": {
            "handlers": ["file"] if TESTING else ["console", "file"],
            "level": "INFO",
        },
        # Server errors outside the API (in the admin, for example) are written here by Django with the traceback.
        "django.request": {
            "handlers": ["file"],
            "level": "ERROR",
        },
    },
}


# Coordinates of addresses from Nominatim (OpenStreetMap): its usage policy asks every application for an own
# User-Agent, for example "rental-diploma/1.0". Empty: addresses are saved without coordinates, nothing is sent.
NOMINATIM_USER_AGENT = env.str("NOMINATIM_USER_AGENT", default="")
