import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ.get(
    "SECRET_KEY", "local-synthetic-demo-only-change-before-deployment"
)
DEBUG = os.environ.get("DEBUG", "1") == "1"
ALLOWED_HOSTS = os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(
    ","
)
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "rest_framework",
    "rest_framework.authtoken",
    "core",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
        "OPTIONS": {"timeout": 20, "transaction_mode": "IMMEDIATE"},
    }
}
if os.environ.get("POSTGRES_HOST"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("POSTGRES_DB", "app"),
            "USER": os.environ.get("POSTGRES_USER", "app"),
            "PASSWORD": os.environ["POSTGRES_PASSWORD"],
            "HOST": os.environ["POSTGRES_HOST"],
        }
    }
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
DATA_DIR = Path(os.environ.get("DATA_DIR", BASE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD_BYTES = 80 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
PROJECT_NAME = "MedSync"
ANALYZER_URL = os.environ.get("ANALYZER_URL", "")
ANALYZER_MODE = os.environ.get("ANALYZER_MODE", "synthetic")
ANALYZER_TOKEN = os.environ.get("ANALYZER_TOKEN", "local-analyzer-demo")

REST_FRAMEWORK["EXCEPTION_HANDLER"] = "core.exceptions.handle"
REST_FRAMEWORK["DEFAULT_AUTHENTICATION_CLASSES"] = [
    "core.access.ExpiringTokenAuthentication"
]
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"] = {"login": "10/min"}
TOKEN_TTL_SECONDS = int(os.environ.get("TOKEN_TTL_SECONDS", "43200"))
STORAGE_BACKEND = os.environ.get("STORAGE_BACKEND", "local")
STORAGE_QUOTA_BYTES = int(os.environ.get("STORAGE_QUOTA_BYTES", 5 * 1024**3))
MIN_FREE_BYTES = int(os.environ.get("MIN_FREE_BYTES", 100 * 1024**2))
S3_ENDPOINT = os.environ.get("S3_ENDPOINT", "")
S3_BUCKET = os.environ.get("S3_BUCKET", "medsync")
S3_REGION = os.environ.get("S3_REGION", "us-east-1")
S3_ACCESS_KEY = os.environ.get("S3_ACCESS_KEY", "")
S3_SECRET_KEY = os.environ.get("S3_SECRET_KEY", "")
SOURCE_ORIGINS = [v for v in os.environ.get("SOURCE_ORIGINS", "").split(",") if v]
MAX_ATTEMPTS = 3
LEASE_SECONDS = int(os.environ.get("LEASE_SECONDS", "20"))
HEARTBEAT_SECONDS = float(os.environ.get("HEARTBEAT_SECONDS", "5"))
if not 0 < HEARTBEAT_SECONDS <= LEASE_SECONDS / 3:
    raise RuntimeError(
        "Heartbeat interval must be positive and at most one third of the lease"
    )
DATABASES["default"]["CONN_MAX_AGE"] = 60 if os.environ.get("POSTGRES_HOST") else 0
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True
RETRY_BASE_SECONDS = float(os.environ.get("RETRY_BASE_SECONDS", "2"))
HDF_TIMEOUT_SECONDS = 15
HDF_MEMORY_BYTES = 256 * 1024**2
MEDSYNC_URL = os.environ.get("MEDSYNC_URL", "")
MEDSYNC_TOKEN = os.environ.get("MEDSYNC_TOKEN", "")
MEDSYNC_TIMEOUT_SECONDS = 120
KAFKA_BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP", "")
KAFKA_TOPIC = os.environ.get("KAFKA_TOPIC", "medsync.lifecycle")
CALLBACK_SECRET = os.environ.get("CALLBACK_SECRET", "")
METRICS_TOKEN = os.environ.get("METRICS_TOKEN", "")
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_SSL_REDIRECT = os.environ.get("SECURE_SSL_REDIRECT", "0") == "1"
if not DEBUG and SECRET_KEY == "local-synthetic-demo-only-change-before-deployment":
    raise RuntimeError("Set SECRET_KEY when DEBUG=0")
MIDDLEWARE.append("core.observability.MetricsMiddleware")

S3_PUBLIC_ENDPOINT = os.environ.get("S3_PUBLIC_ENDPOINT", "")
INTEGRATION_TOKEN = os.environ.get("INTEGRATION_TOKEN", "")
