from urllib.parse import parse_qs, unquote, urlsplit
from django.core.exceptions import ImproperlyConfigured


def database_from_url(value):
    try:
        url = urlsplit(value)
        port = url.port or 5432
        if url.scheme not in ('postgres', 'postgresql') or not url.hostname or not url.path.strip('/'):
            raise ValueError('invalid PostgreSQL URL')
    except ValueError:
        raise ImproperlyConfigured('DJANGO_DATABASE_URL must be a valid PostgreSQL URL') from None
    options = {}
    sslmode = parse_qs(url.query).get('sslmode', [''])[0]
    if sslmode:
        if sslmode not in ('disable', 'allow', 'prefer', 'require', 'verify-ca', 'verify-full'):
            raise ImproperlyConfigured('Invalid PostgreSQL sslmode')
        options['sslmode'] = sslmode
    return {'ENGINE': 'django.db.backends.postgresql', 'NAME': unquote(url.path.lstrip('/')),
            'USER': unquote(url.username or ''), 'PASSWORD': unquote(url.password or ''),
            'HOST': url.hostname, 'PORT': port, 'OPTIONS': options,
            'CONN_MAX_AGE': 60, 'CONN_HEALTH_CHECKS': True}
