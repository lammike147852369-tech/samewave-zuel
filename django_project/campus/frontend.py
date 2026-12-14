"""Serve the static React export locally; production uses a static web server."""
import mimetypes
from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse
from django.views.decorators.cache import never_cache


@never_cache
def frontend(request, asset='index.html'):
    if request.method not in ('GET', 'HEAD'):
        return HttpResponse(status=405)
    root = settings.PROJECT_DIR / 'frontend/out'
    target = (root / asset).resolve()
    if not target.is_relative_to(root.resolve()) or not target.is_file():
        if asset == 'index.html':
            return HttpResponse('前端尚未构建，请先运行前端构建。', status=503, content_type='text/plain; charset=utf-8')
        raise Http404
    response = FileResponse(target.open('rb'), content_type=mimetypes.guess_type(target.name)[0] or 'application/octet-stream')
    response['Content-Security-Policy'] = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    return response
