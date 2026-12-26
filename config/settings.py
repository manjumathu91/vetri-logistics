"""
Vetri Logistics Management System - Django settings.

All secrets and environment-specific values come from environment variables
(or a local .env file). Nothing sensitive is hardcoded here.
"""
import sys
from datetime import timedelta
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
_env_file = BASE_DIR / ".env"
if _env_file.exists():
    environ.Env.read_env(str(_env_file))

# --- Core -------------------------------------------------------------------
# True while running `manage.py test` (or pytest): rate limiting is switched off so tests are not throttled.
TESTING = "test" in sys.argv or "pytest" in sys.modules

SECRET_KEY = env("SECRET_KEY")  # required; see .env.example
DEBUG = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = list(dict.fromkeys(
    h.strip()
    for h in (
        env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
        + ["vetri-logistics.onrender.com"]
    )
    if h.strip()
))

if not DEBUG and not TESTING and (len(SECRET_KEY) < 32 or SECRET_KEY.startswith("replace-me")):
    raise ImproperlyConfigured(
        "SECRET_KEY is missing, too short (< 32 characters) or still the example value. "
        "Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(50))\""
    )
ADMIN_URL = env("ADMIN_URL", default="admin/")  # change it in production

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # third party
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "django_filters",
    "corsheaders",
    "drf_spectacular",
    # project apps
    "apps.core",
    "apps.accounts",
    "apps.drivers",
    "apps.vehicles",
    "apps.mechanics",
    "apps.documents",
    "apps.notifications",
    "apps.trips",
    "apps.tripupdates",
    "apps.mechanical",
    "apps.inspections",
    "apps.sos",
    "apps.reports",
    "apps.web",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "apps.core.middleware.ApiNoStoreMiddleware",
    "apps.core.middleware.ContentSecurityPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# --- Database (SQLite initially; set DATABASE_URL later to switch) ----------
_database_url = env("DATABASE_URL", default="")
if _database_url:
    DATABASES = {"default": env.db("DATABASE_URL")}
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Auth -------------------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env.int("JWT_ACCESS_MINUTES", default=30)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env.int("JWT_REFRESH_DAYS", default=7)),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

# --- Django REST Framework --------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
        # Admin/Manager web dashboards call the API with their login session (CSRF enforced; never for Driver/Supervisor).
        "apps.web.auth.WebSessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
        "apps.core.filters.CreatedDateFilter",
    ],
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.StandardPagination",
    "EXCEPTION_HANDLER": "apps.core.exceptions.api_exception_handler",
    "DEFAULT_THROTTLE_CLASSES": ["apps.core.throttles.ApiRateThrottle"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

# Rate limits ("N/min", "N/hour", ...). Empty value disables a limit. They are off while testing.
# Limits are counted in the Django cache: use a shared cache (CACHE_URL) when running several processes.
LOGIN_THROTTLE_RATE = None if TESTING else (env("LOGIN_THROTTLE_RATE", default="20/min") or None)
API_THROTTLE_RATE = None if TESTING else (env("API_THROTTLE_RATE", default="300/min") or None)
_cache_url = env("CACHE_URL", default="")
CACHES = {
    "default": env.cache_url_config(_cache_url)
    if _cache_url
    else {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "vetri-default"}
}

# API documentation (Swagger UI and OpenAPI schema). Public in DEBUG; off by default in production.
API_DOCS_ENABLED = env.bool("API_DOCS_ENABLED", default=DEBUG or TESTING) if env("API_DOCS_ENABLED", default="") else (DEBUG or TESTING)

SPECTACULAR_SETTINGS = {
    "TITLE": "Vetri Logistics Management System API",
    "DESCRIPTION": "Backend REST API for Admin, Manager, Trip Supervisor and Driver apps.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

# --- CORS (web dashboard origins) ------------------------------------------
CORS_ALLOWED_ORIGINS = [o.strip() for o in env.list("CORS_ALLOWED_ORIGINS", default=[]) if o.strip()]

# --- HTTPS / cookies / headers (production) ---------------------------------
USE_X_FORWARDED_PROTO = env.bool("USE_X_FORWARDED_PROTO", default=False)  # true behind a TLS-terminating proxy
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if USE_X_FORWARDED_PROTO else None
SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=False)
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = (
    env.bool("SECURE_COOKIES") if env("SECURE_COOKIES", default="") else not DEBUG
)
# Render sets RENDER=true and terminates TLS at its proxy, so HTTPS is detected and HSTS is on there by default.
ON_RENDER = env.bool("RENDER", default=False)
if ON_RENDER:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=31536000 if ON_RENDER else 0)
SECURE_HSTS_INCLUDE_SUBDOMAINS = env.bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", default=ON_RENDER)
SECURE_HSTS_PRELOAD = env.bool("SECURE_HSTS_PRELOAD", default=False)
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
LOGIN_URL = "/login/"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True  # the dashboard reads the token from the page, not the cookie
SESSION_COOKIE_AGE = 8 * 60 * 60
CSRF_TRUSTED_ORIGINS = [o.strip() for o in env.list("CSRF_TRUSTED_ORIGINS", default=[]) if o.strip()]

# --- Files / uploads --------------------------------------------------------
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
if not DEBUG:
    STORAGES = {
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
        },
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
        },
    }
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"
MAX_UPLOAD_SIZE_MB = env.int("MAX_UPLOAD_SIZE_MB", default=10)
ALLOWED_UPLOAD_EXTENSIONS = env.list(
    "ALLOWED_UPLOAD_EXTENSIONS", default=["jpg", "jpeg", "png", "pdf"]
)

# --- Locale -----------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = env("TIME_ZONE", default="Asia/Kolkata")
USE_I18N = True
USE_TZ = True

# --- Logging ----------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
}

# --- Notifications (Phase 3) ------------------------------------------------
# NOTIFICATION_MODE=mock : nothing is sent to real providers; deliveries are logged and
#                          marked SENT with provider "mock" (safe development mode).
# NOTIFICATION_MODE=live : real providers are used; missing credentials mark deliveries FAILED.
NOTIFICATION_MODE = env("NOTIFICATION_MODE", default="mock")
NOTIFICATION_MAX_ATTEMPTS = env.int("NOTIFICATION_MAX_ATTEMPTS", default=3)
NOTIFICATION_HTTP_TIMEOUT = env.int("NOTIFICATION_HTTP_TIMEOUT", default=10)

# Push (Firebase Cloud Messaging, requires the optional firebase-admin package)
FCM_CREDENTIALS_FILE = env("FCM_CREDENTIALS_FILE", default="")
# Optional: only needed when Expo "enhanced push security" is enabled for the project.
EXPO_ACCESS_TOKEN = env("EXPO_ACCESS_TOKEN", default="")

# SMS (Twilio REST API)
SMS_DEFAULT_COUNTRY_CODE = env("SMS_DEFAULT_COUNTRY_CODE", default="+91")
TWILIO_ACCOUNT_SID = env("TWILIO_ACCOUNT_SID", default="")
TWILIO_AUTH_TOKEN = env("TWILIO_AUTH_TOKEN", default="")
TWILIO_FROM_NUMBER = env("TWILIO_FROM_NUMBER", default="")

# Email (any Django email backend; SMTP for live use)
EMAIL_BACKEND = env("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", default="localhost")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="Vetri Logistics <no-reply@localhost>")

# --- Trips (Phase 4) --------------------------------------------------------
# Document types that must exist, be verified and not be expired on the trip date
# before a Supervisor can pass the "documents" verification. Comma separated in .env.
TRIP_REQUIRED_DRIVER_DOCS = env.list("TRIP_REQUIRED_DRIVER_DOCS", default=["LICENSE"])
# A trip can be submitted to the Manager only if its vehicle has a PASSED inspection newer than this many days.
TRIP_INSPECTION_VALID_DAYS = env.int("TRIP_INSPECTION_VALID_DAYS", default=7)
TRIP_REQUIRED_VEHICLE_DOCS = env.list("TRIP_REQUIRED_VEHICLE_DOCS", default=["RC", "INSURANCE"])
# Used for schedule-conflict checks when a trip has no scheduled_end.
TRIP_DEFAULT_DURATION_HOURS = env.int("TRIP_DEFAULT_DURATION_HOURS", default=24)

# --- SOS (Phase 7) ----------------------------------------------------------
# A second SOS of the same category from the same driver within this many seconds, while the first is
# still unresolved, returns the existing alert instead of alerting everyone again (double taps).
SOS_DUPLICATE_WINDOW_SECONDS = env.int("SOS_DUPLICATE_WINDOW_SECONDS", default=60)
# Reminders for SOS alerts nobody has acknowledged (python manage.py remind_unacknowledged_sos).
SOS_MAX_REMINDERS = env.int("SOS_MAX_REMINDERS", default=3)
