"""Django backend configuration; runtime secrets and databases stay outside source."""
import os
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured
from django.core.management.utils import get_random_secret_key
from .configuration import database_from_url

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BASE_DIR.parent
# Runtime data (private photos, collected static files, local SQLite) stays outside the code.
# A server sets DJANGO_RUNTIME_DIR to a shared folder so that each new release keeps it.
RUNTIME_DIR = Path(os.environ['DJANGO_RUNTIME_DIR']) if os.environ.get('DJANGO_RUNTIME_DIR') else PROJECT_DIR / '.runtime'
ENVIRONMENT = os.environ.get('DJANGO_ENV', 'development')
if ENVIRONMENT not in ('development', 'production'):
    raise ImproperlyConfigured('DJANGO_ENV must be development or production')
DEBUG = ENVIRONMENT == 'development'
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', '')
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured('Production requires DJANGO_SECRET_KEY')
    RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    secret_file = RUNTIME_DIR / 'django-secret.key'
    try:
        fd = os.open(secret_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as stream:
            stream.write(get_random_secret_key())
    except FileExistsError:
        pass
    SECRET_KEY = secret_file.read_text().strip()
if len(SECRET_KEY) < 50:
    raise ImproperlyConfigured('DJANGO_SECRET_KEY must contain at least 50 characters')

ALLOWED_HOSTS = [x.strip() for x in os.environ.get('DJANGO_ALLOWED_HOSTS', '').split(',') if x.strip()]
if not ALLOWED_HOSTS:
    if not DEBUG:
        raise ImproperlyConfigured('Production requires DJANGO_ALLOWED_HOSTS')
    ALLOWED_HOSTS = ['127.0.0.1', 'localhost', '[::1]']
if '*' in ALLOWED_HOSTS:
    raise ImproperlyConfigured('Wildcard hosts are not permitted')

INSTALLED_APPS = [
    'campus_backend.apps.CampusSimpleUIConfig',  # SimpleUI templates take priority.
    'django.contrib.admin', 'django.contrib.auth', 'django.contrib.contenttypes',
    'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles',
    'campus.apps.CampusConfig',
]
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'campus.middleware.AdminFrameOptionsMiddleware',
]
ROOT_URLCONF = 'campus_backend.urls'
TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [], 'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.request',
        'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages',
    ]},
}]
WSGI_APPLICATION = 'campus_backend.wsgi.application'
ASGI_APPLICATION = 'campus_backend.asgi.application'
database_url = os.environ.get('DJANGO_DATABASE_URL', '')
if database_url:
    DATABASES = {'default': database_from_url(database_url)}
elif DEBUG:
    RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': RUNTIME_DIR / 'django.sqlite3',
                             'OPTIONS': {'transaction_mode': 'IMMEDIATE', 'timeout': 15}}}
else:
    raise ImproperlyConfigured('Production requires a PostgreSQL DJANGO_DATABASE_URL')

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
LANGUAGE_CODE = 'zh-hans'
TIME_ZONE = 'Asia/Kuala_Lumpur'
USE_I18N = True
USE_TZ = True
# Keep the administration interface usable without a CDN or usage reporting.
SIMPLEUI_STATIC_OFFLINE = True
SIMPLEUI_ANALYSIS = False
SIMPLEUI_HOME_INFO = False
# Keep the built-in menus and add the owner's operations console.
SIMPLEUI_CONFIG = {'system_keep': True, 'menus': [
    {'name': '综合看板（五合一） Console', 'icon': 'fas fa-th-large', 'url': '/admin/console/'},
    {'name': '运营总览 Dashboard', 'icon': 'fas fa-chart-pie', 'url': '/admin/dashboard/'},
    {'name': '学生与小黑屋 Students', 'icon': 'fas fa-user-graduate', 'url': '/admin/students/'},
    {'name': '内容与活动巡检 Content', 'icon': 'fas fa-compass', 'url': '/admin/content/'},
    {'name': '审核队列 Review', 'icon': 'fas fa-shield-alt', 'url': '/admin/moderation/'},
    {'name': '操作审计 Audit', 'icon': 'fas fa-clipboard-list', 'url': '/admin/audit/'},
]}
STATIC_URL = 'static/'
STATIC_ROOT = RUNTIME_DIR / 'django-static'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'DENY'
CSRF_FAILURE_VIEW = 'campus.api.csrf_failure'
# Square pictures may be up to 8 MiB (raw body); the API checks a tighter limit for every other route.
DATA_UPLOAD_MAX_MEMORY_SIZE = 8 * 1024 * 1024 + 1024
# Nearby only works inside this circle. Default centre is Zhongnan University of Economics and Law
# (Nanhu Campus, Wuhan), radius 3 km. Format: CAMPUS_CENTER="latitude,longitude".
try:
    CAMPUS_CENTER = tuple(float(x) for x in os.environ.get('CAMPUS_CENTER', '30.4737,114.3834').split(','))
    CAMPUS_RADIUS_KM = float(os.environ.get('CAMPUS_RADIUS_KM', '3'))
    if len(CAMPUS_CENTER) != 2 or not -90 <= CAMPUS_CENTER[0] <= 90 or not -180 <= CAMPUS_CENTER[1] <= 180 or not 0 < CAMPUS_RADIUS_KM <= 50:
        raise ValueError
except ValueError:
    raise ImproperlyConfigured('CAMPUS_CENTER must be "lat,lng" and CAMPUS_RADIUS_KM a number of kilometres up to 50') from None
# Set DJANGO_BEHIND_PROXY=1 only when a reverse proxy you control (nginx, Caddy) terminates
# HTTPS and overwrites X-Forwarded-Proto and appends the client address to X-Forwarded-For.
# Without it these headers are ignored, so a client cannot fake HTTPS or its address.
CAMPUS_BEHIND_PROXY = os.environ.get('DJANGO_BEHIND_PROXY', '') == '1'
if CAMPUS_BEHIND_PROXY:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
CAMPUS_RUNTIME_DIR = RUNTIME_DIR / 'django-campus'
CAMPUS_DATABASE_URL = os.environ.get('CAMPUS_DATABASE_URL', '')
CAMPUS_MAIL_MODE = os.environ.get('MAIL_MODE', 'development' if DEBUG else 'disabled')
ALLOW_INSECURE_HTTP = os.environ.get('ALLOW_INSECURE_HTTP', '') == '1'
if not DEBUG:
    # Django's own CSRF check accepts only these origins; the student API checks Origin too.
    scheme = 'http://' if ALLOW_INSECURE_HTTP else 'https://'
    extra_origins = [x.strip() for x in os.environ.get('DJANGO_CSRF_TRUSTED_ORIGINS', '').split(',') if x.strip()]
    CSRF_TRUSTED_ORIGINS = [scheme + host for host in ALLOWED_HOSTS] + extra_origins
    if not ALLOW_INSECURE_HTTP:
        SESSION_COOKIE_SECURE = True
        CSRF_COOKIE_SECURE = True
        SECURE_SSL_REDIRECT = True
        SECURE_HSTS_SECONDS = 31536000
        SECURE_HSTS_INCLUDE_SUBDOMAINS = True
        SECURE_HSTS_PRELOAD = True

# Do not let runserver access logs expose deletion receipts in query strings.
LOGGING = {'version': 1, 'disable_existing_loggers': False,
           'handlers': {'discard_access': {'class': 'logging.NullHandler'}},
           'loggers': {'django.server': {'handlers': ['discard_access'], 'propagate': False}}}
