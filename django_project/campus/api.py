"""Same-origin Django adapter. Both Django CSRF and domain session checks apply."""
import json
import logging
from django.conf import settings
from django.http import FileResponse, HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from functools import wraps
from django.utils.cache import add_never_cache_headers
from django.views.decorators.csrf import ensure_csrf_cookie
from . import videos
from .pictures import MAX_UPLOAD_BYTES as SQUARE_PICTURE_BYTES
from .services import Error, MAX_BYTES, get_service, uid

logger = logging.getLogger(__name__)


def _video_route(route, last):
    """True for square/videos/<id>/<last>."""
    parts = route.split('/')
    return len(parts) == 4 and parts[:2] == ['square', 'videos'] and len(parts[2]) == 36 and parts[3] == last


def _video_response(result):
    """Video playback with byte ranges, at most videos.PLAY_SLICE bytes per response, so a slow
    phone never holds a web worker for long (the browser asks for the next range by itself)."""
    size, stream = result['_size'], result['_stream']
    wanted = videos.byte_range(result.get('_range', ''), size) if size else None
    if wanted is None:
        stream.close()
        response = HttpResponse(status=416)
        response['Content-Range'] = f'bytes */{size}'
        return response
    start, end, partial = wanted
    if partial:
        try:
            stream.seek(start)
            data = stream.read(end - start + 1)
        finally:
            stream.close()
        response = HttpResponse(data, status=206, content_type=result['_type'])
        response['Content-Range'] = f'bytes {start}-{start + len(data) - 1}/{size}'
    else:
        response = FileResponse(stream, content_type=result['_type'])
        response['Content-Length'] = str(size)
    response['Accept-Ranges'] = 'bytes'
    response['Cache-Control'] = result.get('_cache', 'private, max-age=3600')
    response.campus_cacheable = True
    return response


def csrf_failure(request, reason=''):
    # Do not return middleware diagnostics or request data to the client.
    return JsonResponse({'error': '请求校验失败，请刷新页面后重试。', 'request_id': uid()}, status=403)


def client_address(request):
    """Address used for rate limits. Behind our own proxy, the last X-Forwarded-For entry is the
    one the proxy appended; earlier entries are client-supplied and never trusted."""
    if settings.CAMPUS_BEHIND_PROXY:
        forwarded = request.headers.get('X-Forwarded-For', '').rsplit(',', 1)[-1].strip()
        if forwarded:
            return forwarded[:64]
    return request.META.get('REMOTE_ADDR', 'local')


def never_cache_except_pictures(view):
    """Like @never_cache, except for a picture response the view marked as privately cacheable."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        if not getattr(response, 'campus_cacheable', False):
            add_never_cache_headers(response)
        return response
    return wrapped


@never_cache_except_pictures
@ensure_csrf_cookie
def api(request, route):
    request_id = uid()
    try:
        if request.method not in ('GET', 'POST', 'PATCH', 'DELETE'):
            raise Error(405, '不支持此请求方式。')
        if request.method != 'GET':
            if (request.headers.get('Origin') != f'{request.scheme}://{request.get_host()}'
                    or request.headers.get('Sec-Fetch-Site') == 'cross-site'):
                raise Error(403, '仅接受来自本站的请求。')
            # Raw bodies: profile photos (2 MiB), Square pictures (8 MiB) and pieces of Square videos
            # (4 MiB each); everything else is small JSON.
            square_picture = route == 'square/pictures' and request.method == 'POST'
            video_piece = _video_route(route, 'chunk') and request.method == 'POST'
            image = square_picture or (route.startswith('media/') and route.endswith('/complete'))
            limit = (SQUARE_PICTURE_BYTES if square_picture else videos.CHUNK_BYTES if video_piece
                     else MAX_BYTES if image else 65536)
            try:
                size = int(request.META.get('CONTENT_LENGTH') or 0)
            except ValueError:
                raise Error(400, '请求长度无效。') from None
            if size < 0 or size > limit or request.headers.get('Transfer-Encoding'):
                raise Error(413, '请求内容超过大小限制。')
            raw = request.body
            if len(raw) > limit:
                raise Error(413, '请求内容超过大小限制。')
            if video_piece:
                payload = {'_raw': raw, 'offset': request.GET.get('offset')}
            elif image:
                payload = {'_raw': raw}
            else:
                if request.content_type != 'application/json':
                    raise Error(415, '请使用 JSON 请求。')
                try:
                    payload = json.loads(raw or b'{}')
                except (ValueError, UnicodeDecodeError):
                    raise Error(400, 'JSON 格式无效。') from None
                if not isinstance(payload, dict):
                    raise Error(400, '请求应为 JSON 对象。')
        else:
            payload = request.GET.dict()
            payload.pop('_range', None)
            if _video_route(route, 'file'):
                payload['_range'] = request.headers.get('Range', '')
        app = get_service()
        result = app.dispatch(request.method, '/' + route, payload,
                              request.COOKIES.get('campus_session', ''),
                              request.headers.get('X-Campus-CSRF', ''),
                              client_address(request))
        token = result.pop('_session', None)
        clear = result.pop('_clear_session', False)
        if route == 'config':
            result.update(django_csrf=get_token(request), backend='django', frontend='react-nextjs')
        if '_stream' in result:
            response = _video_response(result)
        elif '_image' in result:
            response = HttpResponse(result['_image'], content_type='image/jpeg')
            if result.get('_cache'):
                response['Cache-Control'] = result['_cache']
                response.campus_cacheable = True
        else:
            created = route == 'me/user-information' and request.method == 'POST'
            response = JsonResponse({**result, 'request_id': request_id}, status=201 if created else 200,
                                    json_dumps_params={'ensure_ascii': False})
            if created:
                response['Location'] = '/api/v1/me/user-information'
        if token:
            response.set_cookie('campus_session', token, max_age=604800, httponly=True,
                                secure=(not app.dev and not settings.ALLOW_INSECURE_HTTP),
                                samesite='Strict', path='/')
        if clear:
            response.delete_cookie('campus_session', path='/', samesite='Strict')
        return response
    except Error as exc:
        return JsonResponse({'error': exc.message, 'request_id': request_id}, status=exc.status)
    except Exception as exc:
        logger.error('Campus request %s failed: %s', request_id, type(exc).__name__)
        return JsonResponse({'error': '服务暂不可用，请稍后重试。', 'request_id': request_id}, status=503)
