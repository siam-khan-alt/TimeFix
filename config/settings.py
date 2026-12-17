"""Django settings for TimeFix.

One module for every environment. Behaviour is selected from environment
variables instead of a settings package, so there is no `base/dev/prod/test`
split to keep in sync:

- ``ENVIRONMENT=production`` (default) -> DEBUG off, HTTPS redirect, secure
  cookies, HSTS and WhiteNoise for static files.
- ``ENVIRONMENT=development`` -> DEBUG on by default, console email backend.
- ``TESTING=True`` (detected automatically under pytest) -> DEBUG off, fast
  password hasher, in-memory email backend; production hardening is skipped.

The safe default is production: a host that forgets to set ``ENVIRONMENT``
still starts with DEBUG off and security headers enabled. Real deployments
must still set ``SECRET_KEY`` and ``DATABASE_URL`` (see docs/DEPLOYMENT.md).
"""

from __future__ import annotations

import sys
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parents[1]

env = environ.Env(
    ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
    CSRF_TRUSTED_ORIGINS=(list, []),
    SECURE_PROXY_SSL_HEADER=(bool, False),
    TIME_ZONE=(str, "Asia/Dhaka"),
    LOG_LEVEL=(str, "INFO"),
)
environ.Env.read_env(BASE_DIR / ".env")

ENVIRONMENT = env("ENVIRONMENT", default="production").lower()
PRODUCTION = ENVIRONMENT == "production"
# pytest imports this module while initialising; ``TESTING=True`` in the
# environment (or tests/conftest.py) is an explicit alternative.
TESTING = env.bool("TESTING", default="pytest" in sys.modules)

DEBUG = env.bool("DEBUG", default=False if (PRODUCTION or TESTING) else True)

SECRET_KEY = env(
    "SECRET_KEY",
    default="test-only-secret-key-not-for-production" if TESTING else "",
)
if not SECRET_KEY:
    raise ImproperlyConfigured("SECRET_KEY environment variable is required.")

ALLOWED_HOSTS = env(
    "ALLOWED_HOSTS",
    default=["testserver", "localhost", "127.0.0.1"] if TESTING else ["localhost", "127.0.0.1"],
)
CSRF_TRUSTED_ORIGINS = env("CSRF_TRUSTED_ORIGINS", default=[])
APP_VERSION = env("APP_VERSION", default="0.1.0")

# Demo login shortcut shown on the sign-in page. Only ever rendered while
# DEBUG is on; keep DEMO_LOGIN off in production.
DEMO_LOGIN = env.bool("DEMO_LOGIN", default=not PRODUCTION and not TESTING)
DEMO_LOGIN_PHONE = env("DEMO_LOGIN_PHONE", default="")
DEMO_LOGIN_PASSWORD = env("DEMO_LOGIN_PASSWORD", default="")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.core",
    "apps.customers",
    "apps.catalog",
    "apps.jobs",
    "apps.finance",
    "apps.equipment",
    "apps.followups",
    "apps.maintenance",
    "apps.reports",
    "apps.services.electrical",
    "apps.services.ac",
    "apps.services.refrigerator",
    "apps.services.plumbing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.core.middleware.SecurityHeadersMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.core.middleware.UserLanguageMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.core.middleware.NoStoreMiddleware",
]

if PRODUCTION and not TESTING:
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.shell",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": env.db(
        "DATABASE_URL",
        default=(
            "postgres://timefix@127.0.0.1:5433/timefix"
            if TESTING
            else "postgres://timefix@127.0.0.1:5432/timefix"
        ),
    )
}
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=60)
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True

AUTH_USER_MODEL = "core.User"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "login"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {
            "format": "{levelname} {asctime} {name} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": env("LOG_LEVEL", default="INFO"),
    },
    "loggers": {
        "django.request": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
        "django.security": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

if TESTING:
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
else:
    PASSWORD_HASHERS = [
        "django.contrib.auth.hashers.Argon2PasswordHasher",
        "django.contrib.auth.hashers.PBKDF2PasswordHasher",
        "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
        "django.contrib.auth.hashers.ScryptPasswordHasher",
    ]


def _email_backend() -> str:
    if TESTING:
        return "django.core.mail.backends.locmem.EmailBackend"
    if PRODUCTION:
        return "django.core.mail.backends.smtp.EmailBackend"
    return "django.core.mail.backends.console.EmailBackend"


EMAIL_BACKEND = env("EMAIL_BACKEND", default=_email_backend())

# Tests assert on English source strings; the running app defaults to Bengali.
LANGUAGE_CODE = "en" if TESTING else env("LANGUAGE_CODE", default="bn")
TIME_ZONE = env("TIME_ZONE", default="Asia/Dhaka")
USE_I18N = True
USE_TZ = True
LANGUAGES = [
    ("bn", "Bengali"),
    ("en", "English"),
]
LOCALE_PATHS = [BASE_DIR / "locale"]

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
# Job attachments use private storage outside the served media root.
PRIVATE_MEDIA_ROOT = Path(env("PRIVATE_MEDIA_ROOT", default=str(BASE_DIR / "private_media")))

if PRODUCTION and not TESTING:
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
        },
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

SESSION_COOKIE_AGE = 12 * 60 * 60
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

# Production defaults are secure; development and tests opt out explicitly.
SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=PRODUCTION and not TESTING)
SESSION_COOKIE_SECURE = env.bool("SESSION_COOKIE_SECURE", default=PRODUCTION and not TESTING)
CSRF_COOKIE_SECURE = env.bool("CSRF_COOKIE_SECURE", default=PRODUCTION and not TESTING)
SECURE_HSTS_SECONDS = env.int(
    "SECURE_HSTS_SECONDS", default=31536000 if (PRODUCTION and not TESTING) else 0
)

if PRODUCTION and not TESTING:
    # Never let a development `.env` silently weaken a production host.
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

SECURE_HSTS_PRELOAD = env.bool("SECURE_HSTS_PRELOAD", default=False)

if env.bool("SECURE_PROXY_SSL_HEADER", default=False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
