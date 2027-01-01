import os
from datetime import timedelta
from pathlib import Path
from dotenv import load_dotenv
import dj_database_url

from django.core.exceptions import ImproperlyConfigured

load_dotenv()


def env_bool(name, default=False):
    """Return a boolean from an environment variable."""
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def env_list(name, default=""):
    """Return a comma-separated environment variable as a list."""
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()
IS_PRODUCTION = ENVIRONMENT in ("production", "product", "prod")

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent


# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/5.1/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.environ.get("SECRET_KEY")
if not SECRET_KEY:
    if IS_PRODUCTION:
        raise ImproperlyConfigured(
            "The SECRET_KEY environment variable is required in production."
        )
    SECRET_KEY = "django-insecure-development-only-change-me"

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = env_bool("DEBUG", not IS_PRODUCTION)

ALLOWED_HOSTS = env_list(
    "ALLOWED_HOSTS",
    "localhost,127.0.0.1,api.azimboyev.uz",
)

CORS_ALLOW_ALL_ORIGINS = env_bool("CORS_ALLOW_ALL_ORIGINS", not IS_PRODUCTION)
CORS_ALLOWED_ORIGINS = env_list(
    "CORS_ALLOWED_ORIGINS",
    "http://localhost:5500,http://localhost:8000,https://api.azimboyev.uz",
)
CSRF_TRUSTED_ORIGINS = env_list(
    "CSRF_TRUSTED_ORIGINS",
    "http://localhost:5500,http://localhost:8000,http://api.azimboyev.uz,https://api.azimboyev.uz",
)

# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'corsheaders',
    'rest_framework',
    'drf_yasg',
    'stripe',
    "dj_database_url",

    'api',
    'billing',
    'sms_auth',
    'aiagent',
    'team',
]

AUTH_USER_MODEL = 'sms_auth.CustomUser'


REST_FRAMEWORK = {
    "DFAULT_PAGINATION_CLASS":"rest_framework.pagination.PageNumberPagination",
    "DEFAULT_PAGE_SIZE":10,
    # Tokens only. Passwords are sent to the sign-in endpoint and nowhere else.
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ],
    # Only views that set throttle_scope are limited (the sign-in endpoints). The book text and
    # PDF stream have their own throttle for signed-out visitors (api.throttles.AnonReaderThrottle).
    'DEFAULT_THROTTLE_CLASSES': ['rest_framework.throttling.ScopedRateThrottle'],
    'DEFAULT_THROTTLE_RATES': {
        'auth': '20/min',
        'auth_poll': '90/min',
        # Per visitor address. The PDF reader asks for the file in 256 KB pieces, so this is generous.
        'anon_read': os.environ.get('ANON_READ_RATE', '120/min'),
        # AI book picks call a paid provider and hold a worker while they wait: per visitor.
        'ai_minute': os.environ.get('AI_RATE_MINUTE', '3/min'),
        'ai_day': os.environ.get('AI_RATE_DAY', '20/day'),
    },
    # nginx is the only proxy in front of the app, and it appends the real client address to
    # X-Forwarded-For. Counting from the right means a visitor can't dodge a limit by sending
    # a fake X-Forwarded-For of their own. 0 (no proxy) in development.
    'NUM_PROXIES': int(os.environ.get('NUM_PROXIES', '1' if IS_PRODUCTION else '0')),
}

# The API docs (/) offer the same sign-in the API accepts.
SWAGGER_SETTINGS = {
    'SECURITY_DEFINITIONS': {'Bearer': {'type': 'apiKey', 'name': 'Authorization', 'in': 'header'}},
}

# Keep storefront sessions alive with refresh tokens (POST /api/v1/auth/jwt/refresh/).
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=14),
}

# Verification and password-reset emails. Without SMTP credentials (local development)
# they are printed to the console instead of sent.
EMAIL_HOST = os.environ.get("EMAIL_HOST", "smtp.gmail.com")
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_USE_TLS = True
EMAIL_TIMEOUT = 15
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND") or (
    'django.core.mail.backends.smtp.EmailBackend'
    if EMAIL_HOST_USER and EMAIL_HOST_PASSWORD
    else 'django.core.mail.backends.console.EmailBackend'
)
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL") or (
    f"Book Journey <{EMAIL_HOST_USER}>" if EMAIL_HOST_USER else "Book Journey <noreply@localhost>"
)
PASSWORD_RESET_TIMEOUT = 60 * 60 * 24  # reset and verification links work for a day

# Storefront address, used in links inside emails and bot messages.
FRONTEND_URL = os.environ.get("FRONTEND_URL", "https://book.azimboyev.uz" if IS_PRODUCTION else "http://localhost:5173")

# "Continue with Google": OAuth client id from Google Cloud (Credentials > OAuth client ID > Web).
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")

CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL") # Redis

# "ai_limits" counts the AI requests. With Redis (docker compose sets it) all gunicorn workers
# share the count; without it each worker counts on its own. The other limits stay per worker.
CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
    "ai_limits": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "ai-limits"},
}
if (CELERY_BROKER_URL or "").startswith(("redis://", "rediss://")):
    CACHES["ai_limits"] = {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": CELERY_BROKER_URL,
        "KEY_PREFIX": "book-api",
        "OPTIONS": {"socket_connect_timeout": 1, "socket_timeout": 1},
    }

STRIPE_PUBLISHABLE_KEY = os.environ.get("STRIPE_PUBLISHABLE_KEY")
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY")


MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    'django.middleware.security.SecurityMiddleware',
    "whitenoise.middleware.WhiteNoiseMiddleware",
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    "api.i18n.ApiMessagesMiddleware",
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

# Security hardening
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True

if IS_PRODUCTION:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    # Enable once TLS is terminated in front of the app (reverse proxy / load balancer).
    USE_HTTPS = env_bool("SECURE_SSL_REDIRECT", False)
    SECURE_SSL_REDIRECT = USE_HTTPS
    SECURE_REDIRECT_EXEMPT = [r"^health/$"]
    SESSION_COOKIE_SECURE = USE_HTTPS
    CSRF_COOKIE_SECURE = USE_HTTPS
    SESSION_COOKIE_HTTPONLY = True
    CSRF_COOKIE_HTTPONLY = True
    if USE_HTTPS:
        SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "31536000"))
        SECURE_HSTS_INCLUDE_SUBDOMAINS = True
        SECURE_HSTS_PRELOAD = True


ROOT_URLCONF = 'config.urls'

AUTHENTICATION_BACKENDS = [
    'django.contrib.auth.backends.ModelBackend',  # Default backend
]

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'


# Database
# https://docs.djangoproject.com/en/5.1/ref/settings/#databases

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

POSTGRES_LOCALLY = env_bool("POSTGRES_LOCALLY", False)
DATABASE_URL = os.getenv("DATABASE_URL")
if DATABASE_URL and (POSTGRES_LOCALLY or IS_PRODUCTION):
    DATABASES["default"] = dj_database_url.parse(
        DATABASE_URL,
        conn_max_age=int(os.getenv("DB_CONN_MAX_AGE", "600")),
        conn_health_checks=True,
        ssl_require=env_bool("DB_SSL_REQUIRE", False),
    )

# Password validation
# https://docs.djangoproject.com/en/5.1/ref/settings/#auth-password-validators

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

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
# Sign in with Telegram: the bot receives updates on /api/v1/auth/telegram/webhook/ and
# Telegram proves it is the sender with this secret (any long random string).
# Register the webhook with: python manage.py telegram_webhook
TELEGRAM_WEBHOOK_SECRET = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
TELEGRAM_WEBHOOK_URL = os.environ.get("TELEGRAM_WEBHOOK_URL", "")
TELEGRAM_BOT_USERNAME = os.environ.get("TELEGRAM_BOT_USERNAME", "")
ADMIN_ID = os.environ.get("ADMIN_ID")

# AI book picks (aiagent). Without a key the endpoint answers 503.
RAPIDAPI_KEY = os.environ.get("RAPIDAPI_KEY", "")

# Internationalization
# https://docs.djangoproject.com/en/5.1/topics/i18n/

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'UTC'

USE_I18N = True

# The project's own translations (compile with: msgfmt -o django.mo django.po).
LOCALE_PATHS = [BASE_DIR / "locale"]

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.1/howto/static-files/

STATIC_URL = '/static/'
STATIC_ROOT = os.path.join(BASE_DIR, "staticfiles")

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

# Default primary key field type
# https://docs.djangoproject.com/en/5.1/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

MEDIA_URL = '/media/'
MEDIA_ROOT = os.path.join(BASE_DIR, 'media')
# Never served: proof-of-rights files (api/private_storage.py). A Docker volume in production.
PRIVATE_ROOT = os.path.join(BASE_DIR, 'private')

# Logging - send everything to stdout/stderr so Docker captures it.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "{levelname} {asctime} {module} {process:d} {thread:d} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": os.getenv("LOG_LEVEL", "INFO"),
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": os.getenv("DJANGO_LOG_LEVEL", "INFO"),
            "propagate": False,
        },
    },
}