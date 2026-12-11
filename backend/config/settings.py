import os
from pathlib import Path
from operations.local_secret import secret_key
from .database import database_settings
from .site import site_settings, trusted_origins

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BASE_DIR.parent
FRONTEND_DIST = PROJECT_DIR / "frontend" / "dist"
SECRET_KEY = secret_key(PROJECT_DIR)
DEBUG = False
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver"]
INSTALLED_APPS = ["django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions", "operations", "api", "jobs", "reviews", "industrial", "alerts", "forecasting", "replay", "assistant", "optimization", "kgraph"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware", "api.middleware.LocalCorsMiddleware", "django.contrib.sessions.middleware.SessionMiddleware", "django.middleware.csrf.CsrfViewMiddleware", "django.contrib.auth.middleware.AuthenticationMiddleware", "operations.share_login.ShareAutoLoginMiddleware", "api.middleware.AccessPolicyMiddleware", "django.middleware.clickjacking.XFrameOptionsMiddleware"]
ROOT_URLCONF = "config.urls"
DATABASES = {"default": database_settings(PROJECT_DIR)}
TEST_RUNNER = 'operations.test_runner.IsolatedDatabaseTestRunner'
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "Europe/Moscow"
DATA_UPLOAD_MAX_MEMORY_SIZE = 262144
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Strict"
SESSION_COOKIE_AGE = 8 * 60 * 60
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
CSRF_COOKIE_SAMESITE = "Strict"
CSRF_TRUSTED_ORIGINS = ["http://127.0.0.1:8000", "http://localhost:8000", "http://127.0.0.1:5173", "http://localhost:5173"]
CSRF_FAILURE_VIEW = "operations.views.csrf_failure"
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
JOB_QUEUE_LIMIT = int(os.environ.get("BOILER_JOB_QUEUE_LIMIT", "8"))
JOB_TIMEOUT_SECONDS = int(os.environ.get("BOILER_JOB_TIMEOUT_SECONDS", "180"))
OPERATIONS_RUNTIME_DIR = Path(os.environ.get("BOILER_RUNTIME_DIR", str(PROJECT_DIR / "tmp" / "run")))
OPERATIONS_BACKUP_DIR = Path(os.environ.get("BOILER_BACKUP_DIR", str(PROJECT_DIR / "backups")))
JOB_RUNTIME_DIR = Path(os.environ.get("BOILER_JOB_RUNTIME_DIR", str(PROJECT_DIR / "tmp" / "jobs")))
LOCAL_HTTP_PORT = int(os.environ.get("BOILER_PORT", "8000"))
# Site mode (.local/site.json, optional): factory mode, plant-network host names, bind address, HTTPS proxy.
SITE = site_settings(PROJECT_DIR)
FACTORY_MODE = SITE["factory_mode"]
LOCAL_BIND = SITE["bind"]
ALLOWED_HOSTS = ALLOWED_HOSTS + SITE["lan_hosts"]
CSRF_TRUSTED_ORIGINS = CSRF_TRUSTED_ORIGINS + trusted_origins(SITE, LOCAL_HTTP_PORT)
if SITE["https"]:
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
OPERATIONS_RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
ASSISTANT_CONFIG_PATH = Path(os.environ.get("BOILER_ASSISTANT_CONFIG", str(OPERATIONS_RUNTIME_DIR / "deepseek.json") if os.environ.get("BOILER_DATABASE_PATH") else str(PROJECT_DIR / ".local" / "deepseek.json")))
AGENT_POLICY_PATH = Path(os.environ.get('BOILER_AGENT_POLICY', str(OPERATIONS_RUNTIME_DIR / 'agent-policy.json') if os.environ.get('BOILER_DATABASE_PATH') else str(PROJECT_DIR / '.local' / 'agent-policy.json')))
AGENT_CLIENT_MODE = os.environ.get('BOILER_AGENT_CLIENT', 'live')
AGENT_OFFLINE_ALLOWED = os.environ.get('BOILER_AGENT_OFFLINE_ISOLATED') == '1'
LOGGING = {
    "version": 1, "disable_existing_loggers": False,
    "formatters": {"json": {"()": "operations.logging.JsonFormatter"}},
    "handlers": {"operations": {"class": "logging.handlers.RotatingFileHandler", "filename": str(OPERATIONS_RUNTIME_DIR / ("application-" + (os.environ.get("BOILER_SERVICE_NAME") if os.environ.get("BOILER_SERVICE_NAME") in ("web", "worker", "alerts", "trainer", "assistant") else str(os.getpid())) + ".jsonl")), "maxBytes": 3*1024*1024, "backupCount": 4, "encoding": "utf-8", "formatter": "json"}},
    "loggers": {"operations": {"handlers": ["operations"], "level": "INFO", "propagate": False}, "django.request": {"handlers": ["operations"], "level": "WARNING", "propagate": False}},
}
